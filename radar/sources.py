"""Readers for every automated source. Each returns a list of raw job dicts:
{source, company, title, locations[], url, posted(epoch|None), desc?, terms?, degrees?, sponsorship_hint?, ref?}
`ref` lets fetch.py pull a full description later for jobs that pass the first filter."""
import re
import time
import urllib.parse
from datetime import datetime, timezone

from .net import fetch, HTTPFail, blocked

NOW = time.time()


def _ts(s):
    if not s:
        return None
    if isinstance(s, (int, float)):
        return s / 1000 if s > 1e11 else s
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ---------- aggregators ----------
SIMPLIFY = {
    "Simplify Internships": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json",
    "Simplify New Grad": "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
}


def simplify(max_age_days):
    out, raw_all = [], []
    for name, url in SIMPLIFY.items():
        data = fetch(url, timeout=90)
        raw_all.extend(data)
        for x in data:
            if not x.get("active") or not x.get("is_visible", True):
                continue
            if x.get("date_posted", 0) < NOW - max_age_days * 86400:
                continue
            out.append({"source": name, "company": x.get("company_name"), "title": x.get("title"),
                        "locations": x.get("locations") or [], "url": x.get("url"), "posted": x.get("date_posted"),
                        "terms": x.get("terms") or ([] if "Intern" in name else ["New Grad"]),
                        "degrees": x.get("degrees"), "sponsorship_hint": x.get("sponsorship"),
                        "ref": _ref_from_url(x.get("url"))})
    return out, raw_all


def _ref_from_url(u):
    """Turn a known ATS job URL into a detail reference, so we can read the description."""
    if not u:
        return None
    m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", u)
    if m:
        return {"ats": "greenhouse", "slug": m.group(1), "id": m.group(2)}
    m = re.search(r"jobs\.lever\.co/([\w.-]+)/([0-9a-f-]{36})", u)
    if m:
        return {"ats": "lever", "slug": m.group(1), "id": m.group(2)}
    m = re.search(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)(/job/[^?#]+)", u)
    if m:
        return {"ats": "workday", "host": f"{m.group(1)}.{m.group(2)}.myworkdayjobs.com", "tenant": m.group(1),
                "site": m.group(3), "path": m.group(4)}
    return None


def hn_who_is_hiring():
    hits = fetch("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=6")["hits"]
    story = next(h for h in hits if "who is hiring" in h["title"].lower())
    item = fetch(f"https://hn.algolia.com/api/v1/items/{story['objectID']}", timeout=90)
    out = []
    for c in item.get("children", []):
        text = c.get("text") or ""
        plain = re.sub(r"<[^>]+>", " ", text)
        if not re.search(r"\b(intern|internship|new grad|junior|entry[- ]level|early career|recent grad)\b", plain, re.I):
            continue
        first = re.split(r"<p>|\n", text)[0]
        first = re.sub(r"<[^>]+>", "", first)
        parts = [p.strip() for p in first.split("|")]
        company = parts[0][:60] if parts else "HN company"
        role = next((p for p in parts[1:] if re.search(r"engineer|scien|analyst|intern|developer|data|ml|ai", p, re.I)), " ".join(parts[1:3]))
        locs = [p for p in parts[1:] if re.search(r"remote|onsite|on-site|hybrid|, [A-Z]{2}\b|NYC|SF|Houston|Austin|USA|US\b", p, re.I)]
        out.append({"source": "HN Who's Hiring", "company": company, "title": (role or first)[:140], "locations": locs[:3],
                    "url": f"https://news.ycombinator.com/item?id={c['id']}", "posted": c.get("created_at_i"),
                    "desc": text, "terms": ["intern" if re.search(r"\bintern", plain, re.I) else "junior"]})
    return out


def remotive():
    out = []
    for cat in ("data", "software-dev", "business"):
        data = fetch(f"https://remotive.com/api/remote-jobs?category={cat}", timeout=60)
        for j in data.get("jobs", []):
            loc = j.get("candidate_required_location") or "Remote"
            out.append({"source": "Remotive", "company": j.get("company_name"), "title": j.get("title"),
                        "locations": [f"Remote ({loc})"], "url": j.get("url"), "posted": _ts(j.get("publication_date")),
                        "desc": j.get("description")})
    return out


def remoteok():
    data = fetch("https://remoteok.com/api", timeout=60)
    out = []
    for j in data[1:]:
        out.append({"source": "RemoteOK", "company": j.get("company"), "title": j.get("position"),
                    "locations": [("Remote " + (j.get("location") or "")).strip()], "url": j.get("url"),
                    "posted": _ts(j.get("epoch") or j.get("date")), "desc": j.get("description")})
    return out


def amazon():
    out, seen = [], set()
    for q in ("data scientist", "data engineer", "business intelligence engineer", "machine learning", "data analyst",
              "intern", "applied scientist intern", "university graduate"):
        url = ("https://www.amazon.jobs/en/search.json?" +
               urllib.parse.urlencode({"base_query": q, "result_limit": 100, "sort": "recent", "country": "USA"}))
        for j in fetch(url, timeout=60).get("jobs", []):
            if j["id_icims"] in seen:
                continue
            seen.add(j["id_icims"])
            out.append({"source": "Amazon Jobs", "company": "Amazon", "title": j.get("title"),
                        "locations": [j.get("normalized_location") or j.get("location") or ""],
                        "url": "https://www.amazon.jobs" + j.get("job_path", ""), "posted": _ts(_amz_date(j.get("posted_date"))),
                        "desc": (j.get("basic_qualifications") or "") + " " + (j.get("preferred_qualifications") or "") + " " + (j.get("description") or "")})
    return out


def _amz_date(s):
    try:
        return datetime.strptime(s, "%B %d, %Y").replace(tzinfo=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


# ---------- company career portals (ATS) ----------
def greenhouse(p):
    data = fetch(f"https://boards-api.greenhouse.io/v1/boards/{p['id']}/jobs")
    return [{"source": "Greenhouse", "company": p["name"], "title": j.get("title"),
             "locations": [(j.get("location") or {}).get("name", "")], "url": j.get("absolute_url"),
             "posted": _ts(j.get("first_published") or j.get("updated_at")),
             "ref": {"ats": "greenhouse", "slug": p["id"], "id": str(j["id"])}} for j in data.get("jobs", [])]


def lever(p):
    data = fetch(f"https://api.lever.co/v0/postings/{p['id']}?mode=json", timeout=60)
    out = []
    for j in data:
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location", "")]
        desc = (j.get("descriptionPlain") or "") + " " + " ".join(
            (l.get("text", "") + " " + l.get("content", "")) for l in j.get("lists", [])) + " " + (j.get("additionalPlain") or "")
        out.append({"source": "Lever", "company": p["name"], "title": j.get("text"), "locations": locs,
                    "url": j.get("hostedUrl"), "posted": _ts(j.get("createdAt")), "desc": desc,
                    "terms": [cat.get("commitment") or ""]})
    return out


def ashby(p):
    data = fetch(f"https://api.ashbyhq.com/posting-api/job-board/{p['id']}", timeout=60)
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        if j.get("isRemote"):
            locs.append("Remote")
        out.append({"source": "Ashby", "company": p["name"], "title": j.get("title"), "locations": locs,
                    "url": j.get("jobUrl"), "posted": _ts(j.get("publishedAt")), "desc": j.get("descriptionPlain"),
                    "terms": [j.get("employmentType") or ""]})
    return out


def smartrecruiters(p):
    out, offset = [], 0
    while offset < 400:
        data = fetch(f"https://api.smartrecruiters.com/v1/companies/{p['id']}/postings?limit=100&offset={offset}")
        for j in data.get("content", []):
            l = j.get("location") or {}
            loc = ", ".join(x for x in (l.get("city"), l.get("region"), (l.get("country") or "").upper()) if x)
            if l.get("remote"):
                loc += " (Remote)"
            out.append({"source": "SmartRecruiters", "company": p["name"], "title": j.get("name"), "locations": [loc],
                        "url": f"https://jobs.smartrecruiters.com/{p['id']}/{j['id']}", "posted": _ts(j.get("releasedDate")),
                        "terms": [((j.get("typeOfEmployment") or {}).get("label") or "")],
                        "ref": {"ats": "smartrecruiters", "slug": p["id"], "id": j["id"]}})
        if len(data.get("content", [])) < 100:
            break
        offset += 100
    return out


WD_QUERIES = ("intern", "data")


def _wd_age(s):
    s = (s or "").lower()
    if "today" in s:
        return NOW
    if "yesterday" in s:
        return NOW - 86400
    m = re.search(r"(\d+)\+?\s*day", s)
    return NOW - int(m.group(1)) * 86400 if m else None


def workday(p):
    host, tenant, site = p["host"], p["tenant"], p["site"]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    out, seen = [], set()
    for q in WD_QUERIES:
        if blocked(api):
            raise HTTPFail(429, api)
        for offset in (0,):
            data = fetch(api, data={"limit": 20, "offset": offset, "searchText": q, "appliedFacets": {}})
            posts = data.get("jobPostings") or []
            for j in posts:
                path = j.get("externalPath")
                if not path or path in seen:
                    continue
                seen.add(path)
                out.append({"source": "Workday", "company": p["name"], "title": j.get("title"),
                            "locations": [j.get("locationsText") or ""], "url": f"https://{host}/{site}{path}",
                            "posted": _wd_age(j.get("postedOn")),
                            "ref": {"ats": "workday", "host": host, "tenant": tenant, "site": site, "path": path}})
            if len(posts) < 20 or (data.get("total") or 0) <= 20:
                break
    return out


PORTAL_READERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters,
                  "workday": workday}


# ---------- detail pages (description, for sponsorship + years of experience) ----------
def detail(ref):
    a = ref["ats"]
    if a == "greenhouse":
        j = fetch(f"https://boards-api.greenhouse.io/v1/boards/{ref['slug']}/jobs/{ref['id']}")
        return j.get("content", ""), [(j.get("location") or {}).get("name", "")]
    if a == "lever":
        j = fetch(f"https://api.lever.co/v0/postings/{ref['slug']}/{ref['id']}")
        return (j.get("descriptionPlain") or "") + " " + " ".join(
            l.get("content", "") for l in j.get("lists", [])) + " " + (j.get("additionalPlain") or ""), None
    if a == "workday":
        j = fetch(f"https://{ref['host']}/wday/cxs/{ref['tenant']}/{ref['site']}{ref['path']}")
        info = j.get("jobPostingInfo") or {}
        locs = [info.get("location", "")] + list(info.get("additionalLocations") or [])
        return info.get("jobDescription", ""), [l for l in locs if l]
    if a == "smartrecruiters":
        j = fetch(f"https://api.smartrecruiters.com/v1/companies/{ref['slug']}/postings/{ref['id']}")
        secs = (j.get("jobAd") or {}).get("sections") or {}
        return " ".join((v or {}).get("text", "") for v in secs.values()), None
    raise HTTPFail(0, "unknown ats")
