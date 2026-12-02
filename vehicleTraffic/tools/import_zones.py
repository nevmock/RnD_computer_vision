"""Pindahkan isi `zones.json` versi lama (folder Bandung/ atau Bali/) ke file kamera baru.

Versi lama menyimpan zona di <Lokasi>/zones.json dengan key "top", "left"/"right" atau "lanes".
Versi baru menyimpannya di cameras/<nama>.json bagian "aiConfig" (countZone + lanes).

    python tools/import_zones.py ~/zones-lama.json bandung-pahlawan

Key lain di aiConfig (frameSize, contraflow) tetap dipertahankan.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from edit_zones import build_ai_config, parse_zones, validate  # noqa: E402
from suramove.camera_config import CameraConfig  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Impor zones.json lama ke file kamera")
    parser.add_argument("zones_file", help="path zones.json lama")
    parser.add_argument("camera", help="nama file kamera di folder cameras/ (tanpa .json)")
    args = parser.parse_args(argv)

    with open(args.zones_file, encoding="utf-8") as f:
        old = json.load(f)
    camera = CameraConfig.load(args.camera)

    count_zone, lanes, extra = parse_zones(old)
    errors = validate(count_zone, lanes)
    if errors:
        for e in errors:
            print("[GAGAL]", e)
        return 1

    keep = {k: v for k, v in camera.ai_config.items() if k not in ("countZone", "top", "lanes")}
    keep.update(extra)    # mis. "contraflow" dari file lama
    camera.ai_config = build_ai_config(count_zone, lanes, keep)
    camera.save()
    print(f"[OK] {args.zones_file} → {camera.path}: zona hitung {len(count_zone)} titik, "
          f"{len([l for l in lanes if l['points']])} lajur ({', '.join(l['name'] for l in lanes) or '-'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
