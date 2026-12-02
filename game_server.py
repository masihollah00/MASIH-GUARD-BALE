"""Tiny HTTP server for the responsive lobby and the ported 50-game engine."""
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlparse

log = logging.getLogger("masih-guard-games")
ROOT = Path(__file__).resolve().parent


class GameHandler(BaseHTTPRequestHandler):
    def _send(self, status, body, content_type):
        payload = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/", "/health", "/healthz", "/ready"):
            self._send(200, "MASIH GUARD BALE game server is running", "text/plain; charset=utf-8")
            return
        if path in ("/games", "/arena"):
            file_name = "games_lobby.html"
        elif path == "/game":
            file_name = "game_engine.html"
        else:
            self._send(404, "صفحه پیدا نشد", "text/plain; charset=utf-8")
            return
        try:
            payload = (ROOT / file_name).read_bytes()
            self._send(200, payload, "text/html; charset=utf-8")
        except OSError:
            log.exception("Game page could not be read: %s", file_name)
            self._send(500, "صفحه بازی در دسترس نیست", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        if args and str(args[1:2]).startswith(("4", "5")):
            log.warning("Game HTTP: " + fmt, *args)


def start_game_server():
    port = int(os.getenv("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), GameHandler)
    thread = Thread(target=server.serve_forever, name="masih-game-web", daemon=True)
    thread.start()
    log.info("Game web server listening on port %s", port)
    return server
