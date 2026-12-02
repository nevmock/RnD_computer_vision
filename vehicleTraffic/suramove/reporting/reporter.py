"""Reporter: satu-satunya objek yang dipakai pipeline untuk mengirim data ke backend SURAMOVE.

    reporter = create_reporter("DEV-PAHLAWAN")    # DisabledReporter jika .env belum diisi
    reporter.start()                              # mulai thread pengirim di belakang layar
    reporter.record_vehicle("RODA_DUA")           # 1 kendaraan masuk zona hitung
    reporter.report_violation("RODA_DUA", jpg)    # 1 pelanggaran lawan arah + foto bukti
    reporter.stop()                               # saat keluar: kirim sisa data

Semua pengiriman HTTP terjadi di thread latar belakang, jadi pengolahan video tidak pernah
menunggu jaringan. Jika backend mati, data menunggu di antrean kirim (SQLite) dan dikirim ulang otomatis.

Yang dikirim (kontrak: docs/03 §9):
- hitungan per bucket 5 menit  → POST /api/v1/ai/ingest/traffic-counts  (tiap 30 detik)
- heartbeat "kamera masih diproses" → POST /api/v1/ai/ingest/heartbeat (tiap 60 detik)
- pelanggaran + foto           → POST /api/v1/ai/ingest/violations      (segera)
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Mapping, Optional

from ..detection.vehicle import VEHICLE_TYPES
from ..settings import Settings
from .api_client import ApiClient, ApiError
from .bucket_counter import BucketCounter, iso_z, utc_now
from .send_queue import KIND_TRAFFIC, KIND_VIOLATION, SendQueue

log = logging.getLogger("suramove")

TRAFFIC_BATCH = 500      # maksimal item per request (batas backend)
VIOLATION_BATCH = 20     # maksimal pelanggaran dicoba per putaran


def create_reporter(cctv_code: str, env: Optional[Mapping[str, str]] = None):
    """Reporter aktif jika SURAMOVE_API_URL & SURAMOVE_API_KEY diisi; jika tidak, DisabledReporter."""
    try:
        settings = Settings.from_env(env)
    except ValueError as exc:
        print(f"[SURAMOVE] pengiriman ke backend NONAKTIF ({exc}) — video tetap diproses", flush=True)
        return DisabledReporter()
    print(f"[SURAMOVE] kirim ke {settings.api_url} sebagai CCTV {cctv_code}", flush=True)
    return Reporter(cctv_code, settings)


class Reporter:
    enabled = True

    def __init__(self, cctv_code: str, settings: Settings, client: Optional[ApiClient] = None,
                 queue: Optional[SendQueue] = None, counter: Optional[BucketCounter] = None,
                 clock=time.time):
        self.cctv_code = cctv_code
        self.settings = settings
        self.client = client or ApiClient(settings.api_url, settings.api_key, settings.request_timeout_sec)
        self.queue = queue or SendQueue(settings.send_queue_path, clock=clock)
        self.counter = counter or BucketCounter(settings.bucket_minutes)
        self._clock = clock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._next_send = 0.0
        self._next_heartbeat = 0.0
        self._next_cleanup = 0.0

    # ---------- dipanggil pipeline ----------
    def start(self) -> "Reporter":
        """Mulai thread pengirim (aman dipanggil berkali-kali)."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="suramove-reporter", daemon=True)
            self._thread.start()
        return self

    def stop(self, send_remaining: bool = True, timeout: float = 10.0) -> None:
        """Hentikan thread. Secara bawaan mencoba mengirim sisa data dulu."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        if send_remaining:
            self.send_now()
        self.queue.close()

    def record_vehicle(self, vehicle_type: str, at: Optional[datetime] = None,
                       speed_kmh: Optional[float] = None) -> None:
        """Catat 1 kendaraan yang masuk zona hitung."""
        self.counter.add(self.cctv_code, vehicle_type, at=at, speed_kmh=speed_kmh)

    def report_violation(self, vehicle_type: str, image_jpeg: bytes, occurred_at: Optional[datetime] = None,
                         description: Optional[str] = None, confidence: Optional[float] = None,
                         plate_number: Optional[str] = None, violation_type: str = "CONTRAFLOW",
                         external_id: Optional[str] = None) -> str:
        """Masukkan 1 pelanggaran + foto .jpg ke antrean kirim. Kembalikan externalId-nya."""
        if vehicle_type not in VEHICLE_TYPES:
            raise ValueError(f"vehicle_type tidak dikenal: {vehicle_type}")
        at = occurred_at or utc_now()
        # externalId unik: <kode CCTV>-<waktu UTC>-<8 karakter acak>. Backend menolak dobel berdasarkan ini.
        external_id = external_id or f"{self.cctv_code}-{at.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"
        meta = {
            "externalId": external_id,
            "cctvCode": self.cctv_code,
            "type": violation_type,
            "vehicleType": vehicle_type,
            "occurredAt": iso_z(at),
            "plateNumber": plate_number,
            "description": description,
            "confidence": None if confidence is None else round(float(confidence), 3),
        }
        self.queue.save_violation(meta, image_jpeg)
        return external_id

    # ---------- pekerjaan thread pengirim ----------
    def send_now(self) -> None:
        """Pindahkan hitungan ke antrean lalu kirim semua yang siap (dipakai saat stop & di test)."""
        self.queue.save_traffic(self.counter.take_changes())
        self._send_traffic()
        self._send_violations()

    def tick(self) -> None:
        """Satu putaran kerja thread pengirim (dipanggil tiap 1 detik)."""
        now = self._clock()
        if now >= self._next_send:
            self.queue.save_traffic(self.counter.take_changes())
            self._next_send = now + self.settings.send_interval_sec
        if now >= self._next_heartbeat:
            self._send_heartbeat()
            self._next_heartbeat = now + self.settings.heartbeat_interval_sec
        if now >= self._next_cleanup:
            self.queue.delete_older_than()
            self._next_cleanup = now + 3600
        self._send_traffic()
        self._send_violations()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # thread tidak boleh mati karena satu error
                log.exception("Reporter: putaran kirim gagal")
            self._stop.wait(1.0)

    def _send_heartbeat(self) -> None:
        try:
            self.client.send_heartbeat([self.cctv_code])
        except ApiError as exc:
            log.warning("Heartbeat gagal: %s", exc)

    def _send_traffic(self) -> None:
        items = self.queue.ready_to_send(KIND_TRAFFIC, TRAFFIC_BATCH)
        if not items:
            return
        try:
            result = self.client.send_traffic_counts([it.payload for it in items])
        except ApiError as exc:
            self._handle_error(items, exc)
            return
        rejected = result.get("rejected") if isinstance(result, dict) else None
        if rejected:
            log.warning("Backend menolak %d item hitungan: %s", len(rejected), str(rejected)[:300])
        self.queue.mark_sent(items)

    def _send_violations(self) -> None:
        for item in self.queue.ready_to_send(KIND_VIOLATION, VIOLATION_BATCH):
            try:
                self.client.send_violation(item.payload, item.image or b"")
            except ApiError as exc:
                if exc.status == 409:          # externalId sudah ada di backend → anggap terkirim
                    self.queue.mark_sent([item])
                    continue
                self._handle_error([item], exc)
                if exc.retryable:              # backend/jaringan bermasalah: tunggu putaran berikutnya
                    return
                continue
            self.queue.mark_sent([item])

    def _handle_error(self, items, exc: ApiError) -> None:
        detail = f"{exc} {exc.body}".strip()
        if exc.retryable:
            log.warning("Kirim ke backend gagal, dicoba ulang nanti: %s", detail)
            self.queue.retry_later(items, detail)
        else:
            log.error("Backend menolak permanen (%d item ditandai failed): %s", len(items), detail)
            self.queue.mark_failed(items, detail)


class DisabledReporter:
    """Dipakai jika .env belum diisi: semua method ada tetapi tidak melakukan apa-apa."""

    enabled = False

    def start(self):
        return self

    def stop(self, *args, **kwargs):
        pass

    def record_vehicle(self, *args, **kwargs):
        pass

    def report_violation(self, *args, **kwargs):
        return None

    def send_now(self):
        pass

    def tick(self):
        pass
