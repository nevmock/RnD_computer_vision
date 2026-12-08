"""Tes `run_camera.py` dari awal sampai akhir: video file → pipeline → backend tiruan.

YOLO diganti modul `ultralytics` palsu, jadi test ini tidak butuh GPU / torch / internet.

    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import mock_backend  # noqa: E402
import run_camera  # noqa: E402
from test_pipeline import FakeBoxes, FakeResult  # noqa: E402


class FakeYOLO:
    """Pengganti ultralytics.YOLO: 1 mobil (track 1) bergerak turun dari y=150 ke y=650."""

    def __init__(self, model_path):
        self.model_path = model_path
        self.frame = 0

    def track(self, frame, **kwargs):
        y = 150 + self.frame * 50
        self.frame += 1
        return [FakeResult(FakeBoxes([[880, y - 60, 960, y]], [2], [0.9], [1]))]


def make_video(path, frames=12):
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
    for _ in range(frames):
        writer.write(np.zeros((360, 640, 3), np.uint8))
    writer.release()


class TestRunCamera(unittest.TestCase):
    def test_list_cameras(self):
        self.assertEqual(run_camera.main(["--list"]), 0)

    def test_unknown_camera(self):
        self.assertEqual(run_camera.main(["tidak-ada"]), 1)

    def test_video_file_to_backend(self):
        server, state = mock_backend.serve(0, "k", ["DEV-PAHLAWAN"])
        threading.Thread(target=server.serve_forever, daemon=True).start()
        tmp = tempfile.TemporaryDirectory()
        video = os.path.join(tmp.name, "uji.mp4")
        make_video(video)
        env = {"SURAMOVE_API_URL": f"http://127.0.0.1:{server.server_address[1]}", "SURAMOVE_API_KEY": "k",
               "SURAMOVE_SEND_QUEUE_PATH": os.path.join(tmp.name, "q.sqlite3")}
        fake_ultralytics = types.ModuleType("ultralytics")
        fake_ultralytics.YOLO = FakeYOLO
        try:
            with mock.patch.dict(os.environ, env), mock.patch.dict(sys.modules, {"ultralytics": fake_ultralytics}):
                code = run_camera.main(["bandung-pahlawan", "--source", video, "--no-live-view"])
            self.assertEqual(code, 0)
            summary = state.summary()
            self.assertEqual([(t["cctvCode"], t["vehicleType"], t["count"]) for t in summary["traffic"]],
                             [("DEV-PAHLAWAN", "RODA_EMPAT", 1)])
            self.assertIn("DEV-PAHLAWAN", summary["heartbeats"])
        finally:
            server.shutdown()
            server.server_close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
