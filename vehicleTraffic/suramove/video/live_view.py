"""Tayangan langsung (live view) video beranotasi ke browser lewat WebSocket.

Cara kerja:
    frame (OpenCV) → ffmpeg (encode MPEG-1) → WebSocket ws://<host>:<port> → browser (pemutar JSMpeg)
Buka `tools/live_view.html?port=8007` di browser untuk menonton.

Catatan: ini untuk demo / R&D. Untuk produksi, video beranotasi akan dikirim ke MediaMTX
(keputusan 08 #18 di docs Project).
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
import time
from typing import Dict, Optional, Tuple


class LiveViewServer:
    def __init__(self, port: int, frame_size: Tuple[int, int] = (1280, 720), fps: int = 25,
                 host: str = "0.0.0.0", ffmpeg_path: Optional[str] = None, bitrate: str = "800k"):
        self.port = port
        self.host = host
        self.frame_size = tuple(frame_size)
        self.fps = fps
        self.bitrate = bitrate
        self.ffmpeg_path = ffmpeg_path or os.environ.get("FFMPEG_PATH") or shutil.which("ffmpeg")
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._clients: Dict[object, asyncio.Queue] = {}   # koneksi browser → antrean data (isi maks 1)
        self._ffmpeg: Optional[subprocess.Popen] = None
        self.running = False

    # ---------- mulai & berhenti ----------
    def start(self) -> bool:
        """Jalankan server. False jika ffmpeg / paket websockets tidak tersedia (live view dilewati)."""
        if not self.ffmpeg_path:
            print("[LIVE] ffmpeg tidak ditemukan → live view nonaktif (pasang ffmpeg atau isi FFMPEG_PATH)", flush=True)
            return False
        try:
            import websockets  # noqa: F401
        except ImportError:
            print("[LIVE] paket websockets belum terpasang → live view nonaktif", flush=True)
            return False

        width, height = self.frame_size
        self._ffmpeg = subprocess.Popen(
            [self.ffmpeg_path, "-loglevel", "error",
             "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", str(self.fps), "-i", "-",
             "-f", "mpegts", "-flush_packets", "1", "-codec:v", "mpeg1video", "-bf", "0", "-b:v", self.bitrate,
             "-r", str(self.fps), "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
        )
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._run_server, name="live-view-server", daemon=True).start()
        threading.Thread(target=self._read_ffmpeg, name="live-view-ffmpeg", daemon=True).start()
        self.running = True
        print(f"[LIVE] Live view di ws://localhost:{self.port} — buka tools/live_view.html?port={self.port}",
              flush=True)
        return True

    def stop(self) -> None:
        self.running = False
        ffmpeg, self._ffmpeg = self._ffmpeg, None
        if ffmpeg is not None:
            try:
                ffmpeg.stdin.close()          # input selesai → ffmpeg berhenti sendiri
                ffmpeg.wait(timeout=2)
            except Exception:
                ffmpeg.kill()
                ffmpeg.wait()
            ffmpeg.stdout.close()

    # ---------- dipanggil pipeline tiap frame ----------
    def send_frame(self, frame) -> None:
        """Kirim 1 frame. Dilewati jika belum ada browser yang menonton (hemat CPU)."""
        if not self.running or not self._clients or self._ffmpeg is None:
            return
        try:
            self._ffmpeg.stdin.write(frame.tobytes())
        except (BrokenPipeError, OSError):
            print("[LIVE] ffmpeg berhenti → live view nonaktif", flush=True)
            self.running = False

    @property
    def viewers(self) -> int:
        return len(self._clients)

    # ---------- bagian dalam ----------
    def _run_server(self) -> None:
        import websockets

        async def handle_client(websocket):
            queue: asyncio.Queue = asyncio.Queue(maxsize=1)   # hanya simpan data terbaru
            self._clients[websocket] = queue

            async def send_loop():
                while True:
                    await websocket.send(await queue.get())

            task = asyncio.create_task(send_loop())
            try:
                await websocket.wait_closed()
            finally:
                self._clients.pop(websocket, None)
                task.cancel()

        async def serve():
            async with websockets.serve(handle_client, self.host, self.port, ping_interval=20, ping_timeout=20,
                                        max_size=None):
                await asyncio.Future()   # jalan terus

        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(serve())
        except OSError as exc:
            print(f"[LIVE] Port {self.port} tidak bisa dipakai ({exc}) → live view nonaktif", flush=True)
            self.running = False

    def _read_ffmpeg(self) -> None:
        """Baca hasil encode ffmpeg lalu bagikan ke semua browser."""
        while self._ffmpeg is not None:
            try:
                data = self._ffmpeg.stdout.read(65536)   # menunggu sampai ada data
            except Exception:
                time.sleep(0.05)
                continue
            if not data:
                time.sleep(0.01)
                continue
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._share, data)

    def _share(self, data: bytes) -> None:
        for queue in list(self._clients.values()):
            if queue.full():
                queue.get_nowait()   # buang data lama, simpan yang terbaru
            queue.put_nowait(data)
