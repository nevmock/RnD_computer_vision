"""Fungsi geometri sederhana yang dipakai aturan (zona hitung & lawan arah).

Sengaja tidak memakai OpenCV supaya bisa dites tanpa video / GPU.
Koordinat memakai sistem gambar: x ke kanan, y ke BAWAH, titik (0, 0) di pojok kiri atas.
"""
from __future__ import annotations

from typing import Sequence, Tuple

Point = Tuple[float, float]


def point_in_polygon(x: float, y: float, polygon: Sequence[Point]) -> bool:
    """True jika titik (x, y) ada di dalam polygon. Titik tepat di garis tepi dianggap di dalam.

    Cara kerja (ray casting): tarik garis dari titik ke kanan, hitung berapa kali memotong
    sisi polygon. Ganjil = di dalam, genap = di luar.
    """
    n = len(polygon)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        # titik tepat di sisi polygon?
        cross = (x - xi) * (yj - yi) - (y - yi) * (xj - xi)
        if abs(cross) < 1e-9 and min(xi, xj) <= x <= max(xi, xj) and min(yi, yj) <= y <= max(yi, yj):
            return True
        if (yi > y) != (yj > y):
            x_cross = xi + (y - yi) * (xj - xi) / (yj - yi)
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def centroid(polygon: Sequence[Point]) -> Point:
    """Titik tengah (rata-rata semua titik) sebuah polygon."""
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return (sum(xs) / len(xs), sum(ys) / len(ys))
