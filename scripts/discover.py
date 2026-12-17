"""Find company career portals to monitor.

1. Mine every job link in the Simplify internship + new-grad lists (thousands of companies) for their
   Workday / Greenhouse / Lever / Ashby / SmartRecruiters board IDs.
2. Add the hand-picked portals from config/companies.json.
3. Probe Y Combinator companies that are hiring (yc-oss API) for a public Ashby / Lever / Greenhouse board.
Writes data/portals.json. Run weekly (the GitHub Action does)."""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from radar.net import fetch, HTTPFail  # noqa: E402
from radar.sources import SIMPLIFY  # noqa: E402

DATA = ROOT / "data"
CFG = json.loads((ROOT / "config" / "companies.json").read_text())
BAD_WD_SITE = re.compile(r"private|internal|alumni|conversion|sourcer|contractor|targeted|referral|employee|_int\b|^wfm", re.I)
PATS = {
    "greenhouse": re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_app\?for=)?([A-Za-z0-9_-]+)"),
    "lever": re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)"),
    "ashby": re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)"),
    "workday": re.compile(r"https://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)"),
    "smartrecruiters": re.compile(r"jobs\.smartrecruiters\.com/([A-Za-z0-9_-]+)"),
}


def key(p):
    if p["ats"] == "workday":
        return f"workday:{p['tenant']}:{p['site']}".lower()
    return f"{p['ats']}:{p['id']}".lower()


def from_simplify():
    found = {}
    for name, url in SIMPLIFY.items():
        for x in fetch(url, timeout=120):
            u = x.get("url") or ""
            for ats, rx in PATS.items():
                m = rx.search(u)
                if not m:
                    continue
                if ats == "workday":
                    tenant, wd, site = m.groups()
                    if BAD_WD_SITE.search(site) or site.lower() in ("job", "en-us", "details"):
                        break
                    p = {"name": x["company_name"].strip(), "ats": ats, "host": f"{tenant}.{wd}.myworkdayjobs.com",
                         "tenant": tenant, "site": site}
                else:
                    slug = m.group(1)
                    if slug.lower() in ("embed", "jobs", "job_app"):
                        break
                    p = {"name": x["company_name"].strip(), "ats": ats, "id": slug}
                k = key(p)
                cur = found.setdefault(k, {**p, "hits": 0, "last": 0, "via": "Simplify"})
                cur["hits"] += 1
                cur["last"] = max(cur["last"], x.get("date_posted") or 0)
                break
    return found


def probe_yc(existing_names):
    cache_f = DATA / "yc_probe.json"
    cache = json.loads(cache_f.read_text()) if cache_f.exists() else {}
    comps = fetch("https://yc-oss.github.io/api/companies/hiring.json", timeout=120)
    us = [c for c in comps if re.search(r"United States|USA|America|Remote", c.get("all_locations") or "", re.I)
          or not c.get("all_locations")]
    todo = [c for c in us if time.time() - cache.get(c["slug"], {}).get("checked", 0) > 30 * 86400]
    print(f"YC hiring: {len(comps)}, US/remote: {len(us)}, to probe: {len(todo)}")

    def probe(c):
        s = c["slug"]
        res = None
        for ats, url in (("ashby", f"https://api.ashbyhq.com/posting-api/job-board/{s}"),
                         ("lever", f"https://api.lever.co/v0/postings/{s}?mode=json&limit=1"),
                         ("greenhouse", f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs")):
            try:
                d = fetch(url, retries=1, timeout=30)
            except HTTPFail:
                continue
            n = len(d.get("jobs", [])) if isinstance(d, dict) else len(d)
            if n:
                res = {"ats": ats, "id": s}
                break
        return c, res

    with ThreadPoolExecutor(16) as ex:
        for c, res in ex.map(probe, todo):
            cache[c["slug"]] = {"checked": time.time(), "name": c["name"], "batch": c.get("batch"),
                                "industry": c.get("industry"), "found": res}
    cache_f.write_text(json.dumps(cache, indent=0, sort_keys=True))
    out = {}
    for s, v in cache.items():
        if v.get("found"):
            p = {"name": v["name"], **v["found"], "yc": v.get("batch") or True, "via": "Y Combinator"}
            out[key(p)] = p
    print(f"YC companies with an open job board: {len(out)}")
    return out


def main():
    skip_yc = "--no-yc" in sys.argv
    portals = from_simplify()
    print(f"Simplify-derived portals: {len(portals)}")
    for p in CFG["portals"]:
        portals.setdefault(key(p), {**p, "via": "curated"})
    if not skip_yc:
        for k, p in probe_yc({p["name"] for p in portals.values()}).items():
            if k in portals:
                portals[k]["yc"] = p["yc"]
            else:
                portals[k] = p
    hou = [h.lower() for h in CFG["houston"]]
    pri = [h.lower() for h in CFG["priority"]]
    for p in portals.values():
        n = p["name"].lower()
        p["houston"] = p.get("houston") or any(n.startswith(h) for h in hou)
        p["priority"] = p.get("priority") or p["houston"] or any(n.startswith(h) for h in pri) or p.get("via") == "curated"
    rows = sorted(portals.values(), key=lambda p: (not p["priority"], p["name"].lower()))
    (DATA / "portals.json").write_text(json.dumps(rows, indent=0))
    by = {}
    for p in rows:
        by[p["ats"]] = by.get(p["ats"], 0) + 1
    print("portals by ATS:", by, "priority:", sum(p["priority"] for p in rows))


if __name__ == "__main__":
    main()
