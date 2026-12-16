"""HTTP client for the Sender Service API v1 (the only coupling between the two services)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx


class SenderUnavailable(Exception):
    """Network failure, timeout or 5xx: outcome of a mutating call is unknown -> retry idempotently."""


class SenderApiError(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int | None = None,
                 details: dict | None = None) -> None:
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.details = details or {}


class SenderClient:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 30.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        host = httpx.URL(base_url).host
        loopback = host in ("127.0.0.1", "localhost", "::1")
        # Never route loopback traffic through an environment proxy (the API key must stay local).
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                         trust_env=not loopback,
                                         headers={"Authorization": f"Bearer {api_key}",
                                                  "User-Agent": "conbot/1.0"})

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, path, **kwargs)
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            raise SenderUnavailable(type(exc).__name__) from None
        if response.status_code >= 500:
            raise SenderUnavailable(f"http {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise SenderUnavailable("invalid response body") from None
        if response.status_code >= 400:
            err = body.get("error", {}) if isinstance(body, dict) else {}
            raise SenderApiError(response.status_code, err.get("code", "error"), err.get("message", ""),
                                 err.get("retry_after"), err.get("details"))
        return body

    async def health(self) -> dict:
        return await self._request("GET", "/health")

    async def account_status(self, refresh: bool = False) -> dict:
        return await self._request("GET", "/v1/account/status", params={"refresh": "true"} if refresh else None)

    async def inspect(self, chat: int | str) -> dict:
        return await self._request("POST", "/v1/destinations/inspect", json={"chat": chat})

    async def upload_asset(self, path: Path, *, sha256: str, mime_type: str | None, file_name: str | None) -> dict:
        data = {"sha256": sha256}
        if mime_type:
            data["mime_type"] = mime_type
        if file_name:
            data["file_name"] = file_name
        with open(path, "rb") as fh:
            files = {"file": (file_name or "media.bin", fh, mime_type or "application/octet-stream")}
            return await self._request("POST", "/v1/assets", data=data, files=files)

    async def create_job(self, idempotency_key: str, body: dict | str) -> dict:
        """``body`` may be the frozen canonical JSON string: it is sent byte-for-byte on every retry."""
        if isinstance(body, str):
            return await self._request("POST", "/v1/jobs", content=body.encode("utf-8"),
                                       headers={"Idempotency-Key": idempotency_key,
                                                "Content-Type": "application/json"})
        return await self._request("POST", "/v1/jobs", json=body, headers={"Idempotency-Key": idempotency_key})

    async def get_job(self, job_id: str) -> dict:
        return await self._request("GET", f"/v1/jobs/{job_id}")

    async def list_jobs(self, page: int = 1, per_page: int = 20) -> dict:
        return await self._request("GET", "/v1/jobs", params={"page": page, "per_page": per_page})

    async def find_job_by_key(self, idempotency_key: str) -> dict | None:
        """Authenticated reconciliation: the job a key created (any body), or None."""
        body = await self._request("GET", "/v1/jobs", params={"idempotency_key": idempotency_key, "per_page": 1})
        items = body.get("items") or []
        return items[0] if items else None

    async def release_job(self, job_id: str, cancel_targets: list[int]) -> dict:
        return await self._request("POST", f"/v1/jobs/{job_id}/release", json={"cancel_targets": cancel_targets})

    async def cancel_job(self, job_id: str, targets: list[int] | None = None) -> dict:
        body = {"targets": targets} if targets else None
        return await self._request("POST", f"/v1/jobs/{job_id}/cancel", json=body)
