from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi import HTTPException

import controller
import quantization_worker
from app import RoiMask
from tools import quantize_model


def test_worker_failure_removes_output_closes_reservation_and_reports_failed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    output_path = model_dir / "best INT8.onnx"
    completed: list[dict[str, object]] = []

    class Client:
        def start(self, job: dict[str, object], identity: dict[str, str]) -> None:
            del job, identity

        def heartbeat(self, job: dict[str, object], identity: dict[str, str]) -> None:
            del job, identity

        def complete(
            self,
            job: dict[str, object],
            identity: dict[str, str],
            **result: object,
        ) -> None:
            del job, identity
            completed.append(result)

    class Repository:
        closed: list[int] = []
        finalized: list[int] = []

        def quantization_context(self, model_id: int) -> dict[str, object]:
            assert model_id == 42
            return {"filename": output_path.name, "ords_job_id": 100}

        def close_model_reservation(self, model_id: int) -> None:
            self.closed.append(model_id)

        def finalize_quantized_model(self, model_id: int, sha256: str) -> None:
            del sha256
            self.finalized.append(model_id)

    repository = Repository()

    def fail_quantization(*args: object, **kwargs: object) -> dict[str, object]:
        del args, kwargs
        output_path.write_bytes(b"partial")
        raise RuntimeError("quantization failed")

    monkeypatch.setattr(
        quantization_worker, "_quantize_reserved_model", fail_quantization
    )
    job = {
        "job_id": 100,
        "application_job_id": "42",
        "job_type_code": "model_quantization",
        "execution_token": "token",
    }
    settings = SimpleNamespace(heartbeat_interval_seconds=3600.0)

    with pytest.raises(RuntimeError, match="quantization failed"):
        quantization_worker._process_job(
            Client(),
            settings,
            repository,
            {"worker_instance_id": "worker", "host_id": "host", "boot_id": "boot"},
            job,
            model_dir,
            tmp_path,
        )

    assert not output_path.exists()
    assert repository.closed == [42]
    assert repository.finalized == []
    assert completed == [
        {"outcome": "FAILED", "exit_code": 1, "end_reason": "QUANTIZATION_FAILED"}
    ]


def test_calibration_tensor_passes_profile_roi_to_shared_preprocessing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    image_path = tmp_path / "image.png"
    success, encoded = cv2.imencode(".png", np.zeros((8, 12, 3), dtype=np.uint8))
    assert success
    image_path.write_bytes(encoded.tobytes())
    roi_mask = RoiMask(
        normalized_points=((0.0, 0.0), (1.0, 0.0), (1.0, 1.0)),
        fill_rgb=(114, 114, 114),
    )
    received: list[RoiMask | None] = []
    expected = np.ones((1, 3, 16, 16), dtype=np.float32)

    def prepare(*args: object) -> SimpleNamespace:
        received.append(args[-1])
        return SimpleNamespace(tensor=expected)

    monkeypatch.setattr(quantize_model, "_decode_and_prepare", prepare)
    result = quantize_model._tensor(
        quantize_model.CalibrationImage(image_path, "image/png"),
        16,
        16,
        roi_mask,
    )

    assert result is expected
    assert received == [roi_mask]


def test_controller_requires_token_and_starts_only_fixed_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested: list[str] = []

    class Container:
        status = "exited"
        started = False

        def reload(self) -> None:
            pass

        def start(self) -> None:
            self.started = True

    container = Container()

    def container_for(name: str) -> Container:
        requested.append(name)
        return container

    monkeypatch.setattr(controller, "CONTROLLER_TOKEN", "secret-token")
    monkeypatch.setattr(controller, "_container", container_for)

    with pytest.raises(HTTPException) as error:
        controller.start_quantization_worker("wrong-token")
    assert error.value.status_code == 403

    result = controller.start_quantization_worker("secret-token")
    assert result == {"status": "started"}
    assert requested == ["liiklus-quantization"]
    assert container.started is True
