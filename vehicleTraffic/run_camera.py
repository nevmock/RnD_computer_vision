"""Jalankan AI untuk SATU kamera.

Contoh (dari folder vehicleTraffic, venv aktif):
    python run_camera.py bandung-pahlawan                      # pakai streamUrl di file kamera
    python run_camera.py bandung-pahlawan --show               # + tampilkan jendela video
    python run_camera.py bandung-pahlawan --source video.mp4   # pakai file video lokal
    python run_camera.py --list                                # daftar file kamera

Berhenti: Ctrl+C di terminal, atau tombol Q / ESC di jendela video (--show).
Panduan lengkap: README.md.
"""
from __future__ import annotations

import argparse
import os
import sys

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="SURAMOVE AI worker — 1 kamera")
    parser.add_argument("camera", nargs="?", help="nama file kamera di folder cameras/ (tanpa .json)")
    parser.add_argument("--list", action="store_true", help="tampilkan daftar file kamera lalu keluar")
    parser.add_argument("--source", help="ganti sumber video: URL stream atau path file .mp4")
    parser.add_argument("--loop", action="store_true", help="putar ulang file video dari awal saat selesai")
    parser.add_argument("--show", action="store_true", help="tampilkan jendela video (butuh layar)")
    parser.add_argument("--no-live-view", action="store_true", help="matikan live view WebSocket")
    parser.add_argument("--model", default=os.path.join(PROJECT_DIR, "models", "yolo11n.pt"),
                        help="file bobot YOLO (bawaan: models/yolo11n.pt)")
    parser.add_argument("--every", type=int, default=1,
                        help="olah 1 dari N frame (mis. 3 = hemat CPU/GPU 3x). Bawaan 1 = semua frame")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    # 1. Muat .env (SURAMOVE_API_URL, SURAMOVE_API_KEY, ...) jika ada
    from dotenv import load_dotenv
    load_dotenv(os.path.join(PROJECT_DIR, ".env"))

    from suramove.camera_config import CameraConfig, list_cameras

    if args.list or not args.camera:
        print("File kamera di folder cameras/:")
        for name in list_cameras():
            print("  -", name)
        if not args.camera:
            print("\nContoh: python run_camera.py bandung-pahlawan --show")
        return 0

    # 2. Baca file kamera
    try:
        camera = CameraConfig.load(args.camera)
    except (FileNotFoundError, ValueError) as exc:
        print(f"[GAGAL] {exc}")
        return 1
    source = args.source or camera.stream_url
    if not source:
        print("[GAGAL] streamUrl di file kamera kosong. Isi streamUrl atau pakai --source <url/file>")
        return 1

    # 3. Siapkan komponen
    from suramove.pipeline import CameraPipeline
    from suramove.reporting import create_reporter
    from suramove.video import LiveViewServer, StreamReader

    reporter = create_reporter(camera.code).start()
    print(f"[MODEL] Memuat {args.model} ...", flush=True)
    from suramove.detection.vehicle_detector import VehicleDetector
    detector = VehicleDetector(args.model)
    pipeline = CameraPipeline(camera, detector, reporter)
    for line in pipeline.describe():
        print(line)

    live_view = None
    if camera.live_view_port and not args.no_live_view:
        live_view = LiveViewServer(int(camera.live_view_port), camera.frame_size)
        if not live_view.start():
            live_view = None

    reader = StreamReader(source, camera.frame_size, loop=args.loop)
    window = f"SURAMOVE - {camera.code}" if args.show else None
    if window:
        import cv2

    # 4. Loop utama: baca frame → olah → tampilkan
    frame_index = 0
    try:
        while True:
            frame = reader.read()
            if frame is None:
                break
            frame_index += 1
            if args.every > 1 and frame_index % args.every:
                continue
            result = pipeline.process(frame, frame_index)
            if live_view:
                live_view.send_frame(result.frame)
            if window:
                cv2.imshow(window, result.frame)
                if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                    break
    except KeyboardInterrupt:
        print("\n[STOP] Dihentikan (Ctrl+C)")
    finally:
        reader.stop()
        reader.release()
        if live_view:
            live_view.stop()
        if window:
            cv2.destroyAllWindows()
        print("[STOP] Mengirim sisa data ke backend...", flush=True)
        reporter.stop()   # kirim sisa data sebelum keluar
        print(f"[STOP] Selesai. Total dihitung: {pipeline.counter.total}, lawan arah: {pipeline.contraflow.total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
