"""Scan public Greenhouse, Lever and Ashby job-board APIs for entry-level roles.
Usage: python scan_boards.py OUT.json --titles REGEX [--max-years 1] [--require-entry] [--extra-slugs a,b,c]
Results are live postings from the employer's own board. Needs only the standard library.
Known limits: only boards listed in ../assets/slugs.txt (plus --extra-slugs); no Workday or custom career sites.
"""
import argparse, html, json, re, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BOARDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
}

def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()

def fetch(args):
    kind, slug = args
    try:
        req = urllib.request.Request(BOARDS[kind].format(slug), headers={"User-Agent": "job-board-reader"})
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.load(r)
    except Exception:
        return []
    out = []
    for j in (data if kind == "lever" else data.get("jobs", [])):
        if kind == "greenhouse":
            row = (j["title"], j.get("location", {}).get("name", ""), j["absolute_url"],
                   clean(j.get("content")), j.get("first_published") or j.get("updated_at", ""), "")
        elif kind == "ashby":
            if not j.get("isListed", True):
                continue
            locs = [j.get("location", "")] + [x.get("location", "") for x in j.get("secondaryLocations", [])]
            if j.get("workplaceType") == "Remote":
                locs.append("Remote")
            row = (j["title"], "; ".join(locs), j["jobUrl"], clean(j.get("descriptionHtml")),
                   j.get("publishedAt", ""), (j.get("compensation") or {}).get("compensationTierSummary") or "")
        else:
            cats = j.get("categories", {})
            body = " ".join([j.get("description", "")] + [l.get("text", "") + " " + l.get("content", "") for l in j.get("lists", [])] + [j.get("additional", "")])
            loc = "; ".join(cats.get("allLocations") or [cats.get("location", "")])
            if j.get("workplaceType") == "remote":
                loc += "; Remote"
            import datetime
            row = (j["text"], loc, j["hostedUrl"], clean(body),
                   datetime.date.fromtimestamp(j.get("createdAt", 0) / 1000).isoformat(), "")
        out.append(dict(zip(("title", "loc", "url", "text", "date", "pay"), row), company=slug))
    return out

SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|manager|director|head|vp|vice president|architect|founding|chief|president|iii|iv|mid)\b", re.I)
ENTRY = re.compile(r"\b(junior|jr\.?|entry[- ]level|new grad(uate)?|early[- ]career|associate|apprentice(ship)?|trainee|university grad|intern(ship)?|residen(t|cy)|fellow(ship)?|graduate|I)\b", re.I)
AI = re.compile(r"\b(AI|A\.I\.|ML|LLMs?|GenAI|machine learning|artificial intelligence|generative|prompt|agents?|automation|data annotat\w*|model)\b", re.I)
GA = re.compile(r"atlanta|alpharetta|, GA\b|georgia(?!.*tbilisi)", re.I)
US = re.compile(r"united states|\bUSA?\b|\bU\.S\.|north america|americas", re.I)
FOREIGN = re.compile(r"canada|india|europe|emea|apac|latam|united kingdom|\bUK\b|london|germany|france|brazil|mexico|poland|ireland|japan|korea|singapore|australia|philippines|spain|netherlands|israel", re.I)

def min_years(text):
    """Largest 'N years ... experience' minimum stated; 0 if none."""
    found = re.findall(r"(\d{1,2})\s*(?:\+|(?:-|–|—|to)\s*\d{1,2}\s*\+?)?\s*(?:or more\s+)?years?[^.;]{0,80}?experience", text, re.I)
    return max((int(n) for n in found if int(n) <= 15), default=0)

def location_ok(loc):
    if GA.search(loc):
        return True
    if "remote" in loc.lower():
        parts = [p for p in loc.split(";") if p.strip()]
        return bool(US.search(loc)) or all(p.strip().lower() == "remote" for p in parts) or not FOREIGN.search(loc)
    return False

assert min_years("0-2 years of relevant experience") == 0
assert min_years("5+ years of software experience. 2 years of ML experience") == 5
assert location_ok("Atlanta, GA") and location_ok("Remote - United States") and not location_ok("Remote - India")


def main():
    ap=argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("--titles",required=True,help="regex matched against the job title")
    ap.add_argument("--max-years",type=int,default=1); ap.add_argument("--require-entry",action="store_true",help="title or text must say junior/entry/new grad/associate")
    ap.add_argument("--extra-slugs",default=""); a=ap.parse_args()
    slugs=Path(__file__).with_name("..").resolve().joinpath("assets/slugs.txt").read_text().split()+[x for x in a.extra_slugs.split(",") if x]
    slugs=list(dict.fromkeys(slugs)); want=re.compile(a.titles,re.I)
    with ThreadPoolExecutor(24) as ex: results=list(ex.map(fetch,[(k,s) for s in slugs for k in BOARDS]))
    jobs=[j for r in results for j in r]; print("boards found:",sum(1 for r in results if r),"jobs:",len(jobs),file=sys.stderr)
    keep=[]
    for j in jobs:
        t=j["title"]
        if SENIOR.search(t) or not want.search(t) or not location_ok(j["loc"]): continue
        yrs=min_years(j["text"])
        entry=bool(ENTRY.search(t) or re.search(r"entry[- ]level|new grad|early[- ]career|0\s*(-|to)\s*[12] years",j["text"],re.I))
        if yrs>a.max_years or (a.require_entry and not entry): continue
        j.update(years=yrs,entry=entry); keep.append(j)
    keep=list({j["url"]:j for j in keep}.values())
    json.dump(keep,open(a.out,"w",encoding="utf-8"))
    for i,j in enumerate(keep): print(f'{i}|{j["company"]}|{j["title"]}|{j["loc"][:70]}|yrs={j["years"]}|{"E" if j["entry"] else ""}|{j["date"][:10]}|{j["pay"][:30]}')
if __name__=="__main__": main()
