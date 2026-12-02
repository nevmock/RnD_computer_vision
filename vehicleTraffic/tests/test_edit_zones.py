"""Tes editor zona & file kamera (tanpa jendela / video). Jalankan dari folder vehicleTraffic:

    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import edit_zones as ez  # noqa: E402
import import_zones  # noqa: E402
from suramove.camera_config import CameraConfig, list_cameras, to_json_text  # noqa: E402
from suramove.rules.contraflow import build_lanes  # noqa: E402

SQ = [[0, 0], [100, 0], [100, 100], [0, 100]]


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()
SQ2 = [[200, 0], [300, 0], [300, 100], [200, 100]]


def make_camera(folder, ai_config=None, **extra):
    data = {"code": "DEV-1", "name": "Kamera uji", "streamUrl": "", "liveViewPort": None,
            "aiConfig": ai_config if ai_config is not None else {"frameSize": [1280, 720]}}
    data.update(extra)
    path = os.path.join(folder, "uji.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(to_json_text(data))
    return CameraConfig.load(path)


class TestCameraFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_repo_cameras_are_valid(self):
        names = list_cameras()
        self.assertIn("bandung-pahlawan", names)
        for name in names:
            cam = CameraConfig.load(name)
            self.assertTrue(cam.code)
            self.assertEqual(cam.frame_size, (1280, 720))
            build_lanes(cam.ai_config)                      # tidak boleh error

    def test_missing_file_lists_choices(self):
        with self.assertRaises(FileNotFoundError) as ctx:
            CameraConfig.load("tidak-ada")
        self.assertIn("bandung-pahlawan", str(ctx.exception))

    def test_code_required(self):
        with self.assertRaises(ValueError):
            CameraConfig.from_dict({"name": "tanpa code"})

    def test_legacy_top_is_count_zone(self):
        cam = make_camera(self.tmp.name, {"top": SQ})
        self.assertEqual(cam.count_zone, [tuple(p) for p in SQ])

    def test_save_keeps_unknown_keys_and_compact_points(self):
        cam = make_camera(self.tmp.name, {"countZone": SQ}, catatan="jangan hilang")
        cam.save()
        text = read_text(cam.path)
        self.assertIn("[100, 0]", text)                     # satu titik satu baris
        self.assertEqual(json.loads(text)["catatan"], "jangan hilang")


class TestZonesData(unittest.TestCase):
    def test_legacy_left_right_become_lanes(self):
        count_zone, lanes, extra = ez.parse_zones({"top": SQ, "left": SQ, "right": SQ2,
                                                   "left_direction": [[50, 90], [50, 10]],
                                                   "contraflow": {"min_frames": 3}})
        self.assertEqual([l["name"] for l in lanes], ["kiri", "kanan"])
        self.assertEqual(lanes[0]["direction"], [(50, 90), (50, 10)])
        self.assertEqual(lanes[1]["direction"], [(250, 0), (250, 100)])     # bawaan turun, dari titik tengah
        self.assertEqual(extra, {"contraflow": {"min_frames": 3}})
        self.assertEqual(len(count_zone), 4)

    def test_lanes_format_and_direction_variants(self):
        _, lanes, _ = ez.parse_zones({"lanes": [
            {"name": "a", "zone": SQ, "direction": [[10, 90], [10, 10]]},
            {"name": "b", "zone": SQ2, "direction": "down"},
            {"name": "c", "zone": SQ2, "direction": "serong"},
        ]})
        self.assertEqual(lanes[0]["direction"], [(10, 90), (10, 10)])
        self.assertEqual(lanes[1]["direction"], [(250, 0), (250, 100)])
        self.assertIsNone(lanes[2]["direction"])

    def test_lanes_key_wins_over_legacy(self):
        _, lanes, extra = ez.parse_zones({"left": SQ, "lanes": [], "frameSize": [1280, 720]})
        self.assertEqual(lanes, [])
        self.assertEqual(extra, {"frameSize": [1280, 720]})   # key lama dibuang, key lain tetap

    def test_validate(self):
        lane = lambda n, pts, d=((0, 0), (0, 50)): {"name": n, "points": pts, "direction": d}
        self.assertEqual(ez.validate([], []), [])
        self.assertTrue(ez.validate([(0, 0), (1, 1)], []))                         # zona hitung 2 titik
        self.assertTrue(ez.validate([], [lane("a", [(0, 0), (1, 1)])]))            # lajur 2 titik
        self.assertTrue(ez.validate([], [lane("a", SQ, None)]))                    # tanpa panah
        self.assertTrue(ez.validate([], [lane("a", SQ), lane("a", SQ2)]))          # nama dobel
        self.assertEqual(ez.validate([], [lane("a", []), lane("a", SQ)]), [])      # lajur kosong diabaikan

    def test_build_ai_config_roundtrip_with_detector(self):
        lanes = [{"name": "atas-keluar", "points": [tuple(p) for p in SQ], "direction": [(50, 90), (80, 10)]},
                 {"name": "kosong", "points": [], "direction": None},
                 {"name": "atas-masuk", "points": [tuple(p) for p in SQ2], "direction": [(250, 10), (240, 90)]}]
        ai_config = ez.build_ai_config([tuple(p) for p in SQ], lanes, {"contraflow": {"min_distance_px": 60}})
        self.assertEqual([l["name"] for l in ai_config["lanes"]], ["atas-keluar", "atas-masuk"])
        self.assertEqual(ai_config["countZone"], SQ)
        self.assertEqual(ai_config["contraflow"], {"min_distance_px": 60})
        parsed = build_lanes(ai_config)
        self.assertLess(parsed[0].direction[1], 0)       # naik
        self.assertGreater(parsed[1].direction[1], 0)    # turun
        # buka lagi di editor → hasil sama
        self.assertEqual(ez.build_ai_config(*ez.parse_zones(ai_config)), ai_config)


class TestEditorFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.camera = make_camera(self.tmp.name, {"frameSize": [1280, 720], "contraflow": {"min_frames": 4}})
        self.ed = ez.Editor(self.camera)
        self.ed.load()

    def tearDown(self):
        self.tmp.cleanup()

    def keys(self, text):
        for ch in text:
            self.assertTrue(self.ed.on_key(ord(ch)))

    def click(self, *pts, right=False):
        ev = cv2.EVENT_RBUTTONDOWN if right else cv2.EVENT_LBUTTONDOWN
        for x, y in pts:
            self.ed.on_mouse(ev, x, y, 0, None)

    def saved(self):
        return json.loads(read_text(self.camera.path))

    def test_count_zone_then_lane_with_arrow_saved_to_camera_file(self):
        self.click((0, 0), (500, 0), (500, 500))           # zona hitung (aktif saat mulai)
        self.keys("n")
        self.keys("atas keluar")
        self.ed.on_key(13)
        self.click((0, 0), (100, 0), (100, 100), (0, 100), (5, 5))
        self.click((0, 0), right=True)                     # hapus titik ke-5
        self.keys("d")
        self.click((50, 90), (60, 10))
        self.ed.render(np.zeros((720, 1280, 3), np.uint8))  # tidak boleh error
        self.keys("s")
        ai = self.saved()["aiConfig"]
        self.assertEqual(ai["countZone"], [[0, 0], [500, 0], [500, 500]])
        self.assertEqual(ai["lanes"][0]["name"], "atas-keluar")
        self.assertEqual(len(ai["lanes"][0]["zone"]), 4)
        self.assertEqual(ai["lanes"][0]["direction"], [[50, 90], [60, 10]])
        self.assertEqual(ai["contraflow"], {"min_frames": 4})    # key lain tidak hilang
        self.assertEqual(self.saved()["code"], "DEV-1")

    def test_save_refused_without_arrow(self):
        before = read_text(self.camera.path)
        self.keys("n")
        self.ed.on_key(13)
        self.click((0, 0), (100, 0), (100, 100))
        self.keys("s")
        self.assertEqual(read_text(self.camera.path), before)
        self.assertIn("panah", self.ed.flash)

    def test_delete_lane_needs_confirmation(self):
        self.keys("n")
        self.ed.on_key(13)
        self.keys("h")
        self.keys("r")                                     # bukan H → batal
        self.assertEqual(len(self.ed.lanes), 1)
        self.keys("hh")
        self.assertEqual(self.ed.lanes, [])
        self.assertEqual(self.ed.active, 0)

    def test_select_and_escape(self):
        self.keys("nn")                                    # N kedua = huruf nama lajur-1
        self.ed.on_key(13)
        self.assertEqual(self.ed.lanes[0]["name"], "n")
        self.keys("1")
        self.assertEqual(self.ed.active, 0)
        self.keys("2")
        self.assertEqual(self.ed.active, 1)
        self.keys("3")                                     # lajur ke-2 belum ada
        self.assertEqual(self.ed.active, 1)
        self.keys("d")
        self.assertTrue(self.ed.on_key(27))                # ESC pertama: batal panah
        self.assertIsNone(self.ed.arrow_pts)
        self.assertFalse(self.ed.on_key(27))               # ESC kedua: keluar


class TestImportZones(unittest.TestCase):
    def test_import_old_zones_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            camera = make_camera(tmp, {"frameSize": [1280, 720], "countZone": SQ2})
            old = os.path.join(tmp, "zones.json")
            with open(old, "w") as f:
                json.dump({"top": SQ, "lanes": [{"name": "atas", "zone": SQ2, "direction": "up"}],
                           "contraflow": {"min_distance_px": 60}}, f)
            self.assertEqual(import_zones.main([old, camera.path]), 0)
            ai = CameraConfig.load(camera.path).ai_config
            self.assertEqual(ai["countZone"], SQ)
            self.assertEqual(ai["lanes"][0]["name"], "atas")
            self.assertEqual(ai["frameSize"], [1280, 720])
            self.assertEqual(ai["contraflow"], {"min_distance_px": 60})


if __name__ == "__main__":
    unittest.main()
