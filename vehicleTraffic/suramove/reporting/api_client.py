"""Klien HTTP ke AI Ingest API backend SURAMOVE (`/api/v1/ai`).

Kontrak lengkap: docs/03-api-contract.md §9 di Project SURAMOVE.
Semua request membawa header `x-api-key`. Respons backend dibungkus "envelope"
`{code, status, message, pagination, data, errors}`; klien ini langsung mengembalikan isi `data`.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import List, Optional, Sequence

import requests

from .bucket_counter import iso_z, utc_now

API_PREFIX = "/api/v1/ai"

# Kode 4xx yang masih layak dicoba ulang: timeout, rate limit, dan API key salah (mungkin sedang diperbaiki).
# 409 tidak termasuk: untuk pelanggaran artinya externalId sudah tersimpan (dianggap terkirim).
RETRYABLE_4XX = {401, 403, 408, 425, 429}


class ApiError(Exception):
    """Request ke backend gagal. `retryable` = boleh dicoba lagi nanti."""

    def __init__(self, message: str, status: Optional[int] = None, body: str = ""):
        super().__init__(message)
        self.status = status      # None = gagal jaringan / timeout (tidak ada jawaban)
        self.body = body

    @property
    def retryable(self) -> bool:
        if self.status is None:
            return True
        if self.status >= 500:
            return True
        return self.status in RETRYABLE_4XX


class ApiClient:
    def __init__(self, api_url: str, api_key: str, timeout: float = 10.0,
                 session: Optional[requests.Session] = None):
        self.base_url = api_url.rstrip("/") + API_PREFIX
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({"x-api-key": api_key, "User-Agent": "suramove-ai-worker/0.2"})

    # ---------- endpoint ----------
    def get_cctvs(self, ai_enabled: bool = True) -> List[dict]:
        """GET /cctvs → daftar CCTV yang boleh diproses AI."""
        data = self._request("GET", "/cctvs", params={"aiEnabled": str(ai_enabled).lower()})
        return data if isinstance(data, list) else []

    def send_traffic_counts(self, items: Sequence[dict]) -> dict:
        """POST /ingest/traffic-counts → {accepted, rejected}."""
        return self._request("POST", "/ingest/traffic-counts", json={"items": list(items)}) or {}

    def send_heartbeat(self, cctv_codes: Sequence[str], at: Optional[datetime] = None) -> dict:
        """POST /ingest/heartbeat → {updated}."""
        body = {"cctvCodes": list(cctv_codes), "at": iso_z(at or utc_now())}
        return self._request("POST", "/ingest/heartbeat", json=body) or {}

    def send_violation(self, meta: dict, image_jpeg: bytes) -> dict:
        """POST /ingest/violations (multipart: meta + image) → {duplicate, id}."""
        files = {"image": (f"{meta['externalId']}.jpg", image_jpeg, "image/jpeg")}
        data = {"meta": json.dumps(meta, separators=(",", ":"))}
        return self._request("POST", "/ingest/violations", data=data, files=files) or {}

    # ---------- bagian dalam ----------
    def _request(self, method: str, path: str, **kwargs):
        try:
            resp = self.session.request(method, self.base_url + path, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise ApiError(f"{method} {path} gagal: {exc}") from exc
        if resp.status_code >= 400:
            raise ApiError(f"{method} {path} → HTTP {resp.status_code}", resp.status_code, resp.text[:500])
        if not resp.content:
            return None
        try:
            payload = resp.json()
        except ValueError:
            return None
        if isinstance(payload, dict) and "data" in payload and "code" in payload:
            return payload["data"]   # buka envelope backend
        return payload
