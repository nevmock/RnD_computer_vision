"""SURAMOVE AI worker: hitung kendaraan & deteksi lawan arah dari video CCTV, lalu kirim ke backend.

Struktur paket (urutan = urutan data mengalir):
    video/      baca stream CCTV, tayangkan video beranotasi        (StreamReader, LiveViewServer)
    detection/  deteksi + tracking kendaraan dengan YOLO             (VehicleDetector, Vehicle)
    rules/      aturan: zona hitung & lawan arah                     (ZoneCounter, ContraflowDetector)
    reporting/  kirim hasil ke backend lewat AI Ingest API           (Reporter, ApiClient, SendQueue)
    pipeline.py merangkai semua langkah di atas untuk 1 kamera       (CameraPipeline)

Panduan lengkap: README.md di folder vehicleTraffic.
"""
from .camera_config import CameraConfig
from .pipeline import CameraPipeline, FrameResult
from .settings import Settings

__all__ = ["CameraConfig", "CameraPipeline", "FrameResult", "Settings"]
