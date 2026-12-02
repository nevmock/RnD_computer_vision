"""Antrean kirim lokal (file SQLite) supaya data tidak hilang saat backend mati / internet putus.

Alur: data masuk antrean dulu → dikirim → jika berhasil, dihapus dari antrean.
Jika gagal sementara (backend mati, timeout) → dicoba lagi nanti dengan jeda yang makin lama (maks 5 menit).
Jika ditolak permanen (mis. HTTP 422 data tidak valid) → ditandai `failed` dan tidak dikirim ulang.

- Hitungan (traffic) disimpan per kunci bucket (cctv, bucketStart, vehicleType). Nilai baru MENIMPA
  nilai lama dan menaikkan `version`; baris hanya dihapus jika version-nya sama dengan yang dikirim
  (supaya nilai yang lebih baru tidak ikut terhapus).
- Pelanggaran disimpan per externalId beserta foto .jpg.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Iterable, List, Optional

KIND_TRAFFIC = "traffic"
KIND_VIOLATION = "violation"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS send_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT    NOT NULL,                 -- 'traffic' atau 'violation'
    dedupe_key      TEXT    NOT NULL UNIQUE,          -- kunci agar data yang sama tidak dobel
    payload         TEXT    NOT NULL,                 -- isi JSON yang akan dikirim
    image           BLOB,                             -- foto bukti (khusus pelanggaran)
    version         INTEGER NOT NULL DEFAULT 1,
    attempts        INTEGER NOT NULL DEFAULT 0,       -- sudah berapa kali gagal
    next_attempt_at REAL    NOT NULL DEFAULT 0,       -- kapan boleh dicoba lagi (detik epoch)
    failed          INTEGER NOT NULL DEFAULT 0,       -- 1 = ditolak permanen, tidak dikirim lagi
    last_error      TEXT,
    created_at      REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS send_queue_due ON send_queue (failed, kind, next_attempt_at);
"""


@dataclass
class QueueItem:
    id: int
    kind: str
    payload: dict
    image: Optional[bytes]
    version: int
    attempts: int


class SendQueue:
    def __init__(self, path: str, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)

    # ---------- simpan ----------
    def save_traffic(self, items: Iterable[dict]) -> int:
        """Simpan / timpa hitungan bucket. Kembalikan jumlah item."""
        now = self._clock()
        rows = [(KIND_TRAFFIC, _traffic_key(it), json.dumps(it, separators=(",", ":")), now, now) for it in items]
        if not rows:
            return 0
        with self._lock:
            self._db.executemany(
                """INSERT INTO send_queue (kind, dedupe_key, payload, next_attempt_at, created_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(dedupe_key) DO UPDATE SET
                     payload = excluded.payload, version = send_queue.version + 1,
                     attempts = 0, next_attempt_at = excluded.next_attempt_at, failed = 0, last_error = NULL""",
                rows,
            )
        return len(rows)

    def save_violation(self, meta: dict, image_jpeg: bytes) -> bool:
        """Simpan pelanggaran. False jika externalId yang sama sudah ada di antrean."""
        now = self._clock()
        with self._lock:
            cur = self._db.execute(
                """INSERT OR IGNORE INTO send_queue (kind, dedupe_key, payload, image, next_attempt_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (KIND_VIOLATION, "v:" + meta["externalId"], json.dumps(meta, separators=(",", ":")),
                 sqlite3.Binary(image_jpeg), now, now),
            )
        return cur.rowcount == 1

    # ---------- baca ----------
    def ready_to_send(self, kind: str, limit: int) -> List[QueueItem]:
        """Item yang belum gagal permanen dan sudah boleh dicoba (jedanya sudah lewat)."""
        with self._lock:
            cur = self._db.execute(
                """SELECT id, kind, payload, image, version, attempts FROM send_queue
                   WHERE failed = 0 AND kind = ? AND next_attempt_at <= ?
                   ORDER BY id LIMIT ?""",
                (kind, self._clock(), limit),
            )
            return [QueueItem(r[0], r[1], json.loads(r[2]), r[3], r[4], r[5]) for r in cur.fetchall()]

    def counts(self) -> dict:
        """Ringkasan isi antrean, mis. {"traffic": 2, "violation_failed": 1}. Kosong = semua terkirim."""
        with self._lock:
            cur = self._db.execute("SELECT kind, failed, COUNT(*) FROM send_queue GROUP BY kind, failed")
            out = {}
            for kind, failed, n in cur.fetchall():
                out[f"{kind}{'_failed' if failed else ''}"] = n
            return out

    # ---------- hasil kirim ----------
    def mark_sent(self, items: Iterable[QueueItem]) -> None:
        """Berhasil terkirim → hapus dari antrean."""
        with self._lock:
            self._db.executemany("DELETE FROM send_queue WHERE id = ? AND version = ?",
                                 [(it.id, it.version) for it in items])

    def retry_later(self, items: Iterable[QueueItem], error: str, max_wait_sec: float = 300.0) -> None:
        """Gagal sementara → coba lagi nanti. Jeda: 2, 4, 8, ... detik, maksimal 5 menit."""
        now = self._clock()
        with self._lock:
            self._db.executemany(
                """UPDATE send_queue SET attempts = attempts + 1, last_error = ?,
                   next_attempt_at = ? WHERE id = ? AND version = ?""",
                [(error[:500], now + min(max_wait_sec, 2.0 ** min(it.attempts + 1, 16)), it.id, it.version)
                 for it in items],
            )

    def mark_failed(self, items: Iterable[QueueItem], error: str) -> None:
        """Ditolak permanen oleh backend → tandai gagal (diperiksa manual, tidak dikirim lagi)."""
        with self._lock:
            self._db.executemany(
                "UPDATE send_queue SET failed = 1, last_error = ? WHERE id = ? AND version = ?",
                [(error[:500], it.id, it.version) for it in items],
            )

    def delete_older_than(self, seconds: float = 7 * 24 * 3600) -> int:
        """Buang baris yang lebih tua dari batas (termasuk yang gagal) supaya file tidak membesar terus."""
        with self._lock:
            cur = self._db.execute("DELETE FROM send_queue WHERE created_at < ?", (self._clock() - seconds,))
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._db.close()


def _traffic_key(item: dict) -> str:
    return f"t:{item['cctvCode']}|{item['bucketStart']}|{item['vehicleType']}"
