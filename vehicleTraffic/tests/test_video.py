"""Tes baca video & live view. Video uji dibuat sendiri oleh test (tidak butuh internet).

    python -m unittest discover -s tests -v
"""
import asyncio
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from suramove.video import LiveViewServer, StreamReader  # noqa: E402


def make_video(path, frames=10, size=(320, 240)):
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 10, size)
    for i in range(frames):
        frame = np.full((size[1], size[0], 3), i * 20, np.uint8)
        writer.write(frame)
    writer.release()


class TestStreamReader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "uji.mp4")
        make_video(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_file_frames_resized_then_end(self):
        reader = StreamReader(self.path, (1280, 720))
        frames = []
        while (frame := reader.read()) is not None:
            frames.append(frame)
        reader.release()
        self.assertEqual(len(frames), 10)
        self.assertEqual(frames[0].shape, (720, 1280, 3))

    def test_file_loop(self):
        reader = StreamReader(self.path, (64, 48), loop=True)
        frames = [reader.read() for _ in range(25)]
        reader.release()
        self.assertTrue(all(f is not None for f in frames))

    def test_missing_file(self):
        self.assertIsNone(StreamReader(os.path.join(self.tmp.name, "tidak-ada.mp4")).read())

    def test_dead_stream_retries_until_stopped(self):
        waits = []
        reader = StreamReader("http://127.0.0.1:9/mati.m3u8", sleep=lambda s: (waits.append(s), reader.stop()))
        self.assertIsNone(reader.read())
        self.assertEqual(waits, [2.0])                     # menunggu lalu mencoba lagi (dihentikan oleh test)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipIf(shutil.which("ffmpeg") is None, "ffmpeg belum terpasang")
class TestLiveView(unittest.TestCase):
    def test_browser_receives_video_bytes(self):
        import websockets

        port = free_port()
        server = LiveViewServer(port, (320, 240), host="127.0.0.1")
        self.assertTrue(server.start())
        try:
            async def watch():
                for _ in range(50):                        # tunggu server siap
                    try:
                        async with websockets.connect(f"ws://127.0.0.1:{port}", close_timeout=1) as ws:
                            frame = np.zeros((240, 320, 3), np.uint8)
                            for _ in range(40):            # kirim ±1,5 detik video
                                server.send_frame(frame)
                                await asyncio.sleep(0.04)
                            return await asyncio.wait_for(ws.recv(), timeout=10)
                    except OSError:
                        await asyncio.sleep(0.1)
                return b""

            data = asyncio.run(watch())
            self.assertGreater(len(data), 0)
            self.assertEqual(data[0], 0x47)                # paket MPEG-TS selalu diawali byte 0x47
        finally:
            server.stop()
            time.sleep(0.1)

    def test_no_ffmpeg_disables_live_view(self):
        server = LiveViewServer(free_port(), ffmpeg_path="")
        server.ffmpeg_path = None
        self.assertFalse(server.start())
        server.send_frame(np.zeros((720, 1280, 3), np.uint8))   # tidak error


if __name__ == "__main__":
    unittest.main()
