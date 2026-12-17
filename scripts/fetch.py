"""Pull every source, keep jobs that fit, enrich with descriptions, de-duplicate, score, and write the website data.

Usage: python3 scripts/fetch.py [--quick] [--budget MINUTES]
  --quick   only aggregators + priority portals (for local testing)
"""
import hashlib
import json
import re
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from radar import sources as S  # noqa: E402
from radar.classify import PROFILE, evaluate, score, sponsorship, min_years, skills_in, clean_text, is_us  # noqa: E402
from radar.net import HTTPFail, blocked, REFUSED  # noqa: E402

DATA, SITE = ROOT / "data", ROOT / "docs" / "data"
QUICK = "--quick" in sys.argv
BUDGET = float(sys.argv[sys.argv.index("--budget") + 1]) * 60 if "--budget" in sys.argv else 35 * 60
DETAIL_CAP = 150 if QUICK else 450
T0 = time.time()
NOW = time.time()
errors, counts = [], {}


def log(*a):
    print(f"[{time.time() - T0:6.0f}s]", *a, flush=True)


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\(.*?\)|\b(inc|llc|ltd|corp|corporation|co|company|the|group|holdings|plc|lp|l\.p)\b\.?", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def portal_key(p):
    return f"workday:{p['tenant']}:{p['site']}".lower() if p["ats"] == "workday" else f"{p['ats']}:{p['id']}".lower()


def run_portals(portals):
    shard_n = 4
    shard = int(NOW // (6 * 3600)) % shard_n
    chosen, skipped = [], set()
    for i, p in enumerate(portals):
        if QUICK and not p.get("priority"):
            continue
        heavy = p["ats"] == "workday"
        if heavy and not p.get("priority") and (int(hashlib.md5(portal_key(p).encode()).hexdigest(), 16) % shard_n) != shard:
            skipped.add(portal_key(p))
            continue
        chosen.append(p)
    log(f"portals this run: {len(chosen)} (skipped workday shard: {len(skipped)})")
    raws, ok, failed, reasons = [], 0, 0, {}

    def one(p):
        if time.time() - T0 > BUDGET * 0.5:
            return p, None, "budget"
        if p["ats"] == "workday" and blocked(f"https://{p['host']}/"):
            return p, None, "budget"
        try:
            rows = S.PORTAL_READERS[p["ats"]](p)
            for r in rows:
                r["pk"] = portal_key(p)
                r["yc"] = p.get("yc")
                r["houston_co"] = p.get("houston")
            return p, rows, None
        except HTTPFail as e:
            return p, None, f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            return p, None, type(e).__name__

    # Workday goes through a slower, throttled lane; everything else in parallel.
    with ThreadPoolExecutor(10) as wd_pool, ThreadPoolExecutor(24) as pool:
        futs = [(wd_pool if p["ats"] == "workday" else pool).submit(one, p) for p in chosen]
        for f in as_completed(futs):
            p, rows, err = f.result()
            if err:
                failed += 1
                reasons[err] = reasons.get(err, 0) + 1
                if err in ("budget", "HTTP 429"):
                    skipped.add(portal_key(p))
                elif err not in ("HTTP 404", "HTTP 422"):
                    errors.append(f"{p['ats']} {p['name']}: {err}")
                continue
            ok += 1
            raws.extend(rows)
    counts["portals_ok"], counts["portals_failed"], counts["fail_reasons"] = ok, failed, reasons
    counts["workday_refused"] = REFUSED
    log(f"portals ok={ok} failed={failed} raw jobs={len(raws)} 429s={REFUSED}")
    return raws, skipped


def run_aggregators():
    raws = []
    jobs = {"simplify": lambda: S.simplify(PROFILE["max_age_days"])[0], "hn": S.hn_who_is_hiring,
            "remotive": S.remotive, "remoteok": S.remoteok, "amazon": S.amazon}
    with ThreadPoolExecutor(5) as ex:
        futs = {ex.submit(f): n for n, f in jobs.items()}
        for f in as_completed(futs):
            n = futs[f]
            try:
                rows = f.result()
                counts[f"raw_{n}"] = len(rows)
                raws.extend(rows)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{n}: {e}")
                traceback.print_exc()
    log(f"aggregators raw jobs={len(raws)}")
    return raws


def jid(j):
    return hashlib.sha1(f"{norm(j['c'])}|{norm(j['t'])}".encode()).hexdigest()[:12]


def main():
    state_f = DATA / "state.json"
    first_run = not state_f.exists()
    state = json.loads(state_f.read_text()) if state_f.exists() else {}
    portals = json.loads((DATA / "portals.json").read_text())
    agg = run_aggregators()
    raws, skipped = run_portals(portals)
    raws += agg
    max_age = PROFILE["max_age_days"] * 86400

    jobs = {}
    for r in raws:
        if r.get("posted") and r["posted"] < NOW - max_age:
            continue
        j = evaluate(r)
        if not j:
            continue
        j["id"] = jid(j)
        j["pk"], j["yc"], j["hou_co"] = r.get("pk"), r.get("yc"), r.get("houston_co")
        cur = jobs.get(j["id"])
        if not cur:
            jobs[j["id"]] = j
            continue
        # merge duplicates: prefer the direct company portal link, keep every source name
        direct = j["src"][0] not in ("Simplify Internships", "Simplify New Grad") and cur["src"][0].startswith("Simplify")
        base, other = (j, cur) if direct else (cur, j)
        base["src"] = sorted(set(base["src"]) | set(other["src"]))
        base["spons"] = base["spons"] or other["spons"]
        base["posted"] = min(x for x in (base["posted"], other["posted"], NOW) if x)
        base["skills"] = sorted(set(base["skills"]) | set(other["skills"]))
        base["loc"] = list(dict.fromkeys((base.get("loc") or []) + (other.get("loc") or [])))[:8]
        base["degrees"] = base.get("degrees") or other.get("degrees")
        base["terms"] = base.get("terms") or other.get("terms")
        base["_ref"] = base.get("_ref") or other.get("_ref")
        base["yc"] = base.get("yc") or other.get("yc")
        base["hou_co"] = base.get("hou_co") or other.get("hou_co")
        jobs[j["id"]] = base
    log(f"fit jobs after filter+dedupe: {len(jobs)}")

    # Carry over jobs from portals not polled this run (Workday shards), if seen in the last 3 days.
    prev_f = SITE / "jobs.json"
    if prev_f.exists() and skipped:
        kept = 0
        for j in json.loads(prev_f.read_text())["jobs"]:
            if j.get("pk") in skipped and j["id"] not in jobs and state.get(j["id"], {}).get("last", 0) > NOW - 3 * 86400:
                # saved jobs drop empty fields; put the defaults back
                for k, d in (("spons", ""), ("skills", []), ("loc", []), ("src", []), ("yoe", None), ("posted", None)):
                    j.setdefault(k, d)
                jobs[j["id"]] = j
                kept += 1
        log(f"carried over {kept} jobs from portals skipped this run")

    # Enrich: read full descriptions (sponsorship language, years of experience, skills) once per job, cached in state.
    need = []
    for j in jobs.values():
        st = state.get(j["id"], {})
        if "spons" in st:
            j["spons"] = j["spons"] or st["spons"]
            j["yoe"] = j.get("yoe") or st.get("yoe")
            j["skills"] = sorted(set(j["skills"]) | set(st.get("skills", [])))
            j["has_desc"] = True
        elif not j.get("has_desc") and j.get("_ref"):
            need.append(j)
    need.sort(key=lambda j: score(j), reverse=True)
    need = need[:DETAIL_CAP]
    log(f"reading {len(need)} job descriptions")
    dropped = 0

    def enrich(j):
        if time.time() - T0 > BUDGET * 0.9:
            return j, None
        try:
            return j, S.detail(j["_ref"])
        except Exception:  # noqa: BLE001
            return j, None

    with ThreadPoolExecutor(20) as ex:
        for j, res in ex.map(enrich, need):
            if not res:
                continue
            desc, locs = res
            desc = clean_text(desc)
            j["spons"] = j["spons"] or sponsorship(desc)
            j["yoe"] = min_years(desc)
            j["skills"] = sorted(set(j["skills"]) | set(skills_in(desc)))
            j["has_desc"] = True
            if locs and any(locs):
                j["loc"] = list(dict.fromkeys([l for l in locs if l] + (j.get("loc") or [])))[:8]
            state.setdefault(j["id"], {}).update({"spons": j["spons"], "yoe": j["yoe"], "skills": j["skills"]})
            if (j["lvl"] == "open" and j["yoe"] and j["yoe"] >= 3) or not is_us(j["loc"]):
                j["drop"] = True
                dropped += 1
    log(f"dropped after reading descriptions: {dropped}")
    state_f.write_text(json.dumps(state, separators=(",", ":")))  # keep enrichment even if a later step fails

    out = []
    for j in jobs.values():
        if j.get("drop"):
            continue
        st = state.setdefault(j["id"], {})
        st.setdefault("seen", (j.get("posted") or NOW) if first_run else min(NOW, max(j.get("posted") or NOW, NOW - 86400)))
        st["last"] = NOW
        j["seen"] = st["seen"]
        j["score"] = score(j)
        j.pop("_ref", None)
        j.pop("has_desc", None)
        out.append({k: v for k, v in j.items() if k == "score" or v not in (None, [], "", False)})
    out.sort(key=lambda j: (-j["score"], -(j.get("posted") or 0)))

    # prune state for jobs gone for 60 days
    state = {k: v for k, v in state.items() if v.get("last", NOW) > NOW - 60 * 86400}
    state_f.write_text(json.dumps(state, separators=(",", ":")))

    SITE.mkdir(parents=True, exist_ok=True)
    gen = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (SITE / "jobs.json").write_text(json.dumps({"generated": gen, "jobs": out}, separators=(",", ":")))
    by_src, by_fam, by_lvl = {}, {}, {}
    for j in out:
        for s in j["src"]:
            by_src[s] = by_src.get(s, 0) + 1
        by_fam[j["fam"]] = by_fam.get(j["fam"], 0) + 1
        by_lvl[j["lvl"]] = by_lvl.get(j["lvl"], 0) + 1
    meta = {"generated": gen, "seconds": round(time.time() - T0), "total": len(out), "by_source": by_src,
            "by_family": by_fam, "by_level": by_lvl, "counts": counts, "errors": errors[:60], "errors_total": len(errors),
            "families": {k: v["label"] for k, v in PROFILE["families"].items()}, "quick": QUICK}
    (SITE / "meta.json").write_text(json.dumps(meta, indent=1))
    comp = {}
    for p in portals:
        c = comp.setdefault(p["name"], {"name": p["name"], "boards": [], "houston": p.get("houston"), "yc": p.get("yc"),
                                        "priority": p.get("priority"), "open": 0})
        url = (f"https://{p['host']}/{p['site']}" if p["ats"] == "workday" else
               {"greenhouse": "https://job-boards.greenhouse.io/{}", "lever": "https://jobs.lever.co/{}",
                "ashby": "https://jobs.ashbyhq.com/{}", "smartrecruiters": "https://jobs.smartrecruiters.com/{}"}[p["ats"]].format(p["id"]))
        c["boards"].append({"ats": p["ats"], "url": url})
    by_norm = {norm(k): k for k in comp}
    for j in out:
        n = by_norm.get(norm(j["c"]))
        if n:
            comp[n]["open"] += 1
    (SITE / "companies.json").write_text(json.dumps({"portals": list(comp.values()),
        "watch": json.loads((ROOT / "config" / "companies.json").read_text())["watch"]}, separators=(",", ":")))
    (SITE / "sources.json").write_text((ROOT / "config" / "sources.json").read_text())

    # Digest for the daily GitHub issue: best jobs first seen in the last 24 hours.
    fresh = [j for j in out if j["seen"] > NOW - 86400][:40]
    lines = [f"# Job radar digest — {gen[:10]}", "", f"{len(fresh)} new matches in the last 24 hours "
             f"({len(out)} open in total). Full list: the radar website.", ""]
    for j in fresh:
        flag = {"no": " ⚠️ no sponsorship", "citizen": " ⛔ citizens only", "yes": " ✅ sponsors"}.get(j.get("spons", ""), "")
        lines.append(f"- **{j['score']}** · [{j['t']}]({j['url']}) — {j['c']} · {', '.join(j.get('loc', [])[:2]) or 'n/a'} · "
                     f"{j['lvl'].replace('_', ' ')}{flag}")
    (DATA / "digest.md").write_text("\n".join(lines) + "\n")
    log(f"done: {len(out)} jobs, {len(fresh)} new in 24h, {len(errors)} errors")


if __name__ == "__main__":
    main()
