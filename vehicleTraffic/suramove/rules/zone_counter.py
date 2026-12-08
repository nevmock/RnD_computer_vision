"""Aturan ZONA HITUNG: hitung setiap kendaraan SEKALI saat pertama kali masuk zona.

Zona hitung digambar dengan editor `edit_zones.py` (tombol 1) dan disimpan sebagai
`aiConfig.countZone` di file kamera.

Titik yang dicek adalah titik BAWAH-TENGAH kotak kendaraan (posisi roda), karena lebih stabil
daripada titik tengah kotak.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence

from .geometry import Point, point_in_polygon


@dataclass
class _TrackState:
    was_inside: bool = False
    last_seen: int = 0


class ZoneCounter:
    def __init__(self, zone: Sequence[Point], forget_after_frames: int = 900):
        """
        zone                : titik-titik polygon zona hitung. Kosong / < 3 titik = penghitungan nonaktif.
        forget_after_frames : data kendaraan yang tidak terlihat selama ini dibuang supaya memori
                              tidak tumbuh terus (900 frame ≈ 30 detik pada 30 fps).
        """
        self.zone = [(float(x), float(y)) for x, y in zone]
        self.forget_after_frames = forget_after_frames
        self.total = 0
        self._tracks: Dict[int, _TrackState] = {}
        self._counted: Dict[int, int] = {}   # track_id → frame terakhir terlihat (sudah dihitung)

    @property
    def enabled(self) -> bool:
        return len(self.zone) >= 3

    def update(self, track_id: int, point: Point, frame_index: int) -> bool:
        """Panggil sekali per kendaraan per frame. True = kendaraan ini BARU SAJA masuk zona (dihitung)."""
        if not self.enabled:
            return False
        tid = int(track_id)
        if tid in self._counted:             # sudah pernah dihitung → jangan dihitung lagi
            self._counted[tid] = frame_index
            return False

        state = self._tracks.setdefault(tid, _TrackState())
        state.last_seen = frame_index
        inside = point_in_polygon(float(point[0]), float(point[1]), self.zone)
        just_entered = inside and not state.was_inside
        state.was_inside = inside
        if not just_entered:
            return False

        self.total += 1
        self._counted[tid] = frame_index
        self._tracks.pop(tid, None)
        return True

    def forget_old_tracks(self, frame_index: int) -> int:
        """Buang data kendaraan yang sudah lama tidak terlihat. Kembalikan jumlah yang dibuang."""
        limit = self.forget_after_frames
        old = [t for t, s in self._tracks.items() if frame_index - s.last_seen > limit]
        for t in old:
            del self._tracks[t]
        old_counted = [t for t, seen in self._counted.items() if frame_index - seen > limit]
        for t in old_counted:
            del self._counted[t]
        return len(old) + len(old_counted)

    def tracked(self) -> int:
        """Jumlah kendaraan yang sedang diingat (untuk cek memori)."""
        return len(self._tracks) + len(self._counted)
