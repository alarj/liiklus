from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import struct
from dataclasses import replace
from decimal import Decimal
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import httpx
import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.datastructures import Headers, UploadFile

import app as traffic_app


class FakeRepository:
    def close(self) -> None:
        pass

    def training_history(self, source_sha256: str, camera_profile_id: int) -> None:
        del source_sha256, camera_profile_id
        return None

    def list_camera_profiles(self) -> list[dict[str, object]]:
        return [
            {
                "camera_profile_id": 1,
                "profile_code": "parnu-mnt-karja",
                "profile_version": 1,
                "profile_name": "Pärnu mnt - Karja",
                "sort_order": 10,
                "is_default": 1,
                "source_image_url": None,
                "capture_interval_seconds": None,
                "model_files": ["best.onnx"],
                "vehicle_classes_json": [
                    {"model_index": 0, "code": "bus", "name": "Buss"},
                    {"model_index": 1, "code": "car", "name": "Auto"},
                    {"model_index": 2, "code": "tram", "name": "Tramm"},
                ],
                "roi_mask_json": None,
                "default_confidence": 0.45,
            }
        ]


TEST_USER = traffic_app.User(
    user_id=1,
    public_id="00000000-0000-0000-0000-000000000001",
    email="user@example.test",
    display_name="Test User",
    role_code="USER",
    enabled=True,
)
TEST_ADMIN = replace(
    TEST_USER,
    public_id="00000000-0000-0000-0000-000000000002",
    email="admin@example.test",
    display_name="Test Admin",
    role_code="ADMIN",
)
LIVE_VIEWER_ID = "test-viewer-00000001"


def _live_path(extra_query: str = "") -> str:
    query = f"viewer_id={LIVE_VIEWER_ID}&poll_interval_seconds=5"
    if extra_query:
        query = f"{query}&{extra_query}"
    return f"/api/camera-profiles/parnu-mnt-karja/live-frame?{query}"


@pytest.fixture(scope="module")
def client() -> TestClient:
    environment = {
        "CROSS_CLASS_DEDUP_DEFAULT": "1",
        "CROSS_CLASS_IOU_THRESHOLD": "0.80",
        "GOOGLE_CLIENT_ID": "test.apps.googleusercontent.com",
        "SESSION_SECRET": "test-session-secret",
        "TRAINING_POOL_DIR": "/tmp/liiklus-test-training-pool",
    }
    traffic_app.app.dependency_overrides[traffic_app.current_user] = lambda: TEST_ADMIN
    with patch.dict(os.environ, environment), patch.object(
        traffic_app.OracleRepository, "from_env", return_value=FakeRepository()
    ):
        with TestClient(traffic_app.app) as test_client:
            yield test_client
    traffic_app.app.dependency_overrides.clear()


def _encode(image: np.ndarray, extension: str) -> bytes:
    success, encoded = cv2.imencode(extension, image)
    assert success
    return encoded.tobytes()


def _upload(data: bytes, media_type: str, *, size: int | None = None) -> UploadFile:
    return UploadFile(
        file=BytesIO(data),
        filename="image",
        size=len(data) if size is None else size,
        headers=Headers({"content-type": media_type}),
    )


def _settings() -> traffic_app.Settings:
    return traffic_app.Settings(
        model_dir=traffic_app.Path("/tmp"),
        ort_intra_op_num_threads=3,
        cross_class_dedup_default=1,
        cross_class_iou_threshold=0.80,
        max_upload_bytes=5 * 1024 * 1024,
        max_image_pixels=10_000_000,
        training_pool_dir=traffic_app.Path("/tmp/liiklus-test-training-pool"),
        training_label_confidence=0.25,
        training_image_max_dimension=1280,
        training_jpeg_quality=90,
        training_quick_tags=(
            "Hämar/öö",
            "Sõiduk okste taga",
            "Sõiduk puudu",
            "Valepositiivne",
            "Vihm/lumi",
        ),
        google_client_id="test.apps.googleusercontent.com",
        session_secret="test-session-secret",
        controller_url="http://controller:8000",
        controller_token="test-controller-token",
    )


def test_training_endpoints_require_admin(client: TestClient) -> None:
    traffic_app.app.dependency_overrides[traffic_app.current_user] = lambda: TEST_USER
    try:
        response = client.get("/api/training-pool")
    finally:
        traffic_app.app.dependency_overrides[traffic_app.current_user] = lambda: TEST_ADMIN

    assert response.status_code == 403
    assert response.json()["detail"] == "Administrator access required"


def test_auth_me_exposes_live_history_configuration(client: TestClient) -> None:
    response = client.get("/api/auth/me")

    assert response.status_code == 200
    assert response.json()["live_viewer_history_frames"] == 10


def test_quantization_settings_require_admin_and_are_hidden_from_user(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = SimpleNamespace(
        list_quantization_models=lambda camera_profile_id: [],
        list_training_packages=lambda camera_profile_id: [],
    )
    monkeypatch.setattr(traffic_app, "_repository", lambda request: repository)

    traffic_app.app.dependency_overrides[traffic_app.current_user] = lambda: TEST_USER
    try:
        forbidden = client.get("/api/admin/quantization")
    finally:
        traffic_app.app.dependency_overrides[traffic_app.current_user] = lambda: TEST_ADMIN
    allowed = client.get("/api/admin/quantization")

    project_root = Path(__file__).resolve().parents[1]
    html = (project_root / "ui/index.html").read_text(encoding="utf-8")
    javascript = (project_root / "ui/assets/app-v2.js").read_text(encoding="utf-8")
    assert forbidden.status_code == 403
    assert allowed.status_code == 200
    assert 'id="settingsTab" class="tab hidden"' in html
    assert 'elements.settingsTab.classList.toggle("hidden", !admin)' in javascript


def test_ords_registration_failure_closes_model_reservation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    closed: list[int] = []

    class Repository:
        def list_quantization_models(self, camera_profile_id: int) -> list[dict[str, object]]:
            assert camera_profile_id == 1
            return [{"model_id": 7, "filename": "best.onnx", "precision": "FP32"}]

        def active_model_filenames(self) -> set[str]:
            return {"best.onnx"}

        def reserve_quantized_model(self, **values: object) -> dict[str, object]:
            assert values["output_filename"] == "best INT8.onnx"
            return {
                "model_id": 42,
                "filename": "best INT8.onnx",
                "source_filename": "best.onnx",
                "training_package_name": "Referents",
                "image_count": 12,
            }

        def close_model_reservation(self, model_id: int) -> None:
            closed.append(model_id)

    class FailingOrds:
        def register_quantization(self, **values: object) -> dict[str, object]:
            del values
            raise traffic_app.OrdsError("NETWORK_ERROR", "ORDS is unavailable")

    monkeypatch.setattr(traffic_app, "_repository", lambda request: Repository())
    monkeypatch.setattr(traffic_app, "_ords", lambda request: FailingOrds())
    monkeypatch.setattr(traffic_app, "_verify_csrf", lambda request: None)
    monkeypatch.setattr(
        client.app.state,
        "settings",
        replace(_settings(), model_dir=tmp_path),
    )

    response = client.post(
        "/api/admin/quantization",
        json={
            "profile": "parnu-mnt-karja",
            "source_model_id": 7,
            "training_package_id": "package-1",
        },
    )

    assert response.status_code == 503
    assert closed == [42]


def test_remove_all_training_package_images_uses_single_repository_operation() -> None:
    repository = SimpleNamespace(remove_all_images_from_package=lambda package_id: 3)
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(repository=repository)),
        session={"csrf_token": "test-token"},
        headers={"X-CSRF-Token": "test-token"},
    )

    result = traffic_app.remove_all_training_package_images(
        "package-1", request, TEST_ADMIN
    )

    assert result == {"removed_count": 3}


def test_candidate_details_require_reason_or_tag() -> None:
    with pytest.raises(HTTPException, match="reason or select at least one tag") as error:
        traffic_app._candidate_details("  ", [" "])

    assert error.value.status_code == 422
    assert traffic_app._candidate_details("  Märkus  ", [" Hämar/öö ", "Hämar/öö"]) == (
        "Märkus",
        ["Hämar/öö"],
    )


def test_training_candidate_details_can_be_updated(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updated: dict[str, object] = {}

    class Repository:
        def update_training_image_details(
            self, public_id: str, reason: str | None, tags: list[str]
        ) -> None:
            updated.update(public_id=public_id, reason=reason, tags=tags)

    monkeypatch.setattr(traffic_app, "_repository", lambda request: Repository())
    monkeypatch.setattr(traffic_app, "_verify_csrf", lambda request: None)

    response = client.patch(
        "/api/training-pool/candidate-1",
        json={"reason": "  Uus märkus  ", "tags": ["Hämar/öö", "Hämar/öö"]},
    )

    assert response.status_code == 200
    assert response.json() == {"reason": "Uus märkus", "tags": ["Hämar/öö"]}
    assert updated == {
        "public_id": "candidate-1",
        "reason": "Uus märkus",
        "tags": ["Hämar/öö"],
    }


def test_training_candidate_details_reject_empty_update(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(traffic_app, "_verify_csrf", lambda request: None)

    response = client.patch(
        "/api/training-pool/candidate-1",
        json={"reason": " ", "tags": []},
    )

    assert response.status_code == 422


def test_masked_training_image_download_uses_profile_polygon(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: traffic_app.Path,
) -> None:
    image = np.full((20, 20, 3), (10, 20, 30), dtype=np.uint8)
    image_path = tmp_path / "candidate.png"
    image_path.write_bytes(_encode(image, ".png"))
    profile = replace(
        traffic_app._camera_profiles(FakeRepository().list_camera_profiles())[0],
        roi_mask=traffic_app.RoiMask(
            normalized_points=(
                (0.25, 0.25),
                (0.75, 0.25),
                (0.75, 0.75),
                (0.25, 0.75),
            ),
            fill_rgb=(114, 114, 114),
        ),
    )
    item = {
        "camera_profile_id": profile.camera_profile_id,
        "image_relative_path": image_path.name,
        "stored_media_type": "image/png",
        "original_filename": "kaader.png",
        "auto_source": 1,
        "created": datetime(2026, 11, 28, 20, 45, 30),
    }
    repository = SimpleNamespace(get_training_image=lambda public_id: item)
    monkeypatch.setattr(traffic_app, "_repository", lambda request: repository)
    monkeypatch.setattr(
        traffic_app,
        "_pool_path",
        lambda settings, relative_path: image_path,
    )
    monkeypatch.setattr(
        traffic_app,
        "_camera_profile_by_id",
        lambda request, camera_profile_id: profile,
    )

    response = client.get(
        "/api/training-pool/candidate-1/image?masked=true&download=true"
    )
    decoded = cv2.imdecode(
        np.frombuffer(response.content, dtype=np.uint8),
        cv2.IMREAD_COLOR,
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert 'filename="20261128_204530_kaader_mask.png"' in response.headers["content-disposition"]
    np.testing.assert_array_equal(decoded[0, 0], (114, 114, 114))
    np.testing.assert_array_equal(decoded[10, 10], (10, 20, 30))


def test_training_download_filenames_follow_auto_source() -> None:
    created = datetime(2026, 11, 28, 20, 45, 30)
    automatic = {
        "original_filename": "cam217.jpg",
        "stored_media_type": "image/jpeg",
        "auto_source": 1,
        "created": created,
    }
    manual = {
        "original_filename": "minu-pilt.png",
        "stored_media_type": "image/png",
        "auto_source": 0,
        "created": created,
    }

    assert traffic_app._training_download_filename(automatic) == (
        "20261128_204530_cam217.jpg"
    )
    assert traffic_app._training_download_filename(automatic, "_mask") == (
        "20261128_204530_cam217_mask.jpg"
    )
    assert traffic_app._training_download_filename(manual) == "minu-pilt.png"
    manual["auto_source"] = None
    assert traffic_app._training_download_filename(manual, "_mask") == (
        "minu-pilt_mask.png"
    )


def test_zip_masking_changes_export_bytes_but_not_source_file(tmp_path: Path) -> None:
    source = np.full((20, 20, 3), (10, 20, 30), dtype=np.uint8)
    source_path = tmp_path / "training.png"
    assert cv2.imwrite(str(source_path), source)
    source_bytes = source_path.read_bytes()
    roi_mask = traffic_app.RoiMask(
        normalized_points=((0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0)),
        fill_rgb=(114, 114, 114),
    )

    exported = traffic_app._encode_masked_training_image(
        source_path, "image/png", roi_mask, 90
    )
    decoded = cv2.imdecode(np.frombuffer(exported, dtype=np.uint8), cv2.IMREAD_COLOR)

    assert source_path.read_bytes() == source_bytes
    np.testing.assert_array_equal(decoded[10, 2], (114, 114, 114))
    np.testing.assert_array_equal(decoded[10, 17], (10, 20, 30))


def test_training_classes_follow_package_profile_order() -> None:
    profile = SimpleNamespace(class_codes=("car", "bus", "van-truck"))

    assert traffic_app._training_classes_text(profile) == "car\nbus\nvan-truck\n"


def test_manual_upload_marks_training_candidate_as_non_automatic(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved: dict[str, object] = {}

    def save_candidate(*args: object, **kwargs: object) -> dict[str, object]:
        del args
        saved.update(kwargs)
        return {"id": "candidate-id"}

    monkeypatch.setattr(traffic_app, "_verify_csrf", lambda request: None)
    monkeypatch.setattr(
        traffic_app,
        "_read_upload",
        lambda file, settings: (b"image", 1, 1),
    )
    monkeypatch.setattr(
        traffic_app,
        "_create_training_candidate_from_data",
        save_candidate,
    )

    response = client.post(
        "/api/training-pool",
        files={"file": ("minu-pilt.jpg", b"image", "image/jpeg")},
        data={"reason": "Test"},
    )

    assert response.status_code == 201
    assert saved["auto_source"] == 0


def _enable_live_profile(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> traffic_app.CameraProfile:
    base_profile = traffic_app._camera_profiles(
        FakeRepository().list_camera_profiles()
    )[0]
    profile = replace(
        base_profile,
        source_image_url="https://camera.example.test/current.jpg",
        capture_interval_seconds=5,
    )
    monkeypatch.setattr(
        traffic_app,
        "_camera_profile",
        lambda request, profile_code: profile,
    )
    client.app.state.live_cache = traffic_app.LiveFrameCache(client.app.state.settings)
    return profile


def _live_detection_payload(profile: traffic_app.CameraProfile) -> dict[str, object]:
    return {
        "request_received_at": "2026-11-27T12:00:00+00:00",
        "processing_duration_ms": 12.5,
        "filename": "current.jpg",
        "conf": 0.45,
        "profile": {
            "code": profile.code,
            "version": profile.version,
            "name": profile.name,
        },
        "model": profile.default_model,
        "model_sha256": "a" * 64,
        "cross_class_dedup": 1,
        "cross_class_iou_threshold": 0.8,
        "image_size": {"width": 2, "height": 2},
        "counts": {name: 0 for name in profile.class_codes},
        "total": 0,
        "detections": [],
        "annotated_image": {
            "media_type": "image/jpeg",
            "base64": base64.b64encode(b"annotated-jpeg").decode("ascii"),
        },
    }


def test_live_frame_returns_204_without_detection_when_image_is_unchanged(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_live_profile(client, monkeypatch)
    image = _encode(np.zeros((2, 2, 3), dtype=np.uint8), ".jpg")
    image_hash = hashlib.sha256(image).hexdigest()
    detection_calls = 0

    async def load_camera_image(*args: object) -> tuple[bytes, str, str, int, int]:
        del args
        return image, "image/jpeg", "current.jpg", 2, 2

    async def detect_live_image(*args: object) -> dict[str, object]:
        nonlocal detection_calls
        del args
        detection_calls += 1
        return {}

    monkeypatch.setattr(traffic_app, "_load_camera_image", load_camera_image)
    monkeypatch.setattr(traffic_app, "_detect_live_image", detect_live_image)

    response = client.get(_live_path(f"previous_hash={image_hash}"))

    assert response.status_code == 204
    assert detection_calls == 0


def test_live_frame_sends_changed_image_to_detection_with_selected_options(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _enable_live_profile(client, monkeypatch)
    image = _encode(np.full((2, 2, 3), 20, dtype=np.uint8), ".jpg")
    calls: list[dict[str, object]] = []

    async def load_camera_image(*args: object) -> tuple[bytes, str, str, int, int]:
        del args
        return image, "image/jpeg", "current.jpg", 2, 2

    async def detect_live_image(
        request: object,
        data: bytes,
        media_type: str,
        filename: str,
        params: dict[str, str],
    ) -> dict[str, object]:
        calls.append({
            "request": request,
            "data": data,
            "media_type": media_type,
            "filename": filename,
            "params": params,
        })
        return _live_detection_payload(profile)

    monkeypatch.setattr(traffic_app, "_load_camera_image", load_camera_image)
    monkeypatch.setattr(traffic_app, "_detect_live_image", detect_live_image)

    response = client.get(_live_path(
        "model=best.onnx&conf=0.33&cross_class_dedup=1"
        "&cross_class_iou_threshold=0.7"
    ))

    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0]["data"] == image
    assert calls[0]["media_type"] == "image/jpeg"
    assert calls[0]["filename"] == "current.jpg"
    assert calls[0]["params"] == {
        "profile": "parnu-mnt-karja",
        "model": "best.onnx",
        "conf": "0.33",
        "cross_class_dedup": "1",
        "cross_class_iou_threshold": "0.7",
    }


def test_live_frame_returns_hash_counts_and_annotated_image(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _enable_live_profile(client, monkeypatch)
    image = _encode(np.full((2, 2, 3), 40, dtype=np.uint8), ".jpg")
    detection_payload = _live_detection_payload(profile)
    detection_payload["counts"] = {"bus": 1, "car": 2, "tram": 0}
    detection_payload["total"] = 3

    async def load_camera_image(*args: object) -> tuple[bytes, str, str, int, int]:
        del args
        return image, "image/jpeg", "current.jpg", 2, 2

    async def detect_live_image(*args: object) -> dict[str, object]:
        del args
        return detection_payload

    monkeypatch.setattr(traffic_app, "_load_camera_image", load_camera_image)
    monkeypatch.setattr(traffic_app, "_detect_live_image", detect_live_image)

    response = client.get(_live_path())
    payload = response.json()

    assert response.status_code == 200
    assert payload["image_sha256"] == hashlib.sha256(image).hexdigest()
    assert payload["counts"] == {"bus": 1, "car": 2, "tram": 0}
    assert payload["total"] == 3
    assert payload["annotated_image"] == detection_payload["annotated_image"]


def test_live_detection_cache_coalesces_identical_concurrent_requests() -> None:
    profile = replace(
        traffic_app._camera_profiles(FakeRepository().list_camera_profiles())[0],
        source_image_url="https://camera.example.test/current.jpg",
        capture_interval_seconds=5,
    )
    image = _encode(np.full((2, 2, 3), 60, dtype=np.uint8), ".jpg")

    async def scenario() -> None:
        cache = traffic_app.LiveFrameCache(_settings())

        async def load() -> tuple[bytes, str, str, int, int]:
            return image, "image/jpeg", "current.jpg", 2, 2

        frame = await cache.camera_frame(profile, load)
        detection_calls = 0

        async def detect() -> dict[str, object]:
            nonlocal detection_calls
            detection_calls += 1
            await asyncio.sleep(0.01)
            return {"result": "shared"}

        results = await asyncio.gather(
            cache.detection_result(profile, frame, ("best.onnx", 0.45, 1, 0.8), detect),
            cache.detection_result(profile, frame, ("best.onnx", 0.45, 1, 0.8), detect),
        )

        assert detection_calls == 1
        assert results == [{"result": "shared"}, {"result": "shared"}]

    asyncio.run(scenario())


def test_paused_viewer_keeps_its_clean_frame_while_another_viewer_advances() -> None:
    profile = replace(
        traffic_app._camera_profiles(FakeRepository().list_camera_profiles())[0],
        source_image_url="https://camera.example.test/current.jpg",
        capture_interval_seconds=5,
    )
    images = [
        _encode(np.full((2, 2, 3), value, dtype=np.uint8), ".jpg")
        for value in (80, 100, 120)
    ]

    async def scenario() -> None:
        cache = traffic_app.LiveFrameCache(_settings())

        async def frame_for(data: bytes) -> traffic_app.LiveRawFrame:
            async def load() -> tuple[bytes, str, str, int, int]:
                return data, "image/jpeg", "current.jpg", 2, 2

            return await cache.camera_frame(profile, load)

        first = await frame_for(images[0])
        await cache.record_viewer_frame(1, profile, "viewer-a-00000001", first, 5)
        await cache.record_viewer_frame(1, profile, "viewer-b-00000001", first, 1)
        await cache.pause_viewer(
            1, profile, "viewer-a-00000001", first.image_sha256
        )

        second = await frame_for(images[1])
        await cache.record_viewer_frame(1, profile, "viewer-b-00000001", second, 1)
        third = await frame_for(images[2])
        await cache.record_viewer_frame(1, profile, "viewer-b-00000001", third, 1)

        retained = await cache.training_frame(
            1, profile, "viewer-a-00000001", first.image_sha256
        )
        assert retained.data == images[0]

    asyncio.run(scenario())


def test_live_viewer_keeps_n_plus_one_frames_and_pause_trims_to_anchor() -> None:
    profile = replace(
        traffic_app._camera_profiles(FakeRepository().list_camera_profiles())[0],
        source_image_url="https://camera.example.test/current.jpg",
        capture_interval_seconds=5,
    )
    images = [bytes([value]) for value in (10, 20, 30, 40)]

    async def scenario() -> None:
        settings = replace(_settings(), live_viewer_history_frames=3)
        cache = traffic_app.LiveFrameCache(settings)
        frames: list[traffic_app.LiveRawFrame] = []

        for image in images:
            async def load(data: bytes = image) -> tuple[bytes, str, str, int, int]:
                return data, "image/jpeg", "current.jpg", 1, 1

            frame = await cache.camera_frame(profile, load)
            frames.append(frame)
            await cache.record_viewer_frame(1, profile, LIVE_VIEWER_ID, frame, 5)

        viewer_key = (1, profile.camera_profile_id, LIVE_VIEWER_ID)
        assert cache._viewers[viewer_key].frame_hashes == [
            frame.image_sha256 for frame in frames
        ]

        await cache.pause_viewer(1, profile, LIVE_VIEWER_ID, frames[2].image_sha256)

        viewer = cache._viewers[viewer_key]
        assert viewer.frame_hashes == [frame.image_sha256 for frame in frames[:3]]
        assert viewer.pause_anchor_hash == frames[2].image_sha256
        retained = await cache.training_frame(
            1, profile, LIVE_VIEWER_ID, frames[0].image_sha256
        )
        assert retained.data == images[0]
        await cache.heartbeat(1, profile, LIVE_VIEWER_ID, frames[2].image_sha256)
        with pytest.raises(HTTPException) as error:
            await cache.heartbeat(1, profile, LIVE_VIEWER_ID, frames[1].image_sha256)
        assert error.value.status_code == 409

    asyncio.run(scenario())


def test_live_cache_hard_limit_keeps_referenced_history() -> None:
    profile = replace(
        traffic_app._camera_profiles(FakeRepository().list_camera_profiles())[0],
        source_image_url="https://camera.example.test/current.jpg",
        capture_interval_seconds=5,
    )

    async def scenario() -> None:
        cache = traffic_app.LiveFrameCache(replace(_settings(), live_cache_max_bytes=3))

        async def first_load() -> tuple[bytes, str, str, int, int]:
            return b"one", "image/jpeg", "current.jpg", 1, 1

        first = await cache.camera_frame(profile, first_load)
        await cache.record_viewer_frame(1, profile, LIVE_VIEWER_ID, first, 5)

        async def second_load() -> tuple[bytes, str, str, int, int]:
            return b"two", "image/jpeg", "current.jpg", 1, 1

        with pytest.raises(HTTPException) as error:
            await cache.camera_frame(profile, second_load)

        assert error.value.status_code == 503
        assert error.value.detail == "Live frame cache is full"
        assert cache._latest_hash[profile.camera_profile_id] == first.image_sha256

    asyncio.run(scenario())


def test_late_live_request_cannot_overwrite_a_paused_viewer_frame() -> None:
    profile = replace(
        traffic_app._camera_profiles(FakeRepository().list_camera_profiles())[0],
        source_image_url="https://camera.example.test/current.jpg",
        capture_interval_seconds=5,
    )
    first_image = _encode(np.full((2, 2, 3), 80, dtype=np.uint8), ".jpg")
    late_image = _encode(np.full((2, 2, 3), 120, dtype=np.uint8), ".jpg")

    async def scenario() -> None:
        cache = traffic_app.LiveFrameCache(_settings())

        async def frame_for(data: bytes) -> traffic_app.LiveRawFrame:
            async def load() -> tuple[bytes, str, str, int, int]:
                return data, "image/jpeg", "current.jpg", 2, 2

            return await cache.camera_frame(profile, load)

        first = await frame_for(first_image)
        await cache.record_viewer_frame(1, profile, LIVE_VIEWER_ID, first, 5)
        await cache.pause_viewer(1, profile, LIVE_VIEWER_ID, first.image_sha256)

        late = await frame_for(late_image)
        await cache.record_viewer_frame(1, profile, LIVE_VIEWER_ID, late, 5)

        retained = await cache.training_frame(
            1, profile, LIVE_VIEWER_ID, first.image_sha256
        )
        assert retained.data == first_image

    asyncio.run(scenario())


def test_paused_live_frame_is_saved_to_training_from_clean_cached_image(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _enable_live_profile(client, monkeypatch)
    image = _encode(np.full((2, 2, 3), 140, dtype=np.uint8), ".jpg")
    image_hash = hashlib.sha256(image).hexdigest()
    saved: dict[str, object] = {}

    async def load_camera_image(*args: object) -> tuple[bytes, str, str, int, int]:
        del args
        return image, "image/jpeg", "current.jpg", 2, 2

    async def detect_live_image(*args: object) -> dict[str, object]:
        del args
        return _live_detection_payload(profile)

    def save_candidate(*args: object, **kwargs: object) -> dict[str, object]:
        del args
        saved.update(kwargs)
        return {"id": "candidate-id"}

    monkeypatch.setattr(traffic_app, "_load_camera_image", load_camera_image)
    monkeypatch.setattr(traffic_app, "_detect_live_image", detect_live_image)
    monkeypatch.setattr(traffic_app, "_verify_csrf", lambda request: None)
    monkeypatch.setattr(
        traffic_app, "_create_training_candidate_from_data", save_candidate
    )

    live_response = client.get(_live_path())
    assert live_response.status_code == 200

    pause_response = client.post(
        f"/api/camera-profiles/{profile.code}/live-viewers/{LIVE_VIEWER_ID}/pause",
        json={"image_sha256": image_hash},
    )
    assert pause_response.status_code == 200

    training_response = client.post(
        "/api/training-pool/live-frame",
        json={
            "viewer_id": LIVE_VIEWER_ID,
            "profile": profile.code,
            "image_sha256": image_hash,
            "reason": "Huvitav live-kaader",
            "tags": ["Hämar/öö"],
            "model": profile.default_model,
            "cross_class_dedup": 1,
            "cross_class_iou_threshold": 0.8,
        },
    )

    assert training_response.status_code == 201
    assert saved["source_data"] == image
    assert saved["source_media_type"] == "image/jpeg"
    assert saved["profile"] == profile
    assert saved["auto_source"] == 1


def test_live_frame_rejects_profile_without_source_url(client: TestClient) -> None:
    response = client.get(_live_path())

    assert response.status_code == 422
    assert response.json()["detail"] == "Camera profile does not have a source image URL"


def test_live_frame_returns_502_when_camera_is_unavailable(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_live_profile(client, monkeypatch)

    async def unavailable(
        self: httpx.AsyncClient,
        url: object,
        *args: object,
        **kwargs: object,
    ) -> httpx.Response:
        del self, args, kwargs
        request = httpx.Request("GET", str(url))
        raise httpx.ConnectError("Camera unavailable", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "get", unavailable)

    response = client.get(_live_path())

    assert response.status_code == 502
    assert response.json()["detail"] == "Camera image is unavailable"


def test_camera_profile_accepts_null_and_zero_capture_interval() -> None:
    rows = FakeRepository().list_camera_profiles()
    assert traffic_app._camera_profiles(rows)[0].capture_interval_seconds is None

    rows[0]["source_image_url"] = "https://camera.example.test/current.jpg"
    rows[0]["capture_interval_seconds"] = 0
    assert traffic_app._camera_profiles(rows)[0].capture_interval_seconds == 0


def test_camera_profiles_require_exactly_one_default() -> None:
    rows = FakeRepository().list_camera_profiles()
    rows[0]["is_default"] = 0

    with pytest.raises(RuntimeError, match="Exactly one active default"):
        traffic_app._camera_profiles(rows)


def test_camera_profile_preserves_model_order() -> None:
    rows = FakeRepository().list_camera_profiles()
    rows[0]["model_files"] = ["best v3.onnx", "best v2.onnx", "best.onnx"]

    profile = traffic_app._camera_profiles(rows)[0]

    assert profile.default_model == "best v3.onnx"
    assert profile.model_files == ("best v3.onnx", "best v2.onnx", "best.onnx")
def test_camera_profile_accepts_oracle_json_decimal_numbers() -> None:
    rows = FakeRepository().list_camera_profiles()
    rows[0]["vehicle_classes_json"][0]["model_index"] = Decimal("0")
    rows[0]["roi_mask_json"] = {
        "type": "polygon",
        "fill_rgb": [Decimal("114"), Decimal("114"), Decimal("114")],
        "normalized_points": [
            [Decimal("0"), Decimal("0")],
            [Decimal("1"), Decimal("0")],
            [Decimal("1"), Decimal("1")],
        ],
    }

    profile = traffic_app._camera_profiles(rows)[0]

    assert profile.vehicle_classes[0].model_index == 0
    assert profile.roi_mask is not None
    assert profile.roi_mask.fill_rgb == (114, 114, 114)


def test_small_image_is_not_scaled_and_is_padded_right_and_bottom() -> None:
    image = np.full((550, 1150, 3), (10, 20, 30), dtype=np.uint8)
    data = _encode(image, ".png")

    prepared = traffic_app._decode_and_prepare(data, 1150, 550, 1152, 576, None)

    assert (prepared.resized_width, prepared.resized_height) == (1150, 550)
    rgb_tensor = prepared.tensor[0].transpose(1, 2, 0)
    np.testing.assert_allclose(
        rgb_tensor[549, 1149],
        np.array([30, 20, 10], dtype=np.float32) / 255.0,
        atol=1e-6,
    )
    np.testing.assert_allclose(
        rgb_tensor[550, 0],
        np.full(3, traffic_app.PADDING_VALUE / 255.0, dtype=np.float32),
        atol=1e-6,
    )
    np.testing.assert_allclose(
        rgb_tensor[0, 1150],
        np.full(3, traffic_app.PADDING_VALUE / 255.0, dtype=np.float32),
        atol=1e-6,
    )


def test_large_image_is_scaled_with_aspect_ratio_and_padded() -> None:
    image = np.full((500, 2000, 3), (10, 20, 30), dtype=np.uint8)
    data = _encode(image, ".jpg")

    prepared = traffic_app._decode_and_prepare(data, 2000, 500, 1152, 576, None)

    assert (prepared.resized_width, prepared.resized_height) == (1152, 288)
    assert prepared.resized_width / prepared.resized_height == pytest.approx(4.0)
    rgb_tensor = prepared.tensor[0].transpose(1, 2, 0)
    np.testing.assert_allclose(
        rgb_tensor[288, 0],
        np.full(3, traffic_app.PADDING_VALUE / 255.0, dtype=np.float32),
        atol=1e-6,
    )


def test_roi_mask_keeps_inside_pixel_and_fills_outside_pixel() -> None:
    image = np.full((100, 200, 3), (10, 20, 30), dtype=np.uint8)
    roi_mask = traffic_app.RoiMask(
        normalized_points=((0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)),
        fill_rgb=(114, 114, 114),
    )

    masked = traffic_app._apply_roi_mask(image, roi_mask)

    np.testing.assert_array_equal(masked[0, 0], (114, 114, 114))
    np.testing.assert_array_equal(masked[50, 100], (10, 20, 30))


def test_cam_sized_image_is_masked_and_padded_on_one_canvas() -> None:
    image = np.full((720, 1280, 3), (10, 20, 30), dtype=np.uint8)
    data = _encode(image, ".png")
    roi_mask = traffic_app.RoiMask(
        normalized_points=((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)),
        fill_rgb=(114, 114, 114),
    )

    prepared = traffic_app._decode_and_prepare(
        data, 1280, 720, 1280, 736, roi_mask
    )

    assert prepared.tensor.shape == (1, 3, 736, 1280)
    rgb_tensor = prepared.tensor[0].transpose(1, 2, 0)
    np.testing.assert_allclose(
        rgb_tensor[719, 640],
        np.array([30, 20, 10], dtype=np.float32) / 255.0,
        atol=1e-6,
    )
    np.testing.assert_allclose(
        rgb_tensor[720, 640],
        np.full(3, traffic_app.PADDING_VALUE / 255.0, dtype=np.float32),
        atol=1e-6,
    )


def test_detector_reads_fixed_input_dimensions_from_onnx_shape() -> None:
    detector = traffic_app.Detector.__new__(traffic_app.Detector)
    detector.input = SimpleNamespace(shape=[1, 3, 736, 1280])

    detector._validate_model_input()

    assert detector.input_height == 736
    assert detector.input_width == 1280


def test_detector_rejects_dynamic_image_dimensions() -> None:
    detector = traffic_app.Detector.__new__(traffic_app.Detector)
    detector.input = SimpleNamespace(shape=[1, 3, "height", "width"])

    with pytest.raises(RuntimeError, match="height and width"):
        detector._validate_model_input()


def test_unsupported_media_type_is_rejected() -> None:
    with pytest.raises(HTTPException) as error:
        traffic_app._read_upload(_upload(b"not-an-image", "text/plain"), _settings())

    assert error.value.status_code == 415


def test_file_over_five_mib_is_rejected() -> None:
    upload = _upload(
        b"small-placeholder",
        "image/png",
        size=5 * 1024 * 1024 + 1,
    )

    with pytest.raises(HTTPException) as error:
        traffic_app._read_upload(upload, _settings())

    assert error.value.status_code == 413


def test_image_over_ten_megapixels_is_rejected_before_decode() -> None:
    png_header = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + struct.pack(">II", 4000, 3000)
    )

    with pytest.raises(HTTPException) as error:
        traffic_app._read_upload(_upload(png_header, "image/png"), _settings())

    assert error.value.status_code == 413


def test_cross_class_deduplication_keeps_higher_confidence_duplicate() -> None:
    boxes = np.asarray([[0, 0, 100, 100], [2, 2, 100, 100]], dtype=np.float32)
    confidences = np.asarray([0.78, 0.76], dtype=np.float32)
    class_ids = np.asarray([0, 2], dtype=np.int64)

    kept = traffic_app._cross_class_deduplicate(
        [1, 0], boxes, confidences, class_ids, 0.80
    )

    assert kept == [0]


def test_cross_class_deduplication_keeps_low_iou_different_classes() -> None:
    boxes = np.asarray([[0, 0, 100, 100], [20, 20, 50, 50]], dtype=np.float32)
    confidences = np.asarray([0.78, 0.76], dtype=np.float32)
    class_ids = np.asarray([0, 1], dtype=np.int64)

    kept = traffic_app._cross_class_deduplicate(
        [0, 1], boxes, confidences, class_ids, 0.80
    )

    assert kept == [0, 1]


def test_cross_class_deduplication_does_not_touch_same_class() -> None:
    boxes = np.asarray([[0, 0, 100, 100], [1, 1, 100, 100]], dtype=np.float32)
    confidences = np.asarray([0.78, 0.76], dtype=np.float32)
    class_ids = np.asarray([1, 1], dtype=np.int64)

    kept = traffic_app._cross_class_deduplicate(
        [0, 1], boxes, confidences, class_ids, 0.80
    )

    assert kept == [0, 1]


def test_cross_class_deduplication_suppresses_at_exact_threshold() -> None:
    boxes = np.asarray([[0, 0, 10, 10], [0, 0, 8, 10]], dtype=np.float32)
    confidences = np.asarray([0.78, 0.76], dtype=np.float32)
    class_ids = np.asarray([0, 2], dtype=np.int64)

    kept = traffic_app._cross_class_deduplicate(
        [0, 1], boxes, confidences, class_ids, 0.80
    )

    assert kept == [0]


def test_annotation_scale_grows_with_large_images() -> None:
    small = np.zeros((550, 1150, 3), dtype=np.uint8)
    large = np.zeros((2250, 4000, 3), dtype=np.uint8)

    assert traffic_app._annotation_scale(small) == 1.0
    assert traffic_app._annotation_scale(large) == pytest.approx(4000 / 1152)


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_detection_endpoints_with_synthetic_image(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    data = _encode(image, ".jpg")
    files = {"file": ("blank.jpg", data, "image/jpeg")}
    process_calls = 0
    default_model = client.app.state.default_camera_profile.default_model
    default_detector = client.app.state.detectors[default_model]
    original_infer = default_detector.infer

    def counted_infer(tensor: np.ndarray) -> np.ndarray:
        nonlocal process_calls
        process_calls += 1
        return original_infer(tensor)

    monkeypatch.setattr(default_detector, "infer", counted_infer)

    json_response = client.post("/api/detect", files=files)

    assert json_response.status_code == 200
    assert process_calls == 1
    payload = json_response.json()
    assert payload["filename"] == "blank.jpg"
    assert payload["conf"] == traffic_app.DEFAULT_MODEL_CONFIDENCE
    assert payload["profile"] == {
        "code": "parnu-mnt-karja",
        "version": 1,
        "name": "Pärnu mnt - Karja",
    }
    assert payload["model"] == default_model
    assert payload["cross_class_dedup"] == 1
    assert payload["cross_class_iou_threshold"] == 0.8
    request_received_at = datetime.fromisoformat(
        payload["request_received_at"].replace("Z", "+00:00")
    )
    assert request_received_at.utcoffset().total_seconds() == 0
    assert payload["processing_duration_ms"] >= 0
    assert payload["image_size"] == {"width": 64, "height": 64}
    assert list(payload["counts"]) == ["bus", "car", "tram"]
    assert payload["total"] == sum(payload["counts"].values())
    assert len(json_response.headers["X-Model-SHA256"]) == 64

    image_response = client.post(
        "/api/detect/image?conf=0.25&cross_class_dedup=0",
        files=files,
    )

    assert image_response.status_code == 200
    assert process_calls == 2
    assert image_response.headers["content-type"] == "application/json"
    assert len(image_response.headers["X-Model-SHA256"]) == 64
    image_payload = image_response.json()
    assert image_payload["filename"] == "blank.jpg"
    assert image_payload["conf"] == 0.25
    assert image_payload["profile"] == payload["profile"]
    assert image_payload["model"] == default_model
    assert image_payload["cross_class_dedup"] == 0
    assert "cross_class_iou_threshold" not in image_payload
    image_request_received_at = datetime.fromisoformat(
        image_payload["request_received_at"].replace("Z", "+00:00")
    )
    assert image_request_received_at.utcoffset().total_seconds() == 0
    assert image_payload["processing_duration_ms"] >= 0
    assert image_payload["image_size"] == payload["image_size"]
    assert image_payload["counts"] == payload["counts"]
    assert image_payload["total"] == payload["total"]
    assert image_payload["detections"] == payload["detections"]
    assert image_payload["annotated_image"]["media_type"] == "image/jpeg"
    annotated_jpeg = base64.b64decode(
        image_payload["annotated_image"]["base64"],
        validate=True,
    )
    assert annotated_jpeg.startswith(b"\xff\xd8")

    invalid_model_response = client.post(
        "/api/detect?model=missing.onnx",
        files=files,
    )

    assert invalid_model_response.status_code == 400

    invalid_profile_response = client.post(
        "/api/detect?profile=missing",
        files=files,
    )

    assert invalid_profile_response.status_code == 400
    assert "parnu-mnt-karja" in invalid_profile_response.json()["detail"]

    invalid_dedup_response = client.post(
        "/api/detect?cross_class_dedup=true",
        files=files,
    )
    assert invalid_dedup_response.status_code == 422

    out_of_range_dedup_response = client.post(
        "/api/detect?cross_class_dedup=2",
        files=files,
    )
    assert out_of_range_dedup_response.status_code == 422

    conflicting_response = client.post(
        "/api/detect?cross_class_dedup=0&cross_class_iou_threshold=0.8",
        files=files,
    )
    assert conflicting_response.status_code == 422
