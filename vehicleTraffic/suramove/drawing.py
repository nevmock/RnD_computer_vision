"""Fungsi menggambar di frame (OpenCV): zona, lajur + panah, kotak kendaraan, dan angka total.

Warna OpenCV memakai urutan BGR (Biru, Hijau, Merah), bukan RGB.
"""
from __future__ import annotations

from typing import Sequence, Tuple

import cv2
import numpy as np

from .detection.vehicle import Vehicle
from .rules.contraflow import Lane

FONT = cv2.FONT_HERSHEY_SIMPLEX
WHITE = (255, 255, 255)
RED = (0, 0, 255)
GREEN = (0, 255, 0)
YELLOW = (0, 255, 255)
COUNT_ZONE_COLOR = YELLOW
# Warna lajur ke-1, ke-2, ... (sama dengan editor zona): biru, hijau, oranye, ungu, ...
LANE_COLORS = [(255, 0, 0), (0, 255, 0), (0, 165, 255), (255, 0, 255),
               (255, 255, 0), (180, 105, 255), (0, 128, 255), (128, 0, 128)]


def lane_color(index: int) -> Tuple[int, int, int]:
    return LANE_COLORS[index % len(LANE_COLORS)]


def fill_polygon(frame, points: Sequence, color, alpha: float = 0.25) -> None:
    """Isi polygon dengan warna transparan (alpha 0 = tak terlihat, 1 = pekat)."""
    overlay = frame.copy()
    cv2.fillPoly(overlay, [np.array(points, dtype=np.int32)], color)
    cv2.addWeighted(overlay, alpha, frame, 1 - alpha, 0, frame)


def text_with_background(frame, text: str, org, scale: float, text_color, bg_color, thickness: int = 2,
                         padding: int = 4, center: bool = False) -> None:
    """Tulis teks dengan kotak latar supaya terbaca di atas video."""
    (tw, th), base = cv2.getTextSize(text, FONT, scale, thickness)
    x, y = int(org[0]), int(org[1])
    if center:
        x -= tw // 2
    cv2.rectangle(frame, (x - padding, y - th - base - padding), (x + tw + padding, y + base + padding), bg_color, -1)
    cv2.putText(frame, text, (x, y), FONT, scale, text_color, thickness, cv2.LINE_AA)


def draw_count_zone(frame, points: Sequence) -> None:
    if len(points) < 3:
        return
    fill_polygon(frame, points, COUNT_ZONE_COLOR, alpha=0.08)
    cv2.polylines(frame, [np.array(points, dtype=np.int32)], True, COUNT_ZONE_COLOR, 1)


def draw_lane(frame, lane: Lane, color) -> None:
    """Zona lajur + panah ARAH SEHARUSNYA + nama lajur."""
    poly = np.array(lane.polygon, dtype=np.int32)
    fill_polygon(frame, poly, color, alpha=0.08)
    cv2.polylines(frame, [poly], True, color, 2)
    cx, cy = lane.centroid()
    dx, dy = lane.direction
    tail = (int(cx - dx * 40), int(cy - dy * 40))
    head = (int(cx + dx * 40), int(cy + dy * 40))
    cv2.arrowedLine(frame, tail, head, color, 3, tipLength=0.35)
    name = lane.label or lane.name
    bottom = int(max(p[1] for p in lane.polygon)) + 18
    (tw, _), _ = cv2.getTextSize(name, FONT, 0.5, 2)
    cv2.putText(frame, name, (int(cx) - tw // 2, bottom), FONT, 0.5, color, 2, cv2.LINE_AA)


def draw_vehicle(frame, vehicle: Vehicle, wrong_way: bool = False) -> None:
    """Kotak kendaraan (hijau, merah jika melawan arah) + label + titik bawah-tengah."""
    color = RED if wrong_way else GREEN
    x1, y1, x2, y2 = vehicle.box
    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 1)
    label = f"{vehicle.label} {vehicle.confidence:.2f}"
    (_, th), base = cv2.getTextSize(label, FONT, 0.6, 2)
    y = y1 - 6 if y1 - 6 - th - base >= 0 else y1 + th + base + 6   # di atas kotak, atau di dalam jika mepet atas
    text_with_background(frame, label, (x1, y), 0.6, WHITE, color, padding=0)
    cv2.circle(frame, vehicle.bottom_center, 3, RED, -1)


def draw_totals(frame, counted: int, wrong_way: int) -> None:
    """Angka total di pojok kiri atas."""
    text_with_background(frame, f"COUNT: {counted}", (30, 120), 1.0, WHITE, RED, padding=8)
    text_with_background(frame, f"CONTRA: {wrong_way}", (30, 170), 1.0, WHITE, RED, padding=8)


def evidence_photo(clean_frame, box, quality: int = 85):
    """Foto bukti pelanggaran: frame TANPA anotasi + kotak merah tebal di kendaraan → bytes .jpg (None jika gagal)."""
    photo = clean_frame.copy()
    x1, y1, x2, y2 = box
    cv2.rectangle(photo, (x1, y1), (x2, y2), RED, 3)
    ok, buffer = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buffer.tobytes() if ok else None
