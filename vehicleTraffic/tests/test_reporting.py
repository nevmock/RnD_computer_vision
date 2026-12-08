"""Tes pengiriman data ke backend (tanpa GPU / video). Jalankan dari folder vehicleTraffic:

    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from suramove.detection import vehicle_type_from_coco  # noqa: E402
from suramove.reporting import (ApiClient, ApiError, BucketCounter, DisabledReporter, Reporter,  # noqa: E402
                                SendQueue, create_reporter)
from suramove.reporting.send_queue import KIND_TRAFFIC, KIND_VIOLATION  # noqa: E402
from suramove.settings import Settings  # noqa: E402
import mock_backend  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9"
T0 = datetime(2026, 11, 23, 5, 52, 31, tzinfo=timezone.utc)


class FakeClock:
    """Jam palsu supaya test bisa 'melompati waktu' tanpa menunggu."""

    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now


class MockBackendMixin:
    def start_backend(self, codes=("DEV-1",), api_key="k", port=0):
        self.server, self.state = mock_backend.serve(port, api_key, list(codes))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop_backend(self):
        self.server.shutdown()
        self.server.server_close()


class TestVehicleTypes(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(vehicle_type_from_coco(3), "RODA_DUA")
        self.assertEqual(vehicle_type_from_coco(2), "RODA_EMPAT")
        self.assertEqual(vehicle_type_from_coco(5), "TRUK_BUS")
        self.assertEqual(vehicle_type_from_coco(7), "TRUK_BUS")
        self.assertIsNone(vehicle_type_from_coco(0))      # person


class TestSettings(unittest.TestCase):
    def test_missing_env(self):
        with self.assertRaises(ValueError):
            Settings.from_env({})
        with self.assertRaises(ValueError):
            Settings.from_env({"SURAMOVE_API_URL": "http://x", "SURAMOVE_API_KEY": "  "})

    def test_values_and_defaults(self):
        s = Settings.from_env({"SURAMOVE_API_URL": "http://x/", "SURAMOVE_API_KEY": "k"})
        self.assertEqual((s.api_url, s.api_key, s.bucket_minutes, s.send_interval_sec), ("http://x", "k", 5, 30.0))
        self.assertTrue(os.path.isabs(s.send_queue_path))   # relatif → dihitung dari folder vehicleTraffic
        self.assertTrue(s.send_queue_path.endswith("suramove_send_queue.sqlite3"))

    def test_create_reporter_without_env_is_disabled(self):
        self.assertIsInstance(create_reporter("DEV-1", env={}), DisabledReporter)


class TestBucketCounter(unittest.TestCase):
    def test_bucket_floor_utc(self):
        counter = BucketCounter(5)
        wib = timezone(timedelta(hours=7))
        self.assertEqual(counter.bucket_start(datetime(2026, 11, 23, 12, 52, 31, tzinfo=wib)),
                         datetime(2026, 11, 23, 5, 50, tzinfo=timezone.utc))

    def test_naive_datetime_rejected(self):
        with self.assertRaises(ValueError):
            BucketCounter(5).add("DEV-1", "RODA_DUA", at=datetime(2026, 1, 1))

    def test_cumulative_and_changes(self):
        counter = BucketCounter(5)
        counter.add("DEV-1", "RODA_DUA", at=T0)
        counter.add("DEV-1", "RODA_DUA", at=T0, speed_kmh=20)
        counter.add("DEV-1", "RODA_DUA", at=T0, speed_kmh=30)
        counter.add("DEV-1", "TRUK_BUS", at=T0)
        items = counter.take_changes(now=T0)
        self.assertEqual(len(items), 2)
        roda2 = next(i for i in items if i["vehicleType"] == "RODA_DUA")
        self.assertEqual(roda2, {"cctvCode": "DEV-1", "bucketStart": "2026-11-23T05:50:00.000Z",
                                 "bucketMinutes": 5, "vehicleType": "RODA_DUA", "count": 3, "avgSpeedKmh": 25.0})
        self.assertNotIn("avgSpeedKmh", next(i for i in items if i["vehicleType"] == "TRUK_BUS"))
        self.assertEqual(counter.take_changes(now=T0), [])           # tidak ada perubahan
        counter.add("DEV-1", "RODA_DUA", at=T0)
        self.assertEqual(counter.take_changes(now=T0)[0]["count"], 4)  # nilai kumulatif, bukan selisih

    def test_closed_bucket_removed(self):
        counter = BucketCounter(5)
        counter.add("DEV-1", "RODA_DUA", at=T0)
        counter.take_changes(now=T0)
        self.assertEqual(counter.open_buckets(), 1)
        counter.take_changes(now=T0 + timedelta(minutes=5))
        self.assertEqual(counter.open_buckets(), 0)

    def test_invalid_type(self):
        with self.assertRaises(ValueError):
            BucketCounter(5).add("DEV-1", "SEPEDA", at=T0)


class TestSendQueue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = FakeClock()
        self.queue = SendQueue(os.path.join(self.tmp.name, "q.sqlite3"), clock=self.clock)

    def tearDown(self):
        self.queue.close()
        self.tmp.cleanup()

    def item(self, count):
        return {"cctvCode": "DEV-1", "bucketStart": "2026-11-23T05:50:00.000Z", "bucketMinutes": 5,
                "vehicleType": "RODA_DUA", "count": count}

    def test_newer_value_not_deleted_by_old_confirmation(self):
        self.queue.save_traffic([self.item(3)])
        items = self.queue.ready_to_send(KIND_TRAFFIC, 10)
        self.assertEqual(items[0].payload["count"], 3)
        self.queue.save_traffic([self.item(5)])       # nilai baru datang saat yang lama sedang dikirim
        self.queue.mark_sent(items)                   # konfirmasi versi lama tidak menghapus versi baru
        items2 = self.queue.ready_to_send(KIND_TRAFFIC, 10)
        self.assertEqual(len(items2), 1)
        self.assertEqual(items2[0].payload["count"], 5)
        self.queue.mark_sent(items2)
        self.assertEqual(self.queue.ready_to_send(KIND_TRAFFIC, 10), [])

    def test_retry_later_and_failed(self):
        self.queue.save_traffic([self.item(1)])
        items = self.queue.ready_to_send(KIND_TRAFFIC, 10)
        self.queue.retry_later(items, "HTTP 503")
        self.assertEqual(self.queue.ready_to_send(KIND_TRAFFIC, 10), [])   # menunggu jeda
        self.clock.now += 3
        items = self.queue.ready_to_send(KIND_TRAFFIC, 10)
        self.assertEqual(items[0].attempts, 1)
        self.queue.mark_failed(items, "HTTP 422")
        self.clock.now += 1000
        self.assertEqual(self.queue.ready_to_send(KIND_TRAFFIC, 10), [])
        self.assertEqual(self.queue.counts(), {"traffic_failed": 1})

    def test_violation_dedupe(self):
        meta = {"externalId": "x-1"}
        self.assertTrue(self.queue.save_violation(meta, JPEG))
        self.assertFalse(self.queue.save_violation(meta, JPEG))
        self.assertEqual(self.queue.ready_to_send(KIND_VIOLATION, 10)[0].image, JPEG)

    def test_delete_older_than(self):
        self.queue.save_traffic([self.item(1)])
        self.clock.now += 8 * 24 * 3600
        self.assertEqual(self.queue.delete_older_than(), 1)


class TestApiClient(MockBackendMixin, unittest.TestCase):
    def setUp(self):
        self.start_backend()

    def tearDown(self):
        self.stop_backend()

    def test_get_cctvs_unwraps_envelope(self):
        self.assertEqual(ApiClient(self.url, "k").get_cctvs()[0]["code"], "DEV-1")

    def test_state_page_open_without_key(self):
        import requests
        for path in ("/", "/mock/state", "/mock/state/"):
            resp = requests.get(self.url + path, timeout=5)
            self.assertEqual(resp.status_code, 200, path)
            self.assertIn("traffic", resp.json()["data"])

    def test_bad_key_is_retryable(self):
        with self.assertRaises(ApiError) as ctx:
            ApiClient(self.url, "salah").get_cctvs()
        self.assertEqual(ctx.exception.status, 401)
        self.assertTrue(ctx.exception.retryable)

    def test_validation_error_not_retryable(self):
        with self.assertRaises(ApiError) as ctx:
            ApiClient(self.url, "k").send_traffic_counts([])
        self.assertEqual(ctx.exception.status, 422)
        self.assertFalse(ctx.exception.retryable)

    def test_network_error_retryable(self):
        with self.assertRaises(ApiError) as ctx:
            ApiClient("http://127.0.0.1:9", "k", timeout=1).get_cctvs()
        self.assertIsNone(ctx.exception.status)
        self.assertTrue(ctx.exception.retryable)

    def test_violation_multipart(self):
        meta = {"externalId": "DEV-1-a", "cctvCode": "DEV-1", "type": "CONTRAFLOW", "vehicleType": "RODA_DUA",
                "occurredAt": "2026-11-23T05:51:12.000Z", "plateNumber": None, "description": "uji", "confidence": 0.9}
        client = ApiClient(self.url, "k")
        first = client.send_violation(meta, JPEG)
        self.assertEqual(first["duplicate"], False)
        self.assertEqual(client.send_violation(meta, JPEG), {"duplicate": True, "id": first["id"]})
        self.assertEqual(self.state.violations["DEV-1-a"]["imageBytes"], len(JPEG))

    def test_violation_unknown_cctv_is_permanent_error(self):
        meta = {"externalId": "X-a", "cctvCode": "TIDAK-ADA", "type": "CONTRAFLOW", "vehicleType": "RODA_DUA",
                "occurredAt": "2026-11-23T05:51:12.000Z"}
        with self.assertRaises(ApiError) as ctx:
            ApiClient(self.url, "k").send_violation(meta, JPEG)
        self.assertEqual(ctx.exception.status, 400)
        self.assertFalse(ctx.exception.retryable)


class TestReporterEndToEnd(MockBackendMixin, unittest.TestCase):
    def setUp(self):
        self.start_backend()
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = FakeClock()

    def tearDown(self):
        self.stop_backend()
        self.tmp.cleanup()

    def make(self, url=None, code="DEV-1"):
        settings = Settings(api_url=url or self.url, api_key="k",
                            send_queue_path=os.path.join(self.tmp.name, "q.sqlite3"))
        return Reporter(code, settings, clock=self.clock)

    def test_counts_heartbeat_violation(self):
        rep = self.make()
        for vehicle_type in ("RODA_DUA", "RODA_DUA", "RODA_EMPAT", "TRUK_BUS"):
            rep.record_vehicle(vehicle_type)
        ext = rep.report_violation("RODA_DUA", JPEG, description="Lawan arah", confidence=0.87)
        self.assertTrue(ext.startswith("DEV-1-"))
        rep.tick()
        snap = self.state.summary()
        counts = {t["vehicleType"]: t["count"] for t in snap["traffic"]}
        self.assertEqual(counts, {"RODA_DUA": 2, "RODA_EMPAT": 1, "TRUK_BUS": 1})
        self.assertIn("DEV-1", snap["heartbeats"])
        self.assertIn(ext, self.state.violations)
        self.assertEqual(rep.queue.counts(), {})
        # kendaraan baru di bucket yang sama → nilai kumulatif menimpa di backend
        rep.record_vehicle("RODA_DUA")
        self.clock.now += 31
        rep.tick()
        counts = {t["vehicleType"]: t["count"] for t in self.state.summary()["traffic"]}
        self.assertEqual(counts["RODA_DUA"], 3)
        self.assertEqual(len(self.state.summary()["traffic"]), 3)   # tetap 3 baris (upsert)
        rep.stop(send_remaining=False)

    def test_backend_down_then_recovers(self):
        port = self.server.server_address[1]
        self.stop_backend()                                # backend mati
        rep = self.make(url=f"http://127.0.0.1:{port}")
        rep.client.timeout = 1
        rep.record_vehicle("RODA_DUA")
        rep.report_violation("RODA_EMPAT", JPEG)
        rep.tick()
        self.assertEqual(rep.queue.counts(), {"traffic": 1, "violation": 1})   # tertahan di antrean
        self.start_backend(port=port)                      # backend hidup lagi di port yang sama
        self.clock.now += 600                              # lewati jeda coba-ulang
        rep.tick()
        self.assertEqual(rep.queue.counts(), {})
        self.assertEqual(len(self.state.violations), 1)
        self.assertEqual(self.state.summary()["traffic"][0]["count"], 1)
        rep.stop(send_remaining=False)

    def test_unknown_cctv_rejected_not_retried(self):
        rep = self.make(code="TIDAK-ADA")
        rep.record_vehicle("RODA_DUA")
        rep.report_violation("RODA_DUA", JPEG)
        rep.tick()
        # hitungan: backend membalas 200 + rejected → tidak diulang; pelanggaran: 400 → failed
        self.assertEqual(rep.queue.counts(), {"violation_failed": 1})
        self.assertEqual(self.state.summary()["trafficRows"], 0)
        rep.stop(send_remaining=False)


if __name__ == "__main__":
    unittest.main()
