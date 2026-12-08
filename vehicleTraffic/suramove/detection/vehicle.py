"""Data kendaraan hasil deteksi + pemetaan kelas COCO ke jenis kendaraan SURAMOVE.

Model YOLO bawaan dilatih dengan dataset COCO, jadi labelnya bahasa Inggris (car, motorcycle, ...).
Backend SURAMOVE memakai 4 jenis kendaraan (enum `VehicleType`):
    RODA_DUA, RODA_TIGA, RODA_EMPAT, TRUK_BUS
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

VEHICLE_TYPES = ("RODA_DUA", "RODA_TIGA", "RODA_EMPAT", "TRUK_BUS")

# Nomor kelas COCO → nama label (untuk ditampilkan di layar)
COCO_LABELS = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}

# Nomor kelas COCO → jenis kendaraan di backend. RODA_TIGA belum ada di COCO (perlu model custom).
COCO_TO_VEHICLE_TYPE = {
    3: "RODA_DUA",    # motorcycle
    2: "RODA_EMPAT",  # car
    5: "TRUK_BUS",    # bus
    7: "TRUK_BUS",    # truck
}

# Kelas yang dideteksi model (dipakai sebagai `classes=` di YOLO). Kelas lain (orang, sepeda, ...) diabaikan.
COCO_CLASSES_TO_DETECT = sorted(COCO_TO_VEHICLE_TYPE)


def vehicle_type_from_coco(class_id: int) -> Optional[str]:
    """Jenis kendaraan backend untuk nomor kelas COCO, atau None jika kelas itu tidak dipakai."""
    return COCO_TO_VEHICLE_TYPE.get(int(class_id))


@dataclass(frozen=True)
class Vehicle:
    """Satu kendaraan di satu frame."""
    track_id: int                       # nomor unik dari tracker, sama selama kendaraan terlihat
    class_id: int                       # nomor kelas COCO
    label: str                          # "car", "motorcycle", ...
    vehicle_type: str                   # "RODA_DUA", "RODA_EMPAT", "TRUK_BUS"
    confidence: float                   # keyakinan model 0..1
    box: Tuple[int, int, int, int]      # kotak (x1, y1, x2, y2) dalam piksel

    @property
    def bottom_center(self) -> Tuple[int, int]:
        """Titik bawah-tengah kotak (posisi roda). Dipakai untuk cek zona & arah gerak."""
        x1, _, x2, y2 = self.box
        return ((x1 + x2) // 2, y2)
