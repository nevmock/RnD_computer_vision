"""Pipeline satu kamera: apa yang terjadi pada SETIAP frame.

    frame ──► 1. deteksi kendaraan (YOLO + ByteTrack)
          ──► 2. untuk tiap kendaraan:
                   a. aturan lawan arah  → jika melanggar: foto bukti → reporter.report_violation()
                   b. aturan zona hitung → jika baru masuk zona: reporter.record_vehicle()
          ──► 3. gambar anotasi (zona, lajur, kotak, angka) → frame hasil

Pipeline tidak tahu dari mana frame datang (stream/file) dan ke mana hasilnya dikirim
(jendela/live view); itu urusan `run_camera.py`. Detector dan reporter bisa diganti tiruan
(fake) saat test, jadi pipeline bisa dites tanpa GPU dan tanpa backend.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from . import drawing
from .camera_config import CameraConfig
from .rules.contraflow import ContraflowDetector, ContraflowEvent
from .rules.zone_counter import ZoneCounter

CLEANUP_EVERY_FRAMES = 30   # seberapa sering data kendaraan lama dibuang


@dataclass
class FrameResult:
    frame: object                                    # frame yang sudah dianotasi
    vehicles: int = 0                                # jumlah kendaraan terlihat di frame ini
    newly_counted: List[str] = field(default_factory=list)          # jenis kendaraan yang baru dihitung
    violations: List[ContraflowEvent] = field(default_factory=list)  # pelanggaran baru


class CameraPipeline:
    def __init__(self, camera: CameraConfig, detector, reporter, draw: bool = True, evidence_quality: int = 85):
        """
        camera   : isi file kamera (zona hitung, lajur)
        detector : objek dengan method detect(frame) → list[Vehicle] (VehicleDetector atau tiruan)
        reporter : Reporter / DisabledReporter
        draw     : False = lewati anotasi (lebih hemat CPU jika video tidak ditonton)
        """
        self.camera = camera
        self.detector = detector
        self.reporter = reporter
        self.draw = draw
        self.evidence_quality = evidence_quality
        self.counter = ZoneCounter(camera.count_zone)
        self.contraflow = ContraflowDetector.from_config(camera.ai_config)

    def describe(self) -> List[str]:
        """Ringkasan konfigurasi untuk dicetak saat mulai."""
        lines = [f"Kamera {self.camera.code} ({self.camera.name})"]
        lines.append(f"  Zona hitung : {len(self.counter.zone)} titik" if self.counter.enabled
                     else "  Zona hitung : BELUM ADA (gambar dengan edit_zones.py, tombol 1)")
        if not self.contraflow.lanes:
            lines.append("  Lawan arah  : nonaktif (belum ada lajur)")
        for lane in self.contraflow.lanes:
            dx, dy = lane.direction
            lines.append(f"  Lajur {lane.name}: arah seharusnya ({dx:+.2f}, {dy:+.2f})")
        return lines

    def process(self, frame, frame_index: int) -> FrameResult:
        """Olah 1 frame. `frame_index` = nomor urut frame (naik terus)."""
        if frame_index % CLEANUP_EVERY_FRAMES == 0:
            self.counter.forget_old_tracks(frame_index)
            self.contraflow.forget_old_tracks(frame_index)

        clean_frame = frame.copy()   # tanpa anotasi, untuk foto bukti
        vehicles = self.detector.detect(frame)
        result = FrameResult(frame=frame, vehicles=len(vehicles))

        for vehicle in vehicles:
            point = vehicle.bottom_center

            # a. lawan arah
            event = self.contraflow.update(vehicle.track_id, point, frame_index)
            if event:
                print(f"[CONTRA] id={vehicle.track_id} lajur={event.lane.name} "
                      f"jarak={event.distance_px}px sudut={event.angle_deg}°", flush=True)
                self._report_violation(clean_frame, vehicle, event)
                result.violations.append(event)

            # b. zona hitung
            if self.counter.update(vehicle.track_id, point, frame_index):
                self.reporter.record_vehicle(vehicle.vehicle_type)
                result.newly_counted.append(vehicle.vehicle_type)

        if self.draw:
            self._annotate(frame, vehicles)
        return result

    def _report_violation(self, clean_frame, vehicle, event: ContraflowEvent) -> None:
        jpeg = drawing.evidence_photo(clean_frame, vehicle.box, self.evidence_quality)
        if jpeg:
            self.reporter.report_violation(vehicle.vehicle_type, jpeg, description=event.description,
                                           confidence=vehicle.confidence)

    def _annotate(self, frame, vehicles) -> None:
        drawing.draw_count_zone(frame, self.counter.zone)
        for i, lane in enumerate(self.contraflow.lanes):
            drawing.draw_lane(frame, lane, drawing.lane_color(i))
        for vehicle in vehicles:
            drawing.draw_vehicle(frame, vehicle, wrong_way=self.contraflow.is_flagged(vehicle.track_id))
        drawing.draw_totals(frame, self.counter.total, self.contraflow.total)
