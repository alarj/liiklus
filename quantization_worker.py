from __future__ import annotations

import json
import os
import socket
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

from database import OracleRepository
from ords_client import OrdsClient, OrdsSettings, QUANTIZATION_JOB_TYPE


def _model_path(model_dir: Path, filename: str) -> Path:
    if not filename or Path(filename).name != filename:
        raise RuntimeError(f"Model name must be a filename: {filename!r}")
    path = (model_dir / filename).resolve()
    if path.parent != model_dir:
        raise RuntimeError(f"Model path leaves MODEL_DIR: {filename!r}")
    return path


def _quantize_reserved_model(
    context: dict[str, Any],
    repository: OracleRepository,
    model_dir: Path,
    training_root: Path,
) -> dict[str, Any]:
    from tools.quantize_model import quantize_reserved_model

    return quantize_reserved_model(context, repository, model_dir, training_root)


def _identity() -> dict[str, str]:
    boot_id_path = Path("/proc/sys/kernel/random/boot_id")
    boot_id = boot_id_path.read_text(encoding="utf-8").strip()
    return {
        "worker_instance_id": f"liiklus-quantization-{uuid.uuid4().hex}",
        "host_id": socket.gethostname(),
        "boot_id": boot_id,
    }


class Heartbeat:
    def __init__(
        self,
        client: OrdsClient,
        job: dict[str, Any],
        identity: dict[str, str],
        interval_seconds: float,
    ) -> None:
        self.client = client
        self.job = job
        self.identity = identity
        self.interval_seconds = interval_seconds
        self.stop_event = threading.Event()
        self.error: Exception | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> "Heartbeat":
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop_event.set()
        self.thread.join()
        if self.error is not None:
            raise RuntimeError("Quantization heartbeat failed") from self.error

    def _run(self) -> None:
        while not self.stop_event.wait(self.interval_seconds):
            try:
                self.client.heartbeat(self.job, self.identity)
            except Exception as exc:
                self.error = exc
                self.stop_event.set()
                return


def _interrupt_recovered_job(
    client: OrdsClient,
    repository: OracleRepository,
    identity: dict[str, str],
    job: dict[str, Any],
) -> None:
    try:
        model_id = int(job["application_job_id"])
        repository.close_model_reservation(model_id)
    finally:
        client.complete(
            job,
            identity,
            outcome="INTERRUPTED",
            exit_code=1,
            end_reason="WORKER_RESTARTED",
        )


def _process_job(
    client: OrdsClient,
    settings: OrdsSettings,
    repository: OracleRepository,
    identity: dict[str, str],
    job: dict[str, Any],
    model_dir: Path,
    training_root: Path,
) -> None:
    if job.get("job_type_code") != QUANTIZATION_JOB_TYPE:
        client.complete(
            job,
            identity,
            outcome="FAILED",
            exit_code=1,
            end_reason="UNSUPPORTED_JOB_TYPE",
        )
        return
    model_id = int(job["application_job_id"])
    context = repository.quantization_context(model_id)
    if int(context["ords_job_id"]) != int(job["job_id"]):
        raise RuntimeError("ORDS job does not match the model reservation")
    output_path = _model_path(model_dir, str(context["filename"]))
    try:
        client.start(job, identity)
        with Heartbeat(
            client,
            job,
            identity,
            settings.heartbeat_interval_seconds,
        ):
            summary = _quantize_reserved_model(
                context, repository, model_dir, training_root
            )
        repository.finalize_quantized_model(model_id, str(summary["output_sha256"]))
    except Exception:
        output_path.unlink(missing_ok=True)
        repository.close_model_reservation(model_id)
        try:
            client.complete(
                job,
                identity,
                outcome="FAILED",
                exit_code=1,
                end_reason="QUANTIZATION_FAILED",
            )
        finally:
            raise
    client.complete(
        job,
        identity,
        outcome="SUCCEEDED",
        exit_code=0,
        end_reason="COMPLETED",
    )
    print(json.dumps(summary, ensure_ascii=False), flush=True)


def main() -> int:
    settings = OrdsSettings.from_environment()
    client = OrdsClient(settings)
    repository = OracleRepository.from_env()
    identity = _identity()
    model_dir = Path(os.getenv("MODEL_DIR", "/app/models")).resolve()
    training_root = Path(
        os.getenv("TRAINING_POOL_DIR", "/srv/liiklus/training_pool")
    ).resolve()
    try:
        startup = client.worker_startup(identity)
        active_job = startup.get("active_job")
        if isinstance(active_job, dict):
            _interrupt_recovered_job(client, repository, identity, active_job)
        while repository.has_pending_quantizations():
            job = client.claim(identity, uuid.uuid4().hex)
            if job is None:
                time.sleep(settings.claim_interval_seconds)
                continue
            try:
                _process_job(
                    client,
                    settings,
                    repository,
                    identity,
                    job,
                    model_dir,
                    training_root,
                )
            except Exception:
                traceback.print_exc()
    finally:
        repository.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
