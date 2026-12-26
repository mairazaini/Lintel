"""Lintel server: static app + /api endpoints. Run: python3 server.py"""
import json
import mimetypes
import os
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from lintel import cache, dig, facts, images, osm, photos

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.realpath(os.path.join(ROOT, "static"))
PORT = int(os.environ.get("PORT", "8787"))


# Public safety net for the paid feature: Dig Deeper calls per visitor and in total, per day.
DIG_PER_IP = int(os.environ.get("LINTEL_DIG_PER_IP", "5"))
DIG_PER_DAY = int(os.environ.get("LINTEL_DIG_PER_DAY", "60"))
_dig_counts = {}


def dig_allowed(ip, cached):
    if cached:
        return True                          # already researched: free to show
    day = time.strftime("%Y-%m-%d")
    if _dig_counts.get("day") != day:
        _dig_counts.clear(); _dig_counts["day"] = day
    total, mine = _dig_counts.get("_total", 0), _dig_counts.get(ip, 0)
    if total >= DIG_PER_DAY or mine >= DIG_PER_IP:
        return False
    _dig_counts["_total"], _dig_counts[ip] = total + 1, mine + 1
    return True


def card_for(osm_id):
    b = osm.building_by_id(osm_id)
    if not b:
        raise LookupError("That building is not in OpenStreetMap any more.")
    return cache.cached(f"card:v4:{osm_id}", 7 * cache.DAY, lambda: facts.building_facts(b))


class Handler(BaseHTTPRequestHandler):
    server_version = "Lintel/0.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("  " + fmt % args + "\n")

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC, rel))
        if os.path.commonpath([full, STATIC]) != STATIC or not os.path.isfile(full):
            full = os.path.join(STATIC, "index.html")
        with open(full, "rb") as fh:
            body = fh.read()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith(".js"):
            ctype = "text/javascript"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _image(self, src):
        got = images.get(src)
        if not got:
            self.send_response(404)
            self.send_header("Cache-Control", "max-age=300")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data, ctype = got
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(data)

    def _route(self, method):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path == "/img" and method == "GET":
                return self._image(q.get("u", ""))
            if url.path == "/api/config" and method == "GET":
                return self._json(200, {"dig": dig.available()})
            if url.path == "/api/buildings" and method == "GET":
                return self._json(200, osm.buildings_near(float(q["lat"]), float(q["lon"])))
            if url.path == "/api/building" and method == "GET":
                return self._json(200, card_for(q["id"]))
            if url.path == "/api/photos" and method == "GET":
                card = card_for(q["id"])
                return self._json(200, cache.cached(f"photos:v9:{q['id']}", 7 * cache.DAY,
                                                    lambda: photos.find_photos(card)))
            if url.path == "/api/dig" and method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                if length > 4096:
                    return self._json(413, {"error": "too_large", "message": "Request too large."})
                body = json.loads(self.rfile.read(length) or b"{}")
                card = card_for(body["id"])
                ip = self.headers.get("Cf-Connecting-Ip") or self.client_address[0]
                if not dig_allowed(ip, dig.is_cached(card)):
                    return self._json(429, {"error": "limit", "message": "Dig Deeper has reached today's limit. Try again tomorrow."})
                result = dig.dig(card)
                return self._json(200 if "error" not in result else 502, result)
            if url.path.startswith("/api/"):
                return self._json(404, {"error": "not_found"})
            if method == "GET":
                return self._static(url.path)
            return self._json(405, {"error": "method"})
        except (KeyError, ValueError):
            return self._json(400, {"error": "bad_request", "message": "Missing or invalid parameter."})
        except LookupError as e:
            return self._json(404, {"error": "not_found", "message": str(e)})
        except Exception:
            traceback.print_exc()                       # details stay in the server log
            return self._json(502, {"error": "upstream", "message": "A data source didn't answer. Try again in a moment."})

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")


if __name__ == "__main__":
    print(f"Lintel running: http://localhost:{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
