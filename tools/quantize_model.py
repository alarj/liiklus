from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import (
    CalibrationDataReader,
    CalibrationMethod,
    QuantFormat,
    QuantType,
    quantize_static,
)
from onnxruntime.quantization.shape_inference import quant_pre_process

from app import Detector, RoiMask, _decode_and_prepare, _encoded_image_dimensions, _roi_mask
from database import OracleRepository


DEFAULT_PACKAGE_NAME = "2026-11-25 trammid, topeltmärked"
DEFAULT_PROFILE_CODE = "parnu-mnt-karja"
DEFAULT_SOURCE_MODEL = "best v3.onnx"
DEFAULT_OUTPUT_MODEL = "best v3 INT8.onnx"
DEFAULT_EXPECTED_IMAGE_COUNT = 59


@dataclass(frozen=True)
class CalibrationImage:
    path: Path
    media_type: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _model_path(model_dir: Path, filename: str) -> Path:
    if not filename or Path(filename).name != filename:
        raise RuntimeError(f"Model name must be a filename: {filename!r}")
    path = (model_dir / filename).resolve()
    if path.parent != model_dir:
        raise RuntimeError(f"Model path leaves MODEL_DIR: {filename!r}")
    return path


def _inside(root: Path, relative_path: str) -> Path:
    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root):
        raise RuntimeError(f"Training image path leaves TRAINING_POOL_DIR: {relative_path}")
    if not candidate.is_file():
        raise RuntimeError(f"Training image is missing: {relative_path}")
    return candidate


def _calibration_images(
    repository: OracleRepository,
    training_root: Path,
    package_name: str,
    profile_code: str,
    expected_count: int,
) -> tuple[
    dict[str, Any],
    list[CalibrationImage],
    RoiMask | None,
    tuple[str, ...],
    float,
]:
    packages = [
        package
        for package in repository.list_training_packages()
        if package["package_name"] == package_name
    ]
    if len(packages) != 1:
        raise RuntimeError(
            f"Expected one active training package named {package_name!r}, found {len(packages)}"
        )
    package = packages[0]
    if int(package["image_count"]) != expected_count:
        raise RuntimeError(
            f"Training package {package_name!r} contains {package['image_count']} images; "
            f"expected {expected_count}"
        )

    profiles = [
        profile
        for profile in repository.list_camera_profiles()
        if profile["profile_code"] == profile_code
    ]
    if len(profiles) != 1:
        raise RuntimeError(
            f"Expected one active camera profile {profile_code!r}, found {len(profiles)}"
        )
    profile = profiles[0]
    if int(package["camera_profile_id"]) != int(profile["camera_profile_id"]):
        raise RuntimeError(
            f"Training package {package_name!r} does not belong to profile {profile_code!r}"
        )
    snapshot = repository.package_export_snapshot(str(package["public_id"]))
    items = snapshot["items"]
    if len(items) != expected_count:
        raise RuntimeError(
            f"Training package snapshot contains {len(items)} images; expected {expected_count}"
        )

    images: list[CalibrationImage] = []
    for item in items:
        if item["end_date"] is not None:
            raise RuntimeError(
                f"Training image {item['public_id']} is inactive in the calibration package"
            )
        images.append(
            CalibrationImage(
                path=_inside(training_root, str(item["image_relative_path"])),
                media_type=str(item["stored_media_type"]),
            )
        )
    raw_classes = profile["vehicle_classes_json"]
    class_names = tuple(
        str(item["code"])
        for item in sorted(raw_classes, key=lambda item: int(item["model_index"]))
    )
    return (
        package,
        images,
        _roi_mask(profile["roi_mask_json"], profile_code),
        class_names,
        float(profile["default_confidence"]),
    )


def calibration_images_for_context(
    repository: OracleRepository,
    training_root: Path,
    context: dict[str, Any],
) -> tuple[dict[str, Any], list[CalibrationImage], RoiMask | None]:
    package = repository.get_training_package(str(context["package_public_id"]))
    expected_count = int(context["image_count"])
    if int(package["camera_profile_id"]) != int(context["camera_profile_id"]):
        raise RuntimeError("Training package and camera profile do not match")
    snapshot = repository.package_export_snapshot(str(package["public_id"]))
    items = snapshot["items"]
    if len(items) != expected_count or expected_count < 1:
        raise RuntimeError(
            f"Training package snapshot contains {len(items)} images; "
            f"expected {expected_count}"
        )
    images: list[CalibrationImage] = []
    for item in items:
        if item["end_date"] is not None:
            raise RuntimeError(
                f"Training image {item['public_id']} is inactive in the calibration package"
            )
        images.append(
            CalibrationImage(
                path=_inside(training_root, str(item["image_relative_path"])),
                media_type=str(item["stored_media_type"]),
            )
        )
    return (
        package,
        images,
        _roi_mask(context["roi_mask_json"], str(context["profile_code"])),
    )


def _tensor(
    image: CalibrationImage,
    model_width: int,
    model_height: int,
    roi_mask: RoiMask | None,
) -> np.ndarray:
    data = image.path.read_bytes()
    width, height = _encoded_image_dimensions(data, image.media_type)
    return _decode_and_prepare(
        data,
        width,
        height,
        model_width,
        model_height,
        roi_mask,
    ).tensor


class ImageCalibrationReader(CalibrationDataReader):
    def __init__(
        self,
        images: list[CalibrationImage],
        input_name: str,
        model_width: int,
        model_height: int,
        roi_mask: RoiMask | None,
    ) -> None:
        self.images = images
        self.input_name = input_name
        self.model_width = model_width
        self.model_height = model_height
        self.roi_mask = roi_mask
        self.index = 0

    def get_next(self) -> dict[str, np.ndarray] | None:
        if self.index >= len(self.images):
            return None
        image = self.images[self.index]
        self.index += 1
        return {
            self.input_name: _tensor(
                image, self.model_width, self.model_height, self.roi_mask
            )
        }

    def rewind(self) -> None:
        self.index = 0


def _fixed_image_shape(session: ort.InferenceSession) -> tuple[str, int, int]:
    inputs = session.get_inputs()
    if len(inputs) != 1:
        raise RuntimeError(f"Expected one model input, found {len(inputs)}")
    model_input = inputs[0]
    shape = model_input.shape
    if (
        len(shape) != 4
        or shape[0] != 1
        or shape[1] != 3
        or not isinstance(shape[2], int)
        or not isinstance(shape[3], int)
    ):
        raise RuntimeError(f"Expected fixed input [1, 3, height, width], found {shape}")
    return model_input.name, shape[3], shape[2]


def _output_nodes_to_exclude(model_path: Path) -> list[str]:
    model = onnx.load(str(model_path))
    graph_outputs = {output.name for output in model.graph.output}
    nodes = [
        node.name
        for node in model.graph.node
        if node.name and any(output in graph_outputs for output in node.output)
    ]
    if not nodes:
        raise RuntimeError("Could not identify the node producing the model output")
    return nodes


def _validate_quantized_model(
    source_session: ort.InferenceSession,
    quantized_path: Path,
    images: list[CalibrationImage],
    roi_mask: RoiMask | None,
    class_names: tuple[str, ...],
    confidence_threshold: float,
) -> tuple[ort.InferenceSession, int, int, float, float, int, int]:
    model = onnx.load(str(quantized_path))
    onnx.checker.check_model(model)
    qdq_nodes = sum(
        node.op_type in {"QuantizeLinear", "DequantizeLinear"}
        for node in model.graph.node
    )
    if qdq_nodes == 0:
        raise RuntimeError("Quantized model contains no QuantizeLinear/DequantizeLinear nodes")

    output_producers = {
        output: node
        for node in model.graph.node
        for output in node.output
        if output in {item.name for item in model.graph.output}
    }
    for output in model.graph.output:
        producer = output_producers.get(output.name)
        if producer is None:
            raise RuntimeError(f"Quantized model output has no producer: {output.name}")
        if producer.op_type in {"QuantizeLinear", "DequantizeLinear"}:
            raise RuntimeError(
                f"Model output {output.name} is quantized by {producer.op_type}; "
                "mixed box coordinates and class scores require a float output"
            )

    session = ort.InferenceSession(
        str(quantized_path), providers=["CPUExecutionProvider"]
    )
    source_inputs = [
        (item.name, item.shape, item.type) for item in source_session.get_inputs()
    ]
    quantized_inputs = [(item.name, item.shape, item.type) for item in session.get_inputs()]
    source_outputs = [
        (item.name, item.shape, item.type) for item in source_session.get_outputs()
    ]
    quantized_outputs = [
        (item.name, item.shape, item.type) for item in session.get_outputs()
    ]
    if quantized_inputs != source_inputs:
        raise RuntimeError(
            f"Quantized model inputs differ: {quantized_inputs} != {source_inputs}"
        )
    if quantized_outputs != source_outputs:
        raise RuntimeError(
            f"Quantized model outputs differ: {quantized_outputs} != {source_outputs}"
        )

    input_name, model_width, model_height = _fixed_image_shape(session)
    source_input_name, _, _ = _fixed_image_shape(source_session)
    output_names = [item.name for item in session.get_outputs()]
    source_output_names = [item.name for item in source_session.get_outputs()]
    source_class_max = 0.0
    quantized_class_max = 0.0
    source_detection_count = 0
    quantized_detection_count = 0
    for image in images:
        data = image.path.read_bytes()
        width, height = _encoded_image_dimensions(data, image.media_type)
        prepared = _decode_and_prepare(
            data, width, height, model_width, model_height, roi_mask
        )
        tensor = prepared.tensor
        source_outputs_for_image = source_session.run(
            source_output_names,
            {source_input_name: tensor},
        )
        outputs = session.run(
            output_names,
            {input_name: tensor},
        )
        if not outputs or any(not np.isfinite(output).all() for output in outputs):
            raise RuntimeError(f"Invalid inference output for {image.path.name}")
        if any(not np.isfinite(output).all() for output in source_outputs_for_image):
            raise RuntimeError(f"Invalid source inference output for {image.path.name}")
        source_output = np.asarray(source_outputs_for_image[0])
        quantized_output = np.asarray(outputs[0])
        if source_output.ndim != 3 or source_output.shape[1] <= 4:
            raise RuntimeError(
                f"Expected YOLO output [batch, 4 + classes, anchors], found {source_output.shape}"
            )
        current_source_max = float(np.max(source_output[:, 4:, :]))
        current_quantized_max = float(np.max(quantized_output[:, 4:, :]))
        source_class_max = max(source_class_max, current_source_max)
        quantized_class_max = max(quantized_class_max, current_quantized_max)
        if current_source_max > 0.0 and current_quantized_max <= 0.0:
            raise RuntimeError(
                f"Quantization collapsed all class scores for {image.path.name}: "
                f"source max {current_source_max}, quantized max {current_quantized_max}"
            )
        source_detection_count += len(
            Detector._postprocess(
                source_output,
                prepared,
                class_names,
                confidence_threshold,
                None,
            )
        )
        quantized_detection_count += len(
            Detector._postprocess(
                quantized_output,
                prepared,
                class_names,
                confidence_threshold,
                None,
            )
        )
    if source_class_max > 0.0 and quantized_class_max <= 0.0:
        raise RuntimeError("Quantization collapsed all model class scores to zero")
    return (
        session,
        qdq_nodes,
        len(images),
        source_class_max,
        quantized_class_max,
        source_detection_count,
        quantized_detection_count,
    )


def quantize_reserved_model(
    context: dict[str, Any],
    repository: OracleRepository,
    model_dir: Path,
    training_root: Path,
) -> dict[str, Any]:
    started_at = datetime.now(timezone.utc)
    source_path = _model_path(model_dir, str(context["source_filename"]))
    output_path = _model_path(model_dir, str(context["filename"]))
    if not source_path.is_file():
        raise RuntimeError(f"Source model is missing: {source_path}")
    if output_path.exists():
        raise RuntimeError(f"Output model already exists: {output_path}")
    source_sha256 = _sha256(source_path)
    if source_sha256 != str(context["source_sha256"]):
        raise RuntimeError("Source model checksum does not match the model registry")

    raw_classes = context["vehicle_classes_json"]
    if not isinstance(raw_classes, list) or not raw_classes:
        raise RuntimeError("Camera profile has no vehicle classes")
    class_names = tuple(
        str(item["code"])
        for item in sorted(raw_classes, key=lambda item: int(item["model_index"]))
    )
    confidence_threshold = float(context["default_confidence"])
    source_session = ort.InferenceSession(
        str(source_path), providers=["CPUExecutionProvider"]
    )
    input_name, model_width, model_height = _fixed_image_shape(source_session)
    output_nodes_to_exclude = _output_nodes_to_exclude(source_path)
    package, images, roi_mask = calibration_images_for_context(
        repository, training_root, context
    )

    temporary_output = model_dir / f".{output_path.name}.{uuid.uuid4().hex}.tmp"
    preprocessed_path = Path("/tmp") / f"preprocessed-{uuid.uuid4().hex}.onnx"
    try:
        quant_pre_process(
            str(source_path),
            str(preprocessed_path),
            skip_symbolic_shape=True,
        )
        reader = ImageCalibrationReader(
            images,
            input_name,
            model_width,
            model_height,
            roi_mask,
        )
        quantize_static(
            model_input=str(preprocessed_path),
            model_output=str(temporary_output),
            calibration_data_reader=reader,
            quant_format=QuantFormat.QDQ,
            activation_type=QuantType.QInt8,
            weight_type=QuantType.QInt8,
            calibrate_method=CalibrationMethod.MinMax,
            nodes_to_exclude=output_nodes_to_exclude,
        )
        (
            _,
            qdq_nodes,
            validated_images,
            source_class_max,
            quantized_class_max,
            source_detection_count,
            quantized_detection_count,
        ) = _validate_quantized_model(
            source_session,
            temporary_output,
            images,
            roi_mask,
            class_names,
            confidence_threshold,
        )
        if _sha256(source_path) != source_sha256:
            raise RuntimeError("Source model changed during quantization")
        os.replace(temporary_output, output_path)
    finally:
        temporary_output.unlink(missing_ok=True)
        preprocessed_path.unlink(missing_ok=True)

    finished_at = datetime.now(timezone.utc)
    return {
        "source_model": source_path.name,
        "source_sha256": source_sha256,
        "source_size_bytes": source_path.stat().st_size,
        "output_model": output_path.name,
        "output_sha256": _sha256(output_path),
        "output_size_bytes": output_path.stat().st_size,
        "package_id": str(package["public_id"]),
        "package_name": str(package["package_name"]),
        "calibration_images": len(images),
        "validated_images": validated_images,
        "qdq_nodes": qdq_nodes,
        "excluded_output_nodes": output_nodes_to_exclude,
        "source_class_max": source_class_max,
        "quantized_class_max": quantized_class_max,
        "confidence_threshold": confidence_threshold,
        "source_detection_count": source_detection_count,
        "quantized_detection_count": quantized_detection_count,
        "input": [1, 3, model_height, model_width],
        "outputs": [item.shape for item in source_session.get_outputs()],
        "onnxruntime_version": ort.__version__,
        "onnx_version": onnx.__version__,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
    }


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Quantize the Pärnu v3 ONNX model")
    parser.add_argument("--package-name", default=DEFAULT_PACKAGE_NAME)
    parser.add_argument("--profile-code", default=DEFAULT_PROFILE_CODE)
    parser.add_argument("--source-model", default=DEFAULT_SOURCE_MODEL)
    parser.add_argument("--output-model", default=DEFAULT_OUTPUT_MODEL)
    parser.add_argument(
        "--expected-image-count", type=int, default=DEFAULT_EXPECTED_IMAGE_COUNT
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Atomically replace an existing output after successful validation",
    )
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    started_at = datetime.now(timezone.utc)
    model_dir = Path(os.getenv("MODEL_DIR", "/app/models")).resolve()
    training_root = Path(
        os.getenv("TRAINING_POOL_DIR", "/srv/liiklus/training_pool")
    ).resolve()
    source_path = _model_path(model_dir, args.source_model)
    output_path = _model_path(model_dir, args.output_model)
    if not source_path.is_file():
        raise RuntimeError(f"Source model is missing: {source_path}")
    if output_path.exists() and not args.replace:
        raise RuntimeError(f"Output model already exists: {output_path}")

    source_sha256 = _sha256(source_path)
    source_session = ort.InferenceSession(
        str(source_path), providers=["CPUExecutionProvider"]
    )
    input_name, model_width, model_height = _fixed_image_shape(source_session)
    output_nodes_to_exclude = _output_nodes_to_exclude(source_path)

    repository = OracleRepository.from_env()
    try:
        package, images, roi_mask, class_names, confidence_threshold = _calibration_images(
            repository,
            training_root,
            args.package_name,
            args.profile_code,
            args.expected_image_count,
        )
    finally:
        repository.close()

    temporary_output = model_dir / f".{output_path.name}.{uuid.uuid4().hex}.tmp"
    preprocessed_path = Path("/tmp") / f"preprocessed-{uuid.uuid4().hex}.onnx"
    try:
        quant_pre_process(
            str(source_path),
            str(preprocessed_path),
            skip_symbolic_shape=True,
        )
        reader = ImageCalibrationReader(
            images,
            input_name,
            model_width,
            model_height,
            roi_mask,
        )
        quantize_static(
            model_input=str(preprocessed_path),
            model_output=str(temporary_output),
            calibration_data_reader=reader,
            quant_format=QuantFormat.QDQ,
            activation_type=QuantType.QInt8,
            weight_type=QuantType.QInt8,
            calibrate_method=CalibrationMethod.MinMax,
            nodes_to_exclude=output_nodes_to_exclude,
        )
        (
            _,
            qdq_nodes,
            validated_images,
            source_class_max,
            quantized_class_max,
            source_detection_count,
            quantized_detection_count,
        ) = _validate_quantized_model(
            source_session,
            temporary_output,
            images,
            roi_mask,
            class_names,
            confidence_threshold,
        )
        if _sha256(source_path) != source_sha256:
            raise RuntimeError("Source model changed during quantization")
        os.replace(temporary_output, output_path)
    finally:
        temporary_output.unlink(missing_ok=True)
        preprocessed_path.unlink(missing_ok=True)

    finished_at = datetime.now(timezone.utc)
    summary = {
        "source_model": source_path.name,
        "source_sha256": source_sha256,
        "source_size_bytes": source_path.stat().st_size,
        "output_model": output_path.name,
        "output_sha256": _sha256(output_path),
        "output_size_bytes": output_path.stat().st_size,
        "package_id": str(package["public_id"]),
        "package_name": str(package["package_name"]),
        "calibration_images": len(images),
        "validated_images": validated_images,
        "qdq_nodes": qdq_nodes,
        "excluded_output_nodes": output_nodes_to_exclude,
        "source_class_max": source_class_max,
        "quantized_class_max": quantized_class_max,
        "confidence_threshold": confidence_threshold,
        "source_detection_count": source_detection_count,
        "quantized_detection_count": quantized_detection_count,
        "input": [1, 3, model_height, model_width],
        "outputs": [item.shape for item in source_session.get_outputs()],
        "onnxruntime_version": ort.__version__,
        "onnx_version": onnx.__version__,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"Quantization failed: {exc}", file=sys.stderr)
        sys.exit(1)
