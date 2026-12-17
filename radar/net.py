"""Small HTTP helper: JSON in/out, gzip, retries, polite per-host throttling and 429 back-off."""
import gzip
import json
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (compatible; job-radar/1.0; personal job search)"

_locks = {}
_last = {}
_guard = threading.Lock()
# Minimum seconds between requests to one throttle group (Workday rate-limits per cluster).
GAPS = {"workday": 0.6, "ats": 0.08, "default": 0.0}
REFUSED = {}  # throttle group -> number of 429 answers this run
BREAKER = 6


def _group(url):
    host = urllib.parse.urlsplit(url).hostname or ""
    if host.endswith("myworkdayjobs.com"):
        return "workday:" + host.split(".")[1]  # wd1, wd5 ...
    return "host:" + host


def _wait(group):
    gap = (GAPS["workday"] if group.startswith("workday") else
           GAPS["ats"] if any(h in group for h in ("greenhouse", "lever.co", "ashbyhq", "smartrecruiters")) else GAPS["default"])
    if not gap:
        return
    with _guard:
        lock = _locks.setdefault(group, threading.Lock())
    with lock:
        now = time.monotonic()
        delta = _last.get(group, 0) + gap - now
        if delta > 0:
            time.sleep(delta)
        _last[group] = time.monotonic()


class HTTPFail(Exception):
    def __init__(self, code, url):
        super().__init__(f"HTTP {code} {url}")
        self.code = code


def group_of(url):
    return _group(url)


def blocked(url):
    """True once a throttle group (e.g. one Workday cluster) has refused us too often this run."""
    return REFUSED.get(_group(url), 0) >= BREAKER


def fetch(url, data=None, timeout=40, retries=3, as_json=True, headers=None):
    body = json.dumps(data).encode() if data is not None else None
    hdrs = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip",
            "Accept-Language": "en-US"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    group = _group(url)
    for attempt in range(retries + 1):
        _wait(group)
        try:
            req = urllib.request.Request(url, data=body, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw) if as_json else raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                if e.code == 429:
                    with _guard:
                        REFUSED[group] = REFUSED.get(group, 0) + 1
                    if group.startswith("workday") and (attempt >= 1 or REFUSED[group] >= BREAKER):
                        raise HTTPFail(429, url)
                if attempt == retries:
                    raise HTTPFail(e.code, url)
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = float(ra) if ra and ra.isdigit() else (2 ** attempt) * 2 + random.random()
                time.sleep(min(wait, 30))
                continue
            raise HTTPFail(e.code, url)
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
            if attempt == retries:
                raise HTTPFail(0, url) from e
            time.sleep(1.5 * (attempt + 1))
