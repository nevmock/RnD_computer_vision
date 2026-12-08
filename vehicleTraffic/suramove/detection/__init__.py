"""Deteksi kendaraan (YOLO + ByteTrack) dan pemetaan ke jenis kendaraan SURAMOVE."""
from .vehicle import (COCO_CLASSES_TO_DETECT, COCO_LABELS, COCO_TO_VEHICLE_TYPE, VEHICLE_TYPES, Vehicle,
                      vehicle_type_from_coco)

__all__ = [
    "COCO_CLASSES_TO_DETECT", "COCO_LABELS", "COCO_TO_VEHICLE_TYPE", "VEHICLE_TYPES", "Vehicle",
    "vehicle_type_from_coco",
]
# VehicleDetector sengaja tidak di-import di sini (butuh ultralytics/torch):
#     from suramove.detection.vehicle_detector import VehicleDetector
