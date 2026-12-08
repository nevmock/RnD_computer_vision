"""Tes pipeline 1 kamera tanpa YOLO: detector TIRUAN yang "melihat" kendaraan sesuai skenario.

    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import numpy as np  # noqa: E402

import mock_backend  # noqa: E402
from suramove.camera_config import CameraConfig  # noqa: E402
from suramove.detection.vehicle import Vehicle  # noqa: E402
from suramove.detection.vehicle_detector import vehicles_from_result  # noqa: E402
from suramove.pipeline import CameraPipeline  # noqa: E402
from suramove.reporting import DisabledReporter, Reporter  # noqa: E402
from suramove.rules.zone_counter import ZoneCounter  # noqa: E402
from suramove.settings import Settings  # noqa: E402

# Zona hitung = setengah bawah layar. Lajur kiri harus NAIK (y mengecil).
CAMERA = CameraConfig.from_dict({
    "code": "DEV-1",
    "name": "Kamera uji",
    "aiConfig": {
        "frameSize": [1280, 720],
        "countZone": [[0, 360], [1280, 360], [1280, 720], [0, 720]],
        "lanes": [{"name": "kiri", "zone": [[0, 0], [400, 0], [400, 720], [0, 720]], "direction": "up"}],
    },
})


def car(track_id, x, y, vehicle_type="RODA_EMPAT"):
    """Kendaraan palsu dengan titik bawah-tengah di (x, y)."""
    return Vehicle(track_id=track_id, class_id=2, label="car", vehicle_type=vehicle_type, confidence=0.9,
                   box=(x - 20, y - 40, x + 20, y))


class ScriptedDetector:
    """Detector tiruan: frame ke-i mengembalikan daftar kendaraan ke-i dari skenario."""

    def __init__(self, frames):
        self.frames = frames
        self.calls = 0

    def detect(self, frame):
        vehicles = self.frames[self.calls] if self.calls < len(self.frames) else []
        self.calls += 1
        return vehicles


class RecordingReporter(DisabledReporter):
    """Reporter tiruan yang mencatat apa saja yang dilaporkan."""

    def __init__(self):
        self.vehicles, self.violations = [], []

    def record_vehicle(self, vehicle_type, **kwargs):
        self.vehicles.append(vehicle_type)

    def report_violation(self, vehicle_type, image_jpeg, **kwargs):
        self.violations.append((vehicle_type, image_jpeg, kwargs))
        return "ext-1"


def blank():
    return np.zeros((720, 1280, 3), np.uint8)


def run(pipeline, n):
    return [pipeline.process(blank(), i + 1) for i in range(n)]


class TestZoneCounter(unittest.TestCase):
    ZONE = [(0, 0), (100, 0), (100, 100), (0, 100)]

    def test_counted_once_when_entering(self):
        counter = ZoneCounter(self.ZONE)
        self.assertFalse(counter.update(1, (50, 150), 1))     # di luar
        self.assertTrue(counter.update(1, (50, 50), 2))       # masuk → dihitung
        self.assertFalse(counter.update(1, (50, 60), 3))      # masih di dalam
        self.assertFalse(counter.update(1, (50, 150), 4))     # keluar
        self.assertFalse(counter.update(1, (50, 50), 5))      # masuk lagi → tidak dihitung ulang
        self.assertEqual(counter.total, 1)

    def test_first_seen_inside_counts(self):
        counter = ZoneCounter(self.ZONE)
        self.assertTrue(counter.update(7, (10, 10), 1))

    def test_disabled_without_zone(self):
        counter = ZoneCounter([])
        self.assertFalse(counter.enabled)
        self.assertFalse(counter.update(1, (10, 10), 1))

    def test_forget_old_tracks_keeps_memory_small(self):
        counter = ZoneCounter(self.ZONE, forget_after_frames=10)
        for tid in range(100):
            counter.update(tid, (500, 500), 1)                # 100 kendaraan di luar zona
        counter.update(999, (10, 10), 1)                      # 1 kendaraan dihitung
        self.assertEqual(counter.tracked(), 101)
        self.assertEqual(counter.forget_old_tracks(20), 101)
        self.assertEqual(counter.tracked(), 0)
        self.assertEqual(counter.total, 1)


class TestPipeline(unittest.TestCase):
    def test_vehicle_entering_count_zone_is_reported_once(self):
        frames = [[car(1, 600, 200)], [car(1, 600, 300)], [car(1, 600, 400)], [car(1, 600, 500)]]
        reporter = RecordingReporter()
        pipeline = CameraPipeline(CAMERA, ScriptedDetector(frames), reporter)
        results = run(pipeline, 4)
        self.assertEqual(reporter.vehicles, ["RODA_EMPAT"])
        self.assertEqual([r.newly_counted for r in results], [[], [], ["RODA_EMPAT"], []])
        self.assertEqual(pipeline.counter.total, 1)

    def test_wrong_way_in_lane_sends_photo(self):
        # lajur kiri harus naik; kendaraan 5 turun 10 px per frame → lawan arah
        frames = [[car(5, 200, 100 + 10 * i, "RODA_DUA")] for i in range(12)]
        reporter = RecordingReporter()
        pipeline = CameraPipeline(CAMERA, ScriptedDetector(frames), reporter)
        results = run(pipeline, 12)
        self.assertEqual(len(reporter.violations), 1)
        vehicle_type, jpeg, kwargs = reporter.violations[0]
        self.assertEqual(vehicle_type, "RODA_DUA")
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))           # foto .jpg asli
        self.assertEqual(kwargs["description"], "Melaju berlawanan arah di jalur kiri")
        self.assertEqual(sum(len(r.violations) for r in results), 1)

    def test_correct_direction_no_violation(self):
        frames = [[car(5, 200, 600 - 10 * i)] for i in range(12)]   # naik = benar
        reporter = RecordingReporter()
        run(CameraPipeline(CAMERA, ScriptedDetector(frames), reporter), 12)
        self.assertEqual(reporter.violations, [])

    def test_annotation_draws_on_frame(self):
        pipeline = CameraPipeline(CAMERA, ScriptedDetector([[car(1, 600, 200)]]), RecordingReporter())
        result = pipeline.process(blank(), 1)
        self.assertGreater(int(result.frame.sum()), 0)            # ada gambar zona/kotak/angka

    def test_describe(self):
        lines = CameraPipeline(CAMERA, ScriptedDetector([]), RecordingReporter()).describe()
        self.assertIn("DEV-1", lines[0])
        self.assertTrue(any("Lajur kiri" in line for line in lines))


class TestPipelineToBackend(unittest.TestCase):
    """Pipeline + Reporter asli + backend tiruan: data benar-benar terkirim lewat HTTP."""

    def test_end_to_end(self):
        server, state = mock_backend.serve(0, "k", ["DEV-1"])
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        try:
            settings = Settings(api_url=f"http://127.0.0.1:{server.server_address[1]}", api_key="k",
                                send_queue_path=os.path.join(tmp.name, "q.sqlite3"))
            reporter = Reporter("DEV-1", settings)
            frames = [[car(1, 600, 300 + 20 * i), car(2, 200, 100 + 10 * i, "RODA_DUA")] for i in range(12)]
            run(CameraPipeline(CAMERA, ScriptedDetector(frames), reporter), 12)
            reporter.stop()                                    # kirim semua sisa data
            summary = state.summary()
            counts = {t["vehicleType"]: t["count"] for t in summary["traffic"]}
            self.assertEqual(counts, {"RODA_EMPAT": 1})               # motor 2 tidak sampai zona hitung
            self.assertEqual(len(summary["violations"]), 1)
            self.assertEqual(summary["violations"][0]["cctvCode"], "DEV-1")
        finally:
            server.shutdown()
            server.server_close()
            tmp.cleanup()


class FakeTensor:
    def __init__(self, values):
        self.values = np.array(values)

    def cpu(self):
        return self

    def numpy(self):
        return self.values


class FakeBoxes:
    def __init__(self, xyxy, cls, conf, ids):
        self.xyxy, self.cls, self.conf = FakeTensor(xyxy), FakeTensor(cls), FakeTensor(conf)
        self.id = None if ids is None else FakeTensor(ids)


class FakeResult:
    def __init__(self, boxes):
        self.boxes = boxes


class TestYoloResultParsing(unittest.TestCase):
    def test_vehicles_from_result(self):
        result = FakeResult(FakeBoxes([[10, 20, 50, 80], [0, 0, 5, 5], [100, 100, 140, 180]],
                                      [3, 0, 7], [0.81, 0.5, 0.66], [11, 12, 13]))
        vehicles = vehicles_from_result(result)
        self.assertEqual([(v.track_id, v.label, v.vehicle_type) for v in vehicles],
                         [(11, "motorcycle", "RODA_DUA"), (13, "truck", "TRUK_BUS")])   # kelas 0 (orang) dibuang
        self.assertEqual(vehicles[0].bottom_center, (30, 80))

    def test_no_tracks_yet(self):
        self.assertEqual(vehicles_from_result(FakeResult(FakeBoxes([], [], [], None))), [])
        self.assertEqual(vehicles_from_result(FakeResult(None)), [])


if __name__ == "__main__":
    unittest.main()
