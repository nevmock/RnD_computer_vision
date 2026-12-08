"""Deteksi + tracking kendaraan dengan YOLO (Ultralytics) dan ByteTrack.

- Deteksi : menemukan kotak kendaraan di satu frame.
- Tracking: memberi nomor (track ID) yang sama untuk kendaraan yang sama dari frame ke frame,
            sehingga kita tahu "kendaraan ini" sudah dihitung atau belum.
"""
from __future__ import annotations

from typing import List

from .vehicle import COCO_CLASSES_TO_DETECT, COCO_LABELS, Vehicle, vehicle_type_from_coco


class VehicleDetector:
    def __init__(self, model_path: str = "models/yolo11n.pt", confidence: float = 0.3, iou: float = 0.6):
        """
        model_path : file bobot YOLO (.pt). Bawaan: models/yolo11n.pt (kecil & cepat).
        confidence : kotak dengan keyakinan di bawah ini dibuang.
        iou        : batas tumpang tindih untuk membuang kotak ganda.
        """
        from ultralytics import YOLO   # di-import di sini supaya test lain tidak butuh ultralytics/torch

        self.model = YOLO(model_path)
        self.confidence = confidence
        self.iou = iou

    def detect(self, frame) -> List[Vehicle]:
        """Kembalikan daftar kendaraan yang terlihat di frame ini (hanya yang sudah punya track ID)."""
        result = self.model.track(
            frame,
            persist=True,                  # ingat track ID antar frame
            tracker="bytetrack.yaml",
            conf=self.confidence,
            iou=self.iou,
            classes=COCO_CLASSES_TO_DETECT,
            verbose=False,
        )[0]
        return vehicles_from_result(result)


def vehicles_from_result(result) -> List[Vehicle]:
    """Ubah hasil Ultralytics menjadi daftar `Vehicle`. Dipisah supaya bisa dites tanpa model."""
    boxes = result.boxes
    if boxes is None or boxes.id is None:   # belum ada kendaraan yang ter-track
        return []
    xyxy = boxes.xyxy.cpu().numpy()
    classes = boxes.cls.cpu().numpy().astype(int)
    confidences = boxes.conf.cpu().numpy()
    track_ids = boxes.id.cpu().numpy().astype(int)

    vehicles = []
    for (x1, y1, x2, y2), class_id, conf, track_id in zip(xyxy, classes, confidences, track_ids):
        vehicle_type = vehicle_type_from_coco(class_id)
        if vehicle_type is None:
            continue
        vehicles.append(Vehicle(
            track_id=int(track_id),
            class_id=int(class_id),
            label=COCO_LABELS.get(int(class_id), str(class_id)),
            vehicle_type=vehicle_type,
            confidence=float(conf),
            box=(int(x1), int(y1), int(x2), int(y2)),
        ))
    return vehicles
