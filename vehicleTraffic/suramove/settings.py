"""Pengaturan koneksi ke backend SURAMOVE, dibaca dari environment variable / file `.env`.

Salin `.env.example` menjadi `.env`, lalu isi:
    SURAMOVE_API_URL  alamat backend, mis. http://localhost:3001 (tanpa /api/v1/ai)
    SURAMOVE_API_KEY  sama dengan AI_API_KEY di .env backend
Jika keduanya kosong, worker tetap jalan tetapi TIDAK mengirim data (mode lihat saja).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional

REQUIRED = ("SURAMOVE_API_URL", "SURAMOVE_API_KEY")
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # folder vehicleTraffic


@dataclass(frozen=True)
class Settings:
    api_url: str                              # mis. http://localhost:3001
    api_key: str                              # sama dengan AI_API_KEY di backend
    bucket_minutes: int = 5                   # lebar bucket hitungan (menit)
    send_interval_sec: float = 30.0           # seberapa sering hitungan dikirim ulang (nilai kumulatif)
    heartbeat_interval_sec: float = 60.0      # seberapa sering mengabari "kamera ini masih diproses"
    send_queue_path: str = "suramove_send_queue.sqlite3"   # file antrean kirim lokal
    request_timeout_sec: float = 10.0

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        """Baca pengaturan dari environment. ValueError jika variabel wajib belum diisi."""
        env = os.environ if env is None else env
        missing = [name for name in REQUIRED if not (env.get(name) or "").strip()]
        if missing:
            raise ValueError("Env belum diisi: " + ", ".join(missing))
        return cls(
            api_url=env["SURAMOVE_API_URL"].strip().rstrip("/"),
            api_key=env["SURAMOVE_API_KEY"].strip(),
            bucket_minutes=int(env.get("SURAMOVE_BUCKET_MINUTES", 5)),
            send_interval_sec=float(env.get("SURAMOVE_SEND_INTERVAL_SEC", 30)),
            heartbeat_interval_sec=float(env.get("SURAMOVE_HEARTBEAT_INTERVAL_SEC", 60)),
            # path relatif dihitung dari folder vehicleTraffic, bukan dari folder tempat perintah dijalankan
            send_queue_path=os.path.join(PROJECT_DIR, env.get("SURAMOVE_SEND_QUEUE_PATH", "suramove_send_queue.sqlite3")),
            request_timeout_sec=float(env.get("SURAMOVE_TIMEOUT_SEC", 10)),
        )
