import http.client
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

import main


class HealthEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), main.HealthHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status, body

    def test_health_route_returns_json_without_undefined_path_error(self):
        old = main.HEALTH_STATE["last_poll"]
        try:
            main.HEALTH_STATE["last_poll"] = time.monotonic()
            status, body = self.request("/health?source=render")
            self.assertEqual(status, 200)
            payload = json.loads(body.decode("utf-8"))
            self.assertEqual(payload["service"], "MASIH-GUARD-BALE")
            self.assertEqual(payload["status"], "running")
        finally:
            main.HEALTH_STATE["last_poll"] = old

    def test_stale_poll_and_unknown_paths_are_reported(self):
        old = main.HEALTH_STATE["last_poll"]
        try:
            main.HEALTH_STATE["last_poll"] = time.monotonic() - 181
            status, body = self.request("/health")
            self.assertEqual(status, 503)
            self.assertEqual(json.loads(body.decode("utf-8"))["status"], "poll_stale")
            status, _ = self.request("/favicon.ico")
            self.assertEqual(status, 404)
        finally:
            main.HEALTH_STATE["last_poll"] = old


if __name__ == "__main__":
    unittest.main()
