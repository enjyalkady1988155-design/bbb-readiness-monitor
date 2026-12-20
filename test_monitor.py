#!/usr/bin/env python3
"""Tests for BBB Readiness Monitor. Stdlib unittest; local server only."""
import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import monitor
from monitor import Target, check_target, classify, detect_changes, format_dual


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/ok":
            body, code = b"<html>ZA Media ready</html>", 200
        elif self.path == "/err":
            body, code = b"boom", 500
        elif self.path == "/missing":
            body, code = b"nope", 404
        else:
            body, code = b"plain", 200
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"


class TestTimezone(unittest.TestCase):
    def test_winter_utc_plus_2(self):
        s = format_dual(datetime(2026, 12, 20, 0, 0, 0, tzinfo=timezone.utc))
        self.assertIn("2026-12-20 02:00:00 Africa/Cairo (UTC+02:00)", s)
        self.assertIn("2026-12-20 00:00:00 UTC", s)

    def test_summer_dst_utc_plus_3(self):
        s = format_dual(datetime(2026, 7, 1, 0, 0, 0, tzinfo=timezone.utc))
        self.assertIn("2026-07-01 03:00:00 Africa/Cairo (UTC+03:00)", s)

    def test_naive_datetime_refused(self):
        with self.assertRaises(ValueError):
            format_dual(datetime(2026, 12, 20, 0, 0, 0))


class TestClassify(unittest.TestCase):
    def setUp(self):
        self.t = Target("t", "https://example.com", keyword="ready")

    def test_up_full_score(self):
        state, score, _ = classify(200, 120, True, 90, self.t, None)
        self.assertEqual((state, score), ("up", 100))

    def test_5xx_is_down(self):
        self.assertEqual(classify(503, 50, None, None, self.t, None)[0], "down")

    def test_network_error_is_down(self):
        state, score, reasons = classify(None, None, None, None, self.t, "refused")
        self.assertEqual((state, score), ("down", 0))
        self.assertIn("refused", reasons[0])

    def test_keyword_missing_degraded(self):
        state, score, _ = classify(200, 100, False, 90, self.t, None)
        self.assertEqual(state, "degraded")
        self.assertLess(score, 100)

    def test_slow_degraded(self):
        self.assertEqual(classify(200, 9000, True, 90, self.t, None)[0], "degraded")

    def test_cert_expiring_soon_degraded(self):
        self.assertEqual(classify(200, 100, True, 5, self.t, None)[0], "degraded")

    def test_cert_unverifiable_degraded_not_down(self):
        state, score, reasons = classify(200, 100, True, None, self.t, None,
                                         cert_error="SSLError: blocked")
        self.assertEqual(state, "degraded")
        self.assertEqual(score, 85)

    def test_cert_expired_down(self):
        self.assertEqual(classify(200, 100, True, -1, self.t, None)[0], "down")


class TestCertParse(unittest.TestCase):
    def test_parse_not_after(self):
        dt = monitor.parse_cert_not_after("Jan  5 12:00:00 2027 GMT")
        self.assertEqual(dt, datetime(2027, 1, 5, 12, 0, 0, tzinfo=timezone.utc))


class TestLiveLocal(ServerCase):
    def test_ok_up_keyword_found(self):
        r = check_target(Target("ok", self.url("/ok"), keyword="ZA Media"))
        self.assertEqual((r.state, r.status, r.keyword_found), ("up", 200, True))
        self.assertIn("Africa/Cairo", r.checked_at_display)
        self.assertIn("UTC", r.checked_at_display)

    def test_500_down(self):
        r = check_target(Target("err", self.url("/err")))
        self.assertEqual((r.state, r.status), ("down", 500))

    def test_404_degraded(self):
        r = check_target(Target("missing", self.url("/missing")))
        self.assertEqual((r.state, r.status), ("degraded", 404))

    def test_keyword_absent_degraded(self):
        r = check_target(Target("kw", self.url("/ok"), keyword="not-there"))
        self.assertEqual(r.state, "degraded")
        self.assertFalse(r.keyword_found)

    def test_closed_port_down(self):
        # Synthetic local failure: nothing listens on 127.0.0.1:9 in this env.
        r = check_target(Target("closed", "http://127.0.0.1:9/", timeout_s=3))
        self.assertEqual(r.state, "down")
        self.assertEqual(r.score, 0)


class TestHistoryAndChanges(ServerCase):
    def test_history_change_and_draft_no_send(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "history.jsonl"
            report = Path(tmp) / "report.html"
            up = [Target("svc", self.url("/ok"), keyword="ZA Media")]
            out1 = monitor.run(up, hist, report)
            self.assertEqual(out1["changes"], [])
            down = [Target("svc", "http://127.0.0.1:9/", timeout_s=3)]
            out2 = monitor.run(down, hist, report)
            self.assertEqual(out2["changes"],
                             [{"name": "svc", "from": "up", "to": "down"}])
            self.assertEqual(len(hist.read_text().splitlines()), 2)
            self.assertTrue(out2["alert_drafts"])
            self.assertIn("لم يُرسل", out2["alert_drafts"][0])
            html_text = report.read_text(encoding="utf-8")
            self.assertIn('dir="rtl"', html_text)
            self.assertIn("Africa/Cairo", html_text)

    def test_no_send_function_exists(self):
        for name in ("send", "send_alert", "notify", "send_email", "send_whatsapp"):
            self.assertFalse(hasattr(monitor, name), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
