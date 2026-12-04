"""One-off wide scan: the best N AI-related jobs by score, with a tier for how well each fits "entry level".
Does NOT touch jobs.db or the strict step 1 results. Writes wide.json for the artifact page.

    python wide_list.py 50
"""
import json, sys
from datetime import datetime

import step1_search as m

sb = m.sb


EXTRA_QUERIES = ["AI data annotator", "AI quality", "AI customer support", "AI community", "AI project coordinator",
                 "AI research assistant", "AI customer success", "junior prompt engineer", "AI product associate",
                 "AI content writer", "AI video", "AI marketing associate", "generative AI associate", "AI intern graduate",
                 "AI virtual assistant", "AI workflow", "no code automation", "AI onboarding", "AI sales development"]


def tier(j):
    if not m.ai_role(j):
        return "D", "Entry level, but the job itself is not AI work"
    if m.entry_stated(j):
        return "A", "Entry level stated"
    if m.entry_level(j):
        return "B", "Entry level not stated (no experience asked)"
    return "C", "Looser fit: asks 1 to 2 years or has no entry wording"


def main(n):
    cfg = m.load_yaml("config.yaml")
    max_age = int(sys.argv[2]) if len(sys.argv) > 2 else int(cfg.get("max_age_days", 180))
    my = cfg.get("my_skills") or []
    from concurrent.futures import ThreadPoolExecutor
    slugs = list(dict.fromkeys((m.SKILL / "assets/slugs.txt").read_text().split()))
    with ThreadPoolExecutor(24) as ex:
        results = list(ex.map(sb.fetch, [(k, s) for s in slugs for k in sb.BOARDS]))
    jobs = [j for r in results for j in r] + m.fetch_workable((cfg.get("workable_queries") or m.WORKABLE_QUERIES) + EXTRA_QUERIES, pages=6)
    cand = [j for j in jobs if m.ai_role(j) and not sb.SENIOR.search(j["title"]) and sb.location_ok(j["loc"])
            and m.wanted(j) and sb.min_years(j["text"]) <= 2 and m.fresh(j, max_age)
            and not m.LOTS_OF_YEARS.search(j["text"])]
    seen_urls = {j["url"] for j in cand}  # tier D: entry level is stated and the posting mentions AI, but the job is not an AI role
    cand += [j for j in jobs if j["url"] not in seen_urls and m.entry_stated(j) and m.AI_ANY.search(j["text"])
             and not sb.SENIOR.search(j["title"]) and sb.location_ok(j["loc"]) and m.wanted(j)
             and sb.min_years(j["text"]) <= 2 and m.fresh(j, max_age)]
    rows, keys = [], set()
    for s, why, j in sorted(((*m.score(j), j) for j in cand), key=lambda x: (-x[0], x[2]["url"])):
        if m.dupe_key(j) in keys:
            continue
        keys.add(m.dupe_key(j))
        t, tl = tier(j)
        sk = m.skills_for(j["title"] + " " + j["text"], my)
        rows.append(dict(score=s, tier=t, tier_label=tl, title=j["title"], company=j["company"], location=j["loc"][:90],
                         url=j["url"].split("#")[0], posted=j["date"], pay=j["pay"], why=why, met=sk["met"], missing=sk["missing"],
                         coder=bool(m.CODER.search(j["title"])), remote="remote" in j["loc"].lower()))
    # best tier first, then score: A and B are real entry-level; C only fills the list
    rows.sort(key=lambda r: ("ABCD".index(r["tier"]), -r["score"]))
    out = rows[:n]
    json.dump(dict(made=datetime.now().isoformat(timespec="minutes"), found=len(rows), jobs=out), open("wide.json", "w"), indent=1)
    from collections import Counter
    print(f"{len(rows)} jobs qualify; wrote the top {len(out)} to wide.json;", dict(Counter(r["tier"] for r in out)))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 50)
