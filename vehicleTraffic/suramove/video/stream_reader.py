"""Membaca video dari stream CCTV (URL .m3u8 / rtsp) atau file (.mp4), frame demi frame.

- Semua frame diubah ukurannya ke `frame_size` (bawaan 1280×720), karena koordinat zona
  di file kamera digambar pada ukuran itu.
- Stream URL: jika putus, dibuka ulang otomatis dengan jeda 2, 4, 8, ... detik (maks 60 detik).
- File: berhenti di akhir file (atau diulang dari awal jika `loop=True`).
"""
from __future__ import annotations

import time
from typing import Callable, Optional, Tuple

import cv2


class StreamReader:
    def __init__(self, source: str, frame_size: Tuple[int, int] = (1280, 720), loop: bool = False,
                 max_wait_sec: float = 60.0, sleep: Callable[[float], None] = time.sleep):
        self.source = source
        self.frame_size = tuple(frame_size)
        # tanpa "://" (http://, https://, rtsp://) = file di komputer
        self.is_file = "://" not in source
        self.loop = loop
        self.max_wait_sec = max_wait_sec
        self._sleep = sleep
        self._capture: Optional[cv2.VideoCapture] = None
        self._stopped = False

    def open(self) -> bool:
        """Buka sumber video. True jika berhasil."""
        self.release()
        capture = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
        if not capture.isOpened():
            capture.release()
            return False
        self._capture = capture
        print(f"[VIDEO] Terhubung: {self.source}", flush=True)
        return True

    def read(self):
        """Ambil 1 frame (sudah di-resize). None = video selesai (file) atau `stop()` dipanggil."""
        wait = 2.0
        while not self._stopped:
            # 1. Belum terhubung → buka dulu
            if self._capture is None and not self.open():
                if self.is_file:
                    print(f"[VIDEO] Gagal membuka file: {self.source}", flush=True)
                    return None
                print(f"[VIDEO] Gagal membuka stream, coba lagi {wait:.0f} detik lagi", flush=True)
                self._sleep(wait)
                wait = min(wait * 2, self.max_wait_sec)
                continue

            # 2. Baca 1 frame
            ok, frame = self._capture.read()
            if ok and frame is not None:
                return cv2.resize(frame, self.frame_size, interpolation=cv2.INTER_AREA)

            # 3. Gagal baca
            if self.is_file:
                if self.loop:
                    self._capture.set(cv2.CAP_PROP_POS_FRAMES, 0)   # ulang dari awal
                    continue
                print("[VIDEO] File selesai diputar.", flush=True)
                return None
            print("[VIDEO] Stream putus, menyambung ulang...", flush=True)
            self.release()
        return None

    def stop(self) -> None:
        """Minta `read()` berhenti (mis. saat Ctrl+C)."""
        self._stopped = True

    def release(self) -> None:
        if self._capture is not None:
            self._capture.release()
            self._capture = None
