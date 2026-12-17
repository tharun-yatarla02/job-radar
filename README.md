# Job Radar

A job-search radar: internships, co-ops and new-grad roles in **Data Science / ML / AI**,
**Power Platform / Business Analysis**, **Data Analytics / BI** and **Data Engineering**, collected every 6 hours
from company career portals and public job lists, scored against a skills profile, and shown on a website.

## What runs where

| Piece | What it does |
| --- | --- |
| `scripts/discover.py` | Finds career portals to watch: mines every job link in the SimplifyJobs lists for Workday / Greenhouse / Lever / Ashby / SmartRecruiters boards (~3,800 companies), adds `config/companies.json`, and probes every hiring Y Combinator company for a public board. Weekly. |
| `scripts/fetch.py` | Reads all sources, keeps US roles that fit, drops senior titles and 3+ years asks, reads descriptions for visa-sponsorship language, de-duplicates, scores 0–100, writes `docs/data/*.json` and `data/digest.md`. Every 6 hours. |
| `docs/` | The website (GitHub Pages): Today's shortlist, All jobs with filters, Tracker, Where to look (with one-click LinkedIn / Indeed / Glassdoor / Dice / ZipRecruiter / Handshake searches), Companies, Status. |
| `.github/workflows/radar.yml` | Runs the above on a schedule, commits the data, opens a daily digest issue. |
| `config/profile.json` | Job families, level words, excluded titles, skill weights, locations. Edit to change what counts as a match. |
| `config/sources.json` | The full list of places to look and the one-click search terms. |

**Automated sources:** company career portals (Workday, Greenhouse, Lever, Ashby, SmartRecruiters), SimplifyJobs
Summer 2027 internships + new-grad lists, Y Combinator company boards, Hacker News "Who is hiring?", Remotive,
Remote OK, Amazon Jobs.
**Link-only sources** (their terms forbid robots): LinkedIn, Indeed, Glassdoor, ZipRecruiter, Dice, Handshake,
Wellfound, Work at a Startup — the site builds "last 24 hours" searches for them.

## Run it locally

```bash
python3 scripts/discover.py --no-yc   # add --no-yc to skip the slower YC probe
python3 scripts/fetch.py --quick      # quick: aggregators + priority portals only
python3 -m http.server -d docs 8000   # then open http://localhost:8000
```

No packages needed (Python 3.10+ standard library).

## Score (0–100)

Family fit (up to 26) + profile skills found in the posting (up to 30) + level (intern / new grad)
+ location (Houston +12, Texas or remote +6) + freshness (up to 10) + "will sponsor" (+6) − "no sponsorship" (−14)
− "citizens / clearance only" (−25) − 2+ years asked (−6) + Master's listed (+3).

Sponsorship flags come from the posting text and can be wrong. Always read the posting.

## Private files

`Resumes/`, `applications/` and `private/` are git-ignored: resumes and anything personal stay on the local machine and are never pushed. No secrets or `.env` files are needed or stored.
