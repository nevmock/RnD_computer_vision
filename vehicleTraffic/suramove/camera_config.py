"""File kamera: satu file JSON per CCTV di folder `cameras/`.

Bentuknya sengaja SAMA dengan satu baris CCTV di backend (`GET /api/v1/ai/cctvs`), supaya nanti
konfigurasi bisa diambil langsung dari backend tanpa mengubah kode:

    {
      "code": "DEV-PAHLAWAN",                  ← Cctv.code di backend (wajib sama persis)
      "name": "Bandung - Simpang Pahlawan",    ← nama bebas untuk dibaca manusia
      "streamUrl": "https://.../index.m3u8",   ← sumber video
      "liveViewPort": 8007,                    ← port live view (opsional, null = mati)
      "aiConfig": {
        "frameSize": [1280, 720],              ← ukuran frame saat zona digambar
        "countZone": [[x, y], ...],            ← zona hitung (tombol 1 di edit_zones.py)
        "lanes": [{"name": "...", "zone": [[x, y], ...], "direction": [[x1, y1], [x2, y2]]}],
        "contraflow": {"min_distance_px": 40}  ← (opsional) ganti ambang lawan arah
      }
    }
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAMERAS_DIR = os.path.join(PROJECT_DIR, "cameras")
DEFAULT_FRAME_SIZE = (1280, 720)

Point = Tuple[int, int]


def list_cameras() -> List[str]:
    """Nama semua file kamera (tanpa .json)."""
    if not os.path.isdir(CAMERAS_DIR):
        return []
    return sorted(f[:-5] for f in os.listdir(CAMERAS_DIR) if f.endswith(".json"))


def camera_path(name_or_path: str) -> str:
    """'bandung-pahlawan' → <proyek>/cameras/bandung-pahlawan.json. Path file juga diterima."""
    if name_or_path.endswith(".json") or os.sep in name_or_path or "/" in name_or_path:
        return os.path.abspath(name_or_path)
    return os.path.join(CAMERAS_DIR, name_or_path + ".json")


@dataclass
class CameraConfig:
    code: str
    name: str
    stream_url: str
    live_view_port: Optional[int]
    ai_config: dict
    path: str = ""
    raw: dict = field(default_factory=dict)   # isi file asli (untuk disimpan ulang tanpa kehilangan key lain)

    @property
    def frame_size(self) -> Tuple[int, int]:
        width, height = self.ai_config.get("frameSize") or DEFAULT_FRAME_SIZE
        return int(width), int(height)

    @property
    def count_zone(self) -> List[Point]:
        # "top" = nama lama zona hitung (zones.json versi awal)
        points = self.ai_config.get("countZone", self.ai_config.get("top")) or []
        return [(int(round(x)), int(round(y))) for x, y in points]

    # ---------- baca & simpan ----------
    @classmethod
    def load(cls, name_or_path: str) -> "CameraConfig":
        path = camera_path(name_or_path)
        if not os.path.exists(path):
            available = ", ".join(list_cameras()) or "(folder cameras/ kosong)"
            raise FileNotFoundError(f"File kamera tidak ditemukan: {path}\nPilihan: {available}")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data, path)

    @classmethod
    def from_dict(cls, data: dict, path: str = "") -> "CameraConfig":
        code = str(data.get("code") or "").strip()
        if not code:
            raise ValueError(f"'code' wajib diisi di file kamera {path}")
        return cls(
            code=code,
            name=str(data.get("name") or code),
            stream_url=str(data.get("streamUrl") or ""),
            live_view_port=data.get("liveViewPort"),
            ai_config=dict(data.get("aiConfig") or {}),
            path=path,
            raw=data,
        )

    def to_dict(self) -> dict:
        data = dict(self.raw)
        data.update({"code": self.code, "name": self.name, "streamUrl": self.stream_url,
                     "liveViewPort": self.live_view_port, "aiConfig": self.ai_config})
        return data

    def save(self, path: Optional[str] = None) -> str:
        path = path or self.path
        with open(path, "w", encoding="utf-8") as f:
            f.write(to_json_text(self.to_dict()))
        return path


def to_json_text(data: dict) -> str:
    """JSON rapi (indentasi 2) dengan setiap titik [x, y] ditulis dalam satu baris."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    text = re.sub(r"\[\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)\s*\]", r"[\1, \2]", text)
    # panah [[x1, y1], [x2, y2]] juga dibuat satu baris
    text = re.sub(r"\[\s*(\[-?[\d.]+, -?[\d.]+\]),\s*(\[-?[\d.]+, -?[\d.]+\])\s*\]", r"[\1, \2]", text)
    return text + "\n"
