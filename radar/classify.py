"""Decide whether a posting fits the profile in config/profile.json, and score it."""
import html
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE = json.loads((ROOT / "config" / "profile.json").read_text())


def _rx(words):
    return re.compile("|".join(f"(?:{w})" for w in words), re.I)


FAMILY_RX = {k: _rx(v["title"]) for k, v in PROFILE["families"].items()}
FAMILY_ORDER = ["power_platform", "data_eng", "ds_ml_ai", "analyst_bi", "software_ai"]
INTERN_RX = _rx(PROFILE["levels"]["intern"])
NEWGRAD_RX = _rx(PROFILE["levels"]["new_grad"])
EXCLUDE_RX = _rx(PROFILE["exclude_title"])
SKILLS = PROFILE["skills"]
SKILL_RX = {s: re.compile(r"(?<![a-z])" + re.escape(s.strip()) + r"(?![a-z])", re.I) for s in SKILLS}
HOME_RX = _rx([re.escape(x) for x in PROFILE["location"]["home"]])
STATE_RX = _rx([re.escape(x) for x in PROFILE["location"]["state"]])
REMOTE_RX = _rx(PROFILE["location"]["remote"])

US_STATES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|"
             "Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
             "Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|"
             "North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|"
             "South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|"
             "District of Columbia")
US_ABBR = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|"
           "NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
US_RX = re.compile(rf"\b(?:{US_STATES})\b|(?:,|-)\s*(?:{US_ABBR})\b|\b(?:{US_ABBR})\s*(?:,|$)|United States|\bUSA\b|\bU\.S\.?\b|\bUS\b|"
                   r"New York City|\bNYC\b|San Francisco|Seattle|Boston|Chicago|Atlanta|Bay Area|Silicon Valley|Americas", re.I)
FOREIGN_RX = re.compile(r"Canada|Toronto|Vancouver|Montr[eé]al|Ottawa|Ontario|Quebec|British Columbia|\bIndia\b|Bangalore|Bengaluru|"
                        r"Hyderabad|Pune|Mumbai|Chennai|Gurgaon|Gurugram|Noida|Delhi|London|United Kingdom|\bUK\b|England|"
                        r"Scotland|\bIreland\b|Dublin|Germany|Berlin|Munich|M[üu]nchen|France|Paris|Netherlands|Amsterdam|Spain|"
                        r"Madrid|Barcelona|Portugal|Lisbon|Italy|Milan|Poland|Warsaw|Krak[oó]w|Wroc|Switzerland|Z[üu]rich|"
                        r"Sweden|Stockholm|Denmark|Copenhagen|Norway|Finland|Austria|Vienna|Belgium|Czech|Prague|Romania|"
                        r"Hungary|Israel|Tel Aviv|Singapore|Australia|Sydney|Melbourne|New Zealand|Japan|Tokyo|China|"
                        r"Beijing|Shanghai|Shenzhen|Hong Kong|Taiwan|Taipei|Korea|Seoul|Philippines|Manila|Vietnam|"
                        r"Malaysia|Indonesia|Thailand|Mexico|Brazil|S[ãa]o Paulo|Argentina|Colombia|Chile|Costa Rica|"
                        r"\bEMEA\b|\bAPAC\b|\bLATAM\b|Europe|UAE|Dubai|Saudi|Qatar|Egypt|Nigeria|Kenya|South Africa", re.I)

SPONS_NO = re.compile(
    r"(?:not|unable to|cannot|can ?not|won'?t|will not|do(?:es)? not|are not able to|is not able to)\s+(?:be\s+)?(?:able to\s+)?"
    r"(?:provide|offer|sponsor|support|consider)\w*\s+(?:[\w/-]+\s+){0,6}?(?:sponsor|visa|h-?1b|work authori)"
    r"|without (?:the )?(?:need for |requiring )?(?:current or future |now or in the future |future )?(?:employer |visa |immigration )?sponsorship"
    r"|(?:sponsorship|visa sponsorship)\s+(?:is|will)\s+not\s+(?:be\s+)?(?:available|provided|offered|considered)"
    r"|no (?:visa |immigration )?sponsorship|not eligible for (?:visa )?sponsorship"
    r"|(?:not|nor) (?:now or in the future )?require (?:visa |employment visa |immigration )?sponsorship"
    r"|(?:cpt|opt|stem opt|f-?1)\b[^.]{0,60}\bnot (?:eligible|accepted|considered)", re.I)
SPONS_CITIZEN = re.compile(r"(?:u\.?s\.?|united states) citizenship (?:is )?required|must be (?:a )?(?:u\.?s\.?|united states) citizen"
                           r"|security clearance|clearance (?:is )?required|(?:secret|ts/sci|top secret) clearance|\bitar\b|"
                           r"only (?:u\.?s\.? )?citizens", re.I)
SPONS_YES = re.compile(r"(?:will|can|do|does|able to|happy to|we)\s+(?:\w+\s+){0,3}sponsor|visa sponsorship (?:is )?(?:available|offered|provided)"
                       r"|sponsorship (?:is )?available|h-?1b sponsorship|offers? (?:visa )?sponsorship|open to (?:cpt|opt)"
                       r"|cpt/opt|(?:cpt|opt) (?:students|candidates) (?:are )?(?:welcome|encouraged|eligible)", re.I)
YOE_RX = re.compile(r"(\d{1,2})\s*\+?\s*(?:-|–|to)?\s*(?:\d{1,2})?\s*\+?\s*years?(?:'|’)?\s*(?:of\s+)?(?:[\w/&,-]+\s+){0,4}?experience", re.I)
TAG_RX = re.compile(r"<[^>]+>")


def clean_text(s):
    if not s:
        return ""
    s = html.unescape(html.unescape(s))
    s = TAG_RX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def family(title, desc=""):
    t = title or ""
    hits = [k for k in FAMILY_ORDER if FAMILY_RX[k].search(t)]
    if not hits:
        return None
    if hits[0] == "software_ai":
        # Generic SWE only counts when the title or text leans to data, AI, Python or cloud.
        if not re.search(r"\b(ai|ml|data|python|backend|back-end|cloud|platform|llm|machine learning|full[- ]stack)\b",
                         t + " " + (desc or "")[:3000], re.I):
            return None
    return hits[0]


def level(title, extra=""):
    t = title or ""
    if EXCLUDE_RX.search(t):
        return None
    if INTERN_RX.search(t) or INTERN_RX.search(extra or ""):
        return "intern"
    if NEWGRAD_RX.search(t) or NEWGRAD_RX.search(extra or ""):
        return "new_grad"
    return "open"  # no level in title: kept only if the text does not ask for 3+ years


def min_years(desc):
    vals = []
    for m in YOE_RX.finditer(desc or ""):
        try:
            v = int(m.group(1))
        except ValueError:
            continue
        if 0 < v < 25:
            vals.append(v)
    return min(vals) if vals else None


ISO_NON_US = set("""AD AE AF AG AL AM AO AR AT AU AZ BA BB BD BE BF BG BH BJ BN BO BR BS BT BW BY BZ CA CD CF CG CH CI CL CM CN
CO CR CU CV CY CZ DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ FR GA GB GD GE GH GM GN GQ GR GT GW GY HK HN HR HT HU ID IE IL IN
IQ IR IS IT JM JO JP KE KG KH KM KN KR KW KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MG MK ML MM MN MO MR MT MU MV MW MX
MY MZ NA NE NG NI NL NO NP NZ OM PA PE PG PH PK PL PT PY QA RO RS RU RW SA SC SD SE SG SI SK SL SN SO SR SV SY SZ TD TG TH TJ
TL TM TN TO TR TT TW TZ UA UG UY UZ VE VN YE ZA ZM ZW UK""".split())
FOREIGN_RX2 = re.compile(r"Brussels|Istanbul|T[üu]rkiye|Turkey|Ia[sș]i|Bucharest|Cluj|Athens|Lyon|Toulouse|Hamburg|K[öo]ln|Cologne|"
                         r"Frankfurt|Stuttgart|D[üu]sseldorf|Rotterdam|Eindhoven|Edinburgh|Manchester|Cambridge, UK|Belfast|Cork|"
                         r"Galway|Lisboa|Porto|Valencia|Gothenburg|Oslo|Helsinki|Tallinn|Riga|Vilnius|Kyiv|Ukraine|Bratislava|"
                         r"Budapest|Sofia|Zagreb|Belgrade|Ljubljana|Nordrhein|Bayern|Niedersachsen|Provence|\bIDF\b|"
                         r"[ÎI]le-de-France|Karnataka|Telangana|Maharashtra|Tamil Nadu|Haryana|Kerala|Gujarat|Ahmedabad|Kolkata|"
                         r"Kochi|Jaipur|Lahore|Karachi|Dhaka|Cairo|Lagos|Nairobi|Johannesburg|Cape Town|Riyadh|Jeddah|Dammam|"
                         r"Doha|Abu Dhabi|Kuala Lumpur|Petaling|Jakarta|Bangkok|Ho Chi Minh|Hanoi|Cebu|Guadalajara|Monterrey|"
                         r"Bogot[aá]|Medell[ií]n|Lima|Santiago|Buenos Aires|Montevideo|Calgary|Edmonton|Waterloo|Winnipeg|Halifax|"
                         r"\bQC\b|\bON, CA\b|\bBC, CA\b|Osaka|Kyoto|Busan|Hsinchu|Shenzhen|Hangzhou|Chengdu|Wuhan|Perth|"
                         r"Brisbane|Adelaide|Auckland|Wellington", re.I)


US_ABBR_SET = set(US_ABBR.split("|"))


def _loc_kind(l):
    """'us', 'foreign' or '' (unknown) for one location string."""
    t = l.strip()
    if not t:
        return ""
    parts = [p.strip() for p in re.split(r",", t) if p.strip()]
    last = re.sub(r"[^A-Za-z]", "", parts[-1]).upper() if parts else ""
    # "City, Region, CC" -> the last part is a country code
    if len(parts) >= 3 and len(last) == 2:
        return "us" if last == "US" else ("foreign" if last in ISO_NON_US else "")
    if re.search(r"United States|\bUSA\b|\bU\.S\.?\b|\bUS\b", t):
        return "us"
    # "City, ST" with a US state code wins over foreign city names (Paris, TX; Athens, GA)
    if len(parts) == 2 and last in US_ABBR_SET and not re.search(r"Ottawa|Toronto|Montr|Vancouver", t):
        return "us"
    if FOREIGN_RX.search(t) or FOREIGN_RX2.search(t):
        return "foreign"
    if US_RX.search(t) or HOME_RX.search(t):
        return "us"
    return ""


def is_us(locs):
    kinds = [_loc_kind(l) for l in locs if l]
    if not kinds:
        return True
    if "us" in kinds:
        return True
    return "foreign" not in kinds  # only unknown strings ("2 Locations", "Remote", "HQ") -> keep


def sponsorship(desc, hint=""):
    h = (hint or "").lower()
    if "citizenship" in h:
        return "citizen"
    if "does not offer" in h:
        return "no"
    if "offers sponsorship" in h:
        return "yes"
    d = desc or ""
    if SPONS_CITIZEN.search(d):
        return "citizen"
    if SPONS_NO.search(d):
        return "no"
    if SPONS_YES.search(d):
        return "yes"
    return ""


def skills_in(text):
    return [s.strip() for s, rx in SKILL_RX.items() if rx.search(text)]


def score(job):
    """0-100. Family fit + skills overlap + level + location + freshness + sponsorship."""
    s = {"power_platform": 26, "ds_ml_ai": 26, "analyst_bi": 24, "data_eng": 22, "software_ai": 14}.get(job["fam"], 0)
    sk = job.get("skills", [])
    s += min(30, sum(SKILLS.get(x, SKILLS.get(x + " ", 2)) for x in sk))
    s += {"intern": 12, "new_grad": 14, "open": 4}.get(job["lvl"], 0)
    loc = " ".join(job.get("loc", []))
    if HOME_RX.search(loc):
        s += 12
    elif STATE_RX.search(loc):
        s += 6
    elif REMOTE_RX.search(loc):
        s += 6
    age = (time.time() - (job.get("posted") or job.get("seen") or time.time())) / 86400
    s += max(0, 10 - int(age // 2))
    s += {"yes": 6, "no": -14, "citizen": -25}.get(job.get("spons", ""), 0)
    if job.get("yoe") and job["yoe"] >= 2:
        s -= 6
    if "Master's" in (job.get("degrees") or []):
        s += 3
    return max(0, min(100, s))


def evaluate(raw):
    """raw -> compact job dict, or None if it does not fit."""
    title = clean_text(raw.get("title"))
    desc = clean_text(raw.get("desc", ""))
    fam = family(title, desc)
    if not fam:
        return None
    lvl = level(title, " ".join(raw.get("terms") or []))
    if not lvl:
        return None
    locs = [clean_text(l) for l in (raw.get("locations") or []) if l]
    if not is_us(locs):
        return None
    yoe = min_years(desc)
    if lvl == "open" and (yoe is None and not desc):
        lvl = "open"
    if lvl == "open" and yoe is not None and yoe >= 3:
        return None
    if lvl == "new_grad" and yoe is not None and yoe >= 4:
        return None
    return {
        "c": clean_text(raw.get("company")),
        "t": title,
        "loc": locs[:6],
        "url": raw.get("url"),
        "src": [raw["source"]],
        "fam": fam,
        "lvl": lvl,
        "posted": raw.get("posted"),
        "spons": sponsorship(desc, raw.get("sponsorship_hint")),
        "yoe": yoe,
        "skills": skills_in(title + " " + desc),
        "degrees": raw.get("degrees"),
        "terms": raw.get("terms"),
        "has_desc": bool(desc),
        "_ref": raw.get("ref"),
    }
