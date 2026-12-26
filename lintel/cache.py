"""Tiny sqlite key/value cache so free APIs are hit once per building."""
import json
import os
import sqlite3
import threading
import time

_DB = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "cache.sqlite")
_lock = threading.Lock()
_conn = None


def _db():
    global _conn
    if _conn is None:
        os.makedirs(os.path.dirname(_DB), exist_ok=True)
        _conn = sqlite3.connect(_DB, check_same_thread=False)
        _conn.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, t REAL)")
    return _conn


def get(key, max_age):
    with _lock:
        row = _db().execute("SELECT v, t FROM kv WHERE k=?", (key,)).fetchone()
    if row and (max_age is None or time.time() - row[1] < max_age):
        return json.loads(row[0])
    return None


def put(key, value):
    with _lock:
        _db().execute("REPLACE INTO kv VALUES (?,?,?)", (key, json.dumps(value), time.time()))
        _db().commit()
    return value


def cached(key, max_age, fn):
    hit = get(key, max_age)
    if hit is not None:
        return hit
    return put(key, fn())


DAY = 86400
