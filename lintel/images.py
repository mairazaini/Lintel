"""Image proxy + disk cache.

Why: archive thumbnails are slow, sometimes broken, and served from many hosts.
Every photo is downloaded and checked once on the server; broken ones are dropped
before the phone ever sees them, and good ones are served from local disk with
year-long cache headers, so previews appear instantly.

Safety (the app is public): only allow-listed archive hosts, also on redirects,
size-capped, and only real image content types.
"""
import hashlib
import os
import urllib.parse
import urllib.request

from .net import UA

ALLOWED_HOSTS = {
    "finna.fi", "www.finna.fi", "api.finna.fi",
    "pastvu.com",
    "upload.wikimedia.org", "thumb.wikimedia.org", "commons.wikimedia.org",
    "api.europeana.eu",
}
MAX_BYTES = 6 * 1024 * 1024
MIN_BYTES = 1200            # smaller = placeholder / error image
DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "img")
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}


def allowed(url):
    try:
        u = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return u.scheme == "https" and u.hostname in ALLOWED_HOSTS


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise urllib.error.URLError(f"redirect to non-archive host blocked: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def _path(url):
    h = hashlib.sha1(url.encode()).hexdigest()
    return os.path.join(DIR, h[:2], h)


def proxied(url):
    return "/img?u=" + urllib.parse.quote(url, safe="") if url and allowed(url) else None


def get(url, timeout=6):
    """Return (bytes, content_type) from disk cache or the archive; None if broken."""
    if not allowed(url):
        return None
    base = _path(url)
    for ctype, ext in EXT.items():
        if os.path.exists(f"{base}.{ext}"):
            with open(f"{base}.{ext}", "rb") as fh:
                return fh.read(), ctype
    if os.path.exists(base + ".bad"):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*"})
        with _opener.open(req, timeout=timeout) as r:
            ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            data = r.read(MAX_BYTES + 1)
    except Exception:
        return None                       # transient: don't mark bad, retry next time
    os.makedirs(os.path.dirname(base), exist_ok=True)
    if ctype not in EXT or not (MIN_BYTES <= len(data) <= MAX_BYTES):
        open(base + ".bad", "w").close()
        return None
    tmp = f"{base}.{EXT[ctype]}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, f"{base}.{EXT[ctype]}")
    return data, ctype


def ok(url, timeout=6):
    return get(url, timeout) is not None
