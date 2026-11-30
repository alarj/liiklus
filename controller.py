from __future__ import annotations

import os
import secrets
import threading
import time

import docker
from fastapi import FastAPI, Header, HTTPException, status


CONTROLLER_TOKEN = os.getenv("CONTROLLER_TOKEN", "")
API_CONTAINER = "liiklus-api"
QUANTIZATION_CONTAINER = "liiklus-quantization"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def _authorize(token: str | None) -> None:
    if not CONTROLLER_TOKEN or not token or not secrets.compare_digest(
        token, CONTROLLER_TOKEN
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Controller access denied")


def _container(name: str):
    try:
        return docker.from_env().containers.get(name)
    except docker.errors.NotFound as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Managed container is missing: {name}",
        ) from exc
    except docker.errors.DockerException as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Docker service is unavailable",
        ) from exc


@app.post("/start-quantization-worker")
def start_quantization_worker(
    x_controller_token: str | None = Header(default=None),
) -> dict[str, str]:
    _authorize(x_controller_token)
    container = _container(QUANTIZATION_CONTAINER)
    container.reload()
    if container.status == "running":
        return {"status": "already_running"}
    try:
        container.start()
    except docker.errors.DockerException as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Quantization worker could not be started",
        ) from exc
    return {"status": "started"}


def _restart_api() -> None:
    time.sleep(1.0)
    try:
        _container(API_CONTAINER).restart(timeout=20)
    except Exception:
        return


@app.post("/restart-api", status_code=status.HTTP_202_ACCEPTED)
def restart_api(
    x_controller_token: str | None = Header(default=None),
) -> dict[str, str]:
    _authorize(x_controller_token)
    threading.Thread(target=_restart_api, daemon=True).start()
    return {"status": "accepted"}
