"""Small HTTP helpers. One generic User-Agent, no personal details.

Polite to free APIs: at most 2 parallel requests per host, and a short
back-off-and-retry when a host answers 429 Too Many Requests.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Lintel/0.1 (building-history web app prototype)"
_host_slots = {}
_slots_lock = threading.Lock()


def _slot(url):
    host = urllib.parse.urlparse(url).netloc
    with _slots_lock:
        return _host_slots.setdefault(host, threading.BoundedSemaphore(2))


def _url(url, params):
    if not params:
        return url
    return url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)


def _open(req, timeout, retries=3):
    for attempt in range(retries + 1):
        with _slot(req.full_url):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503) or attempt == retries:
                    raise
                wait = min(float(e.headers.get("Retry-After") or 0) or 1.0 * (attempt + 1), 3)
        time.sleep(wait)


def get_json(url, params=None, timeout=20, headers=None, retries=2):
    req = urllib.request.Request(
        _url(url, params),
        headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})},
    )
    return _open(req, timeout, retries)


def post_form_json(url, data, timeout=30):
    req = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(data).encode(),
        headers={"User-Agent": UA, "Accept": "application/json",
                 "Content-Type": "application/x-www-form-urlencoded"},
    )
    return _open(req, timeout, retries=1)
