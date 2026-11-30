from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


APPLICATION_CODE = "liiklus"
QUANTIZATION_JOB_TYPE = "model_quantization"


class OrdsError(RuntimeError):
    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class OrdsSettings:
    base_url: str
    client_id: str
    client_secret: str
    request_timeout_seconds: float = 20.0
    claim_interval_seconds: float = 300.0
    heartbeat_interval_seconds: float = 300.0

    @classmethod
    def from_environment(cls) -> "OrdsSettings":
        values = {
            "base_url": os.getenv("ORDS_BASE_URL", "").strip().rstrip("/"),
            "client_id": os.getenv("ORDS_OAUTH_CLIENT_ID", "").strip(),
            "client_secret": os.getenv("ORDS_OAUTH_CLIENT_SECRET", ""),
        }
        if not all(values.values()):
            raise RuntimeError(
                "ORDS_BASE_URL, ORDS_OAUTH_CLIENT_ID and "
                "ORDS_OAUTH_CLIENT_SECRET are required"
            )
        return cls(
            **values,
            request_timeout_seconds=float(os.getenv("ORDS_REQUEST_TIMEOUT_SECONDS", "20")),
            claim_interval_seconds=float(os.getenv("ORDS_CLAIM_INTERVAL_SECONDS", "300")),
            heartbeat_interval_seconds=float(
                os.getenv("ORDS_HEARTBEAT_INTERVAL_SECONDS", "300")
            ),
        )


class OrdsClient:
    def __init__(self, settings: OrdsSettings) -> None:
        self.settings = settings
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_lock = threading.Lock()

    def register_quantization(
        self,
        *,
        model_id: int,
        idempotency_key: str,
        parameters: dict[str, Any],
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "application/jobs",
            {
                "application_code": APPLICATION_CODE,
                "job_type_code": QUANTIZATION_JOB_TYPE,
                "application_job_id": str(model_id),
                "idempotency_key": idempotency_key,
                "previous_job_id": None,
                "parameters": parameters,
            },
        )

    def job_status(self, job_id: int) -> dict[str, Any]:
        query = urllib.parse.urlencode({"application_code": APPLICATION_CODE})
        return self._request("GET", f"application/jobs/{job_id}?{query}")

    def worker_startup(self, identity: dict[str, str]) -> dict[str, Any]:
        return self._request(
            "POST", "worker/startup", {"application_code": APPLICATION_CODE, **identity}
        )

    def claim(
        self, identity: dict[str, str], claim_request_id: str
    ) -> dict[str, Any] | None:
        return self._request(
            "POST",
            "worker/claim",
            {
                "application_code": APPLICATION_CODE,
                "claim_request_id": claim_request_id,
                **identity,
            },
            allow_empty=True,
        )

    def start(self, job: dict[str, Any], identity: dict[str, str]) -> dict[str, Any]:
        return self._worker_request("start", job, identity)

    def heartbeat(
        self, job: dict[str, Any], identity: dict[str, str]
    ) -> dict[str, Any]:
        return self._worker_request("heartbeat", job, identity)

    def complete(
        self,
        job: dict[str, Any],
        identity: dict[str, str],
        *,
        outcome: str,
        exit_code: int,
        end_reason: str,
    ) -> dict[str, Any]:
        body = self._execution_body(job, identity)
        body.update(
            {"outcome": outcome, "exit_code": exit_code, "end_reason": end_reason}
        )
        return self._request(
            "POST", f"worker/jobs/{int(job['job_id'])}/complete", body
        )

    def _worker_request(
        self, action: str, job: dict[str, Any], identity: dict[str, str]
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"worker/jobs/{int(job['job_id'])}/{action}",
            self._execution_body(job, identity),
        )

    @staticmethod
    def _execution_body(
        job: dict[str, Any], identity: dict[str, str]
    ) -> dict[str, Any]:
        return {
            "application_code": APPLICATION_CODE,
            "execution_token": job["execution_token"],
            **identity,
        }

    def _authorization(self, force: bool = False) -> str:
        with self._token_lock:
            now = time.monotonic()
            if not force and self._token and now < self._token_expires_at:
                return self._token
            credentials = base64.b64encode(
                f"{self.settings.client_id}:{self.settings.client_secret}".encode()
            ).decode("ascii")
            request = urllib.request.Request(
                f"{self.settings.base_url}/oauth/token",
                data=urllib.parse.urlencode(
                    {"grant_type": "client_credentials"}
                ).encode("ascii"),
                headers={
                    "Authorization": f"Basic {credentials}",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                method="POST",
            )
            payload = self._open(request)
            token = payload.get("access_token")
            expires_in = payload.get("expires_in")
            if not isinstance(token, str) or not isinstance(expires_in, (int, float)):
                raise OrdsError(
                    "INVALID_TOKEN_RESPONSE",
                    "ORDS OAuth response is missing access_token or expires_in",
                )
            self._token = token
            self._token_expires_at = now + max(1.0, float(expires_in) - 60.0)
            return token

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        allow_empty: bool = False,
    ) -> dict[str, Any] | None:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        for request_attempt in range(3):
            for auth_attempt in range(2):
                try:
                    request = urllib.request.Request(
                        f"{self.settings.base_url}/{path}",
                        data=data,
                        headers={
                            "Authorization": (
                                "Bearer "
                                f"{self._authorization(force=auth_attempt == 1)}"
                            ),
                            "Content-Type": "application/json",
                            "Accept": "application/json",
                        },
                        method=method,
                    )
                    return self._open(request, allow_empty=allow_empty)
                except OrdsError as exc:
                    if exc.status == 401 and auth_attempt == 0:
                        continue
                    transient = exc.code == "NETWORK_ERROR" or (
                        exc.status is not None and exc.status >= 500
                    )
                    if transient and request_attempt < 2:
                        time.sleep(request_attempt + 1)
                        break
                    raise
        raise OrdsError("ORDS_UNAVAILABLE", "ORDS request failed after retries")

    def _open(
        self, request: urllib.request.Request, *, allow_empty: bool = False
    ) -> dict[str, Any] | None:
        try:
            with urllib.request.urlopen(
                request, timeout=self.settings.request_timeout_seconds
            ) as response:
                if response.status == 204 and allow_empty:
                    return None
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {}
            raise OrdsError(
                str(payload.get("error_code") or "HTTP_ERROR"),
                str(payload.get("message") or f"ORDS returned HTTP {exc.code}"),
                exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise OrdsError("NETWORK_ERROR", "ORDS is unavailable") from exc
        if not raw and allow_empty:
            return None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise OrdsError("INVALID_RESPONSE", "ORDS returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise OrdsError("INVALID_RESPONSE", "ORDS response must be an object")
        return payload
