"""Step 1 of Find a Job: search employer job boards, score each posting, save to jobs.db for Step 2.

Run: python step1_search.py            (the panel's 1-job-search agent runs this)
     python step1_search.py --selftest

Hand-off: jobs.db uses the same `jobs` table Step 2 (A:\\resume-tailor) reads. Step 2 tailors every row
with score >= output.min_score in config.yaml and status 'new'. Scoring is plain rules, listed in the
`reason` column, tuned for an entry-level candidate who does not code yet.
"""
import hashlib, json, re, sqlite3, sys, time
import yaml
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE / "job-search-skill"
sys.path.insert(0, str(SKILL / "scripts"))
import scan_boards as sb  # live Greenhouse/Lever/Ashby fetchers and the location/years helpers

DB = HERE / "jobs.db"
sys.path.insert(0, str(HERE))
import liveness
SCHEMA = """CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
company TEXT NOT NULL, url TEXT NOT NULL, location TEXT, salary TEXT, description TEXT, tags TEXT, posted_at TEXT,
first_seen TEXT NOT NULL, score INTEGER, reason TEXT, scored_at TEXT, status TEXT NOT NULL DEFAULT 'new');
CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(score); CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);"""

AI_TITLE = re.compile(r"\b(AI|A\.I\.|GenAI|LLMs?|generative|machine learning|ML)\b", re.I)
CODER = re.compile(r"engineer|developer|scientist|architect|programmer", re.I)
LOTS_OF_YEARS = re.compile(r"\b(3|4|5|6|7|8|9|10|12|15)\+?\s*(?:or more\s+)?years", re.I)
ONSITE = re.compile(r"hybrid|in[- ]office|on[- ]site|\b\d days? (?:a|per) week (?:in|at|on)", re.I)
ENTRY_TEXT = re.compile(r"entry[- ]level|new grad|early[- ]career|0\s*(?:-|to)\s*[12] years", re.I)


NOT_FOR_THIS_CANDIDATE = re.compile(
    r"\bintern(ship)?\b|co-?op\b|fellow(ship)?|account (executive|manager|development)|\bsales\b|executive|counsel|"
    r"recruit|researcher|research (scientist|engineer|intern)|contributor|conversation specialist|data specialist|"
    r"audio evaluation|linguistic|translat|bilingual|tutor|CBRNE|cybersecurity|biolog|chemi|physic|\bmath|"
    r"expert|subject matter|\bSME\b|economist|legal|attorney|lawyer|physician|medical|clinical|nurse|pharma|insurance|"
    r"volunteer|unpaid|compliance|payroll|china|professor|phd|finance professional|accountant|"
    r"life sciences|domain|specialist, ai expert", re.I)
STUDENT_ONLY = re.compile(r"currently (enrolled|pursuing)|must be a student|current(ly)? (a )?(undergraduate|graduate|college) student|rising (junior|senior)|returning to (school|university)|students? only|enrolled in a (post-secondary|degree)", re.I)


AI_WORDS = re.compile(r"\b(AI|LLMs?|machine learning|generative AI|annotation|red[- ]team\w*)\b", re.I)


AI_ANY = re.compile(r"\b(AI|LLMs?|machine learning|generative AI|artificial intelligence)\b", re.I)


def ai_role(j):
    """AI in the title, or an entry-level title whose posting is mostly about AI work (4+ mentions)."""
    return bool(AI_TITLE.search(j["title"]) or (sb.ENTRY.search(j["title"]) and len(AI_WORDS.findall(j["text"])) >= 4))


def entry_stated(j):
    return bool(sb.ENTRY.search(j["title"]) or ENTRY_TEXT.search(j["text"]))


def entry_level(j):
    """Stated (junior/associate/new-grad title or entry-level wording), or inferred: an AI-titled, non-coding role
    that asks for no experience at all. The inferred ones are labelled in the reason."""
    return entry_stated(j) or bool(AI_TITLE.search(j["title"]) and not CODER.search(j["title"])
                                   and sb.min_years(j["text"]) == 0 and not LOTS_OF_YEARS.search(j["text"]))


def wanted(j):
    """Hard filter before scoring: roles this candidate cannot take, US/Georgia or fully-remote only."""
    loc = j["loc"]
    where_ok = sb.GA.search(loc) or sb.US.search(loc) or loc.strip().lower() in ("remote", "")
    return bool(where_ok and not NOT_FOR_THIS_CANDIDATE.search(j["title"]) and not STUDENT_ONLY.search(j["text"]))


def score(j, skipped=()):
    """(score 0-100, reason). Start at 50 and add or subtract for each rule that applies.
    skipped: (company, title, why) rows you rejected in review.yaml; they cost a small penalty."""
    t, text, loc = j["title"], j["text"], j["loc"]
    parts = []
    def add(n, why):
        parts.append((n, why))
    if sb.ENTRY.search(t) or ENTRY_TEXT.search(text):
        add(15, "entry-level wording")
    if not entry_stated(j):
        add(0, "ENTRY LEVEL NOT STATED (no experience asked)")
    if sb.min_years(text) == 0:
        add(10, "no minimum years found")
    if AI_TITLE.search(t):
        add(10, "AI in the title")
    if sb.GA.search(loc):
        add(10, "Georgia")
    elif sb.US.search(loc) or "remote" in loc.lower():
        add(10, "remote US")
    if j["pay"]:
        add(5, "pay listed")
    if CODER.search(t):
        add(-35, "engineer/developer title (needs coding)")
    if LOTS_OF_YEARS.search(text):
        add(-30, "text mentions 3+ years")
    if ONSITE.search(text) and not sb.GA.search(loc):
        add(-15, "hybrid or onsite wording")
    words = lambda x: {w for w in re.findall(r"[a-z]{4,}", x.lower()) if w not in STOP}
    for co, ti, why in skipped:
        if co == j.get("company"):
            add(-10, f"you skipped this company ({why[:30]})")
            break
    for co, ti, why in skipped:
        shared = words(ti) & words(t)
        if shared:
            add(-10, f"title like a job you skipped ({', '.join(sorted(shared))}: {why[:30]})")
            break
    s = max(0, min(100, 50 + sum(n for n, _ in parts)))
    return s, "; ".join(f"{n:+d} {w}" for n, w in parts) or "base only"


# Skills a posting can name. Canonical name -> pattern. "met" = in config my_skills, "missing" = named but not yours.
SKILL_VOCAB = {
    "python": r"\bpython\b", "sql": r"\bsql\b", "javascript": r"\bjavascript\b|\btypescript\b", "api": r"\bAPIs?\b",
    "prompt writing": r"prompt (engineering|writing|design)|\bprompting\b", "llm": r"\bLLMs?\b|large language model",
    "ai coding assistants": r"copilot|cursor|claude code|coding assistant", "ollama": r"\bollama\b|local (models?|llms?)",
    "data labeling": r"annotat|labell?ing|\bRLHF\b", "evaluation": r"model evaluation|\bevals?\b|red[- ]team",
    "customer service": r"customer (service|support|success)|zendesk", "excel": r"\bexcel\b|spreadsheets?",
    "word": r"\bmicrosoft word\b", "powerpoint": r"powerpoint|slide decks?", "premiere": r"premiere pro|video edit",
    "photoshop": r"photoshop|illustrator|adobe", "speech-to-text": r"speech[- ]to[- ]text|transcri|whisper|text[- ]to[- ]speech",
    "ffmpeg": r"\bffmpeg\b", "automation": r"\bautomat", "no-code tools": r"zapier|\bn8n\b|\bmake\.com\b|no[- ]code",
    "communication": r"communicat", "training": r"\btraining (new|staff|team)|onboarding", "content creation": r"content (creat|writ)|copywriting",
    "crm": r"salesforce|hubspot|\bCRM\b", "data analysis": r"data analy|\btableau\b|power bi|dashboards?",
    "sql databases": r"\bpostgres|mysql|\bdatabases?\b", "cloud": r"\baws\b|\bgcp\b|\bazure\b", "git": r"\bgit(hub)?\b",
}
STOP = {"remote", "united", "states", "junior", "associate", "specialist", "senior", "entry", "level", "with", "and", "for", "the"}


def skills_for(text, mine):
    """({'met': [...], 'missing': [...]}): skills the posting names, split by whether config my_skills has them."""
    named = [k for k, rx in SKILL_VOCAB.items() if re.search(r"\b(?:" + rx + ")", text, re.I)]  # starts on a word edge
    mine = {m.lower() for m in mine}
    return {"met": [k for k in named if k in mine], "missing": [k for k in named if k not in mine]}


def dupe_key(j):
    """Same company + same title once location/remote tags are stripped = the same job listed twice."""
    t = re.sub(r"\(.*?\)|\[.*?\]|[-,|].*(remote|united states|usa?)\b.*", "", j["title"], flags=re.I)
    return f'{j["company"]}|{re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()}'


def fresh(j, max_days):
    """False only when the posting has a date and it is older than max_days."""
    try:
        return (date.today() - date.fromisoformat(j["date"][:10])).days <= max_days
    except ValueError:
        return True


def selftest():
    good = dict(title="Junior AI and Automation Engineer", loc="Remote - United States", pay="",
                text="0-2 years of relevant experience. Personal projects count.")
    bad = dict(title="Forward Deployed AI Engineer", loc="US - Remote", pay="$250K",
               text="5+ years of experience building production systems.")
    assert score(good)[0] >= 60, score(good)
    assert score(bad)[0] < 60, score(bad)
    ok = dict(title="AI Evaluation Specialist", loc="Remote (USA)", pay="", text="")
    assert wanted(ok)
    for title, loc, text in [("Machine Learning Intern/Co-op (Winter 2027)", "United States; Remote", ""),
                             ("Strategic Account Executive - AI", "Remote, United States", ""),
                             ("AI Conversation Recording Contributor - Danish", "Aarhus; Odense; Remote", ""),
                             ("AI Specialist", "Remote, United States", "You must be currently enrolled in a degree program")]:
        assert not wanted(dict(title=title, loc=loc, pay="", text=text)), title
    assert score(good, [("x", "Junior Ops Specialist", "dull")])[0] == score(good)[0], "unrelated skip must not matter"
    assert score(good, [("x", "Automation Engineer", "dull")])[0] == score(good)[0] - 10, "shared title word costs 10"
    assert skills_for("Python, Excel and Zendesk", ["excel"]) == {"met": ["excel"], "missing": ["python", "customer service"]}
    a = dict(company="acme", title="AI Specialist (Remote)")
    b = dict(company="acme", title="AI Specialist - Remote, United States")
    assert dupe_key(a) == dupe_key(b), (dupe_key(a), dupe_key(b))
    assert fresh(dict(date="2000-01-01"), 21) is False and fresh(dict(date=""), 21) is True
    print("selftest ok")


WORKABLE_QUERIES = ["junior AI", "entry level AI", "AI associate", "AI operations", "AI specialist", "AI trainer",
                    "AI analyst", "AI support", "AI content", "prompt", "automation associate", "AI coordinator"]
WORKABLE_PLACES = ["&workplace=remote&location=United%20States", "&location=Georgia%2C%20United%20States"]


BLOCKED = []  # set when Workable answers 429 (too many requests)
BLOCK_FILE = HERE / "workable-block.json"  # remembers the ban across runs so we send nothing until it ends
CACHE = HERE / "workable-cache.json"


def fetch_workable(queries, pages=4):
    """Workable's public job search (many small employers, not on the boards above) -> the same job dicts as sb.fetch.
    The posting id rides in the url fragment so liveness.py can re-check it."""
    import urllib.error, urllib.parse, urllib.request

    def one(args):
        q, place = args
        out, tok = [], ""
        for _ in range(pages):
            url = f"https://jobs.workable.com/api/v1/jobs?query={urllib.parse.quote(q)}{place}" + (
                f"&pageToken={urllib.parse.quote(tok)}" if tok else "")
            if BLOCKED:
                break
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "job-board-reader"}), timeout=40) as r:
                    d = json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:  # Workable asked us to stop (it can mean a day): obey, never retry
                    BLOCK_FILE.write_text(json.dumps({"until": time.time() + int(e.headers.get("Retry-After") or 3600)}))
                    BLOCKED.append(e.headers.get("Retry-After", "?"))
                break
            except Exception:
                break
            for j in d.get("jobs", []):
                loc = j.get("location") or {}
                where = ", ".join(x for x in (loc.get("city"), loc.get("subregion"), loc.get("countryName")) if x)
                body = " ".join(j.get(k) or "" for k in ("description", "requirementsSection", "benefitsSection"))
                out.append(dict(title=j["title"], loc=where + ("; Remote" if j.get("workplace") == "remote" else ""),
                                url=f"{j['url']}#wid={j['id']}", text=sb.clean(body), date=(j.get("created") or "")[:10],
                                pay="", company=re.sub(r"[^a-z0-9]+", "-", ((j.get("company") or {}).get("title") or "unknown").lower()).strip("-")))
            tok = d.get("nextPageToken") or ""
            if not tok:
                break
        return out

    until = json.loads(BLOCK_FILE.read_text())["until"] if BLOCK_FILE.exists() else 0
    if time.time() < until:
        BLOCKED.append(str(int(until - time.time())))
        rows = []
    else:
        with ThreadPoolExecutor(2) as ex:
            rows = [j for r in ex.map(one, [(q, p) for q in queries for p in WORKABLE_PLACES]) for j in r]
        rows = list({j["url"]: j for j in rows}.values())
    if BLOCKED:
        old = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else []
        print(f"Workable said slow down (retry in {BLOCKED[0]} s): no requests sent; using {len(old)} saved postings", flush=True)
        return old
    if rows:
        CACHE.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def load_yaml(name):
    f = HERE / name
    return (yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else None) or {}


def main():
    cfg, review = load_yaml("config.yaml"), load_yaml("review.yaml")
    min_score = int((cfg.get("output") or {}).get("min_score", 70))
    blocked = {str(b).lower() for b in cfg.get("blocklist") or []}
    max_age = int(cfg.get("max_age_days", 21))
    my_skills = cfg.get("my_skills") or []

    slugs = list(dict.fromkeys((SKILL / "assets/slugs.txt").read_text().split()))
    with ThreadPoolExecutor(24) as ex:
        results = list(ex.map(sb.fetch, [(k, s) for s in slugs for k in sb.BOARDS]))
    jobs = [j for r in results for j in r]
    print(f"read {len(jobs)} live postings from {sum(1 for r in results if r)} employer boards", flush=True)
    wk = fetch_workable(cfg.get("workable_queries") or WORKABLE_QUERIES)
    print(f"read {len(wk)} postings from the Workable job search", flush=True)
    jobs += wk
    cand = [j for j in jobs if ai_role(j) and entry_level(j) and not sb.SENIOR.search(j["title"])
            and sb.location_ok(j["loc"]) and wanted(j) and sb.min_years(j["text"]) <= 2]
    n_cand = len(cand)
    cand = [j for j in cand if j["company"].lower() not in blocked]
    n_blocked, n_cand = n_cand - len(cand), len(cand)
    cand = [j for j in cand if fresh(j, max_age)]
    n_stale = n_cand - len(cand)

    now = datetime.now(timezone.utc).isoformat()
    db = sqlite3.connect(DB)
    db.executescript(SCHEMA)
    skipped = []  # jobs you rejected in review.yaml, with your reason
    for jid, why in (review.get("skip") or {}).items():
        r = db.execute("SELECT company, title FROM jobs WHERE id=?", (str(jid),)).fetchone()
        if r:
            skipped.append((r[0], r[1], str(why or "no reason")))

    scored = sorted(((*score(j, skipped), j) for j in cand), key=lambda x: (-x[0], x[2]["url"]))
    unique, keys = [], set()
    for s, why, j in scored:  # the same job listed twice (other location or board): keep the best-scored one
        if dupe_key(j) not in keys:
            keys.add(dupe_key(j))
            unique.append((s, why, j))
    n_dupes = len(scored) - len(unique)

    new, seen = 0, set()
    for s, why, j in unique:
        jid = hashlib.sha1(j["url"].encode()).hexdigest()[:16]
        tags = json.dumps(skills_for(j["title"] + " " + j["text"], my_skills))
        cur = db.execute("""INSERT OR IGNORE INTO jobs (id,source,title,company,url,location,salary,description,tags,
            posted_at,first_seen,score,reason,scored_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (jid, "employer-board", j["title"], j["company"], j["url"], j["loc"], j["pay"], j["text"], tags,
             j["date"], now, s, why, now))
        new += cur.rowcount
        seen.add(jid)
        if not cur.rowcount:  # seen before: refresh score and skills; a job that came back reopens
            db.execute("UPDATE jobs SET score=?, reason=?, tags=?, scored_at=?, status=CASE WHEN status='closed' THEN 'new' ELSE status END "
                       "WHERE id=?", (s, why, tags, now, jid))
    # Not listed this run (removed, blocked, stale, duplicate or filtered out): close it so Step 2 never tailors it.
    # shortcut: assumes every employer board answered; a board outage closes its jobs until the next good run.
    for (jid,) in db.execute("SELECT id FROM jobs WHERE status='new'").fetchall():
        if jid not in seen:
            db.execute("UPDATE jobs SET status='closed' WHERE id=?", (jid,))
    # Live check on the board's own API for every good match; dead ones are closed, unknown ones are kept and noted.
    n_dead, unsure = 0, set()
    for jid, url in db.execute("SELECT id, url FROM jobs WHERE score>=? AND status='new'", (min_score,)).fetchall():
        ok, why = liveness.is_live(url)
        if ok is False:
            db.execute("UPDATE jobs SET status='closed' WHERE id=?", (jid,))
            n_dead += 1
        elif ok is None:
            unsure.add(jid)
    db.commit()

    rows = db.execute("SELECT id,score,title,company,location,url,reason,tags,posted_at FROM jobs "
                      "WHERE score>=? AND status='new' ORDER BY score DESC", (min_score,)).fetchall()
    print(f"{n_cand + n_blocked} candidates: {n_blocked} blocklisted, {n_stale} older than {max_age} days, "
          f"{n_dupes} duplicates, {n_dead} no longer live; {new} new to jobs.db; "
          f"{len(rows)} good matches (score >= {min_score}) ready for step 2")
    for r in rows[:15]:
        print(f"  {r[1]:>3}  {r[2][:50]:<50} {r[3][:18]:<18} {r[4][:30]}")
    md = [f"# Matches for step 2 ({datetime.now().date()}): {len(rows)} jobs, score >= {min_score}", "",
          "To reject one, add its id and your reason under `skip:` in review.yaml. To allow step 3 to apply, add it to `approve:`.", ""]
    for n, r in enumerate(rows, 1):
        sk = json.loads(r[7] or "{}")
        md.append(f"{n}. **{r[2]}** at {r[3]} ({r[4][:80]}), score {r[1]}, posted {r[8][:10] or 'date unknown'}\n"
                  f"   id: {r[0]}\n   {r[5]}\n   {r[6]}\n"
                  f"   skills you have: {', '.join(sk.get('met') or []) or 'none named'}\n"
                  f"   skills missing: {', '.join(sk.get('missing') or []) or 'none named'}"
                  + ("\n   live check: could not confirm" if r[0] in unsure else ""))
    (HERE / "matches.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} matches to matches.md (step 2 reads these from jobs.db)")
    db.close()


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
