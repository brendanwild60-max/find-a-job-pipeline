#!/usr/bin/env python3
"""Step 3 of Find a Job: apply to jobs YOU approved, from the packages step 2 made. No AI is used here.

    python apply.py list                 packages ready, approved or not, and what would stop each
    python apply.py approve ID [ID ...]  approve a batch (adds lines to A:\\job-search\\review.yaml)
    python apply.py cancel ID [ID ...]   take ids back out before a run
    python apply.py run                  fill approved jobs; sends only if config.yaml says submit: true
    python apply.py status               what happened today and how much of the daily limit is used

Rules, enforced in code: nothing is sent for a job that is not approved (review.yaml is re-read right before
each click); at most `daily_limit` sends per day; the job must still be live on the employer's board;
CAPTCHAs, passwords, account creation, consent boxes and any required field no rule can fill hand the job back
to you. Step 1 and step 2 files are only read, never written.
"""
import json, re, sys
from datetime import date, datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
CFG = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8"))
STEP1, STEP2 = Path(CFG["step1_dir"]), Path(CFG["step2_dir"])
sys.path.insert(0, str(STEP1))
import liveness  # noqa: E402
import fill  # noqa: E402

RUN, SENT = HERE / "run", HERE / "sent"
LOG = SENT / "log.jsonl"
REVIEW = STEP1 / "review.yaml"
PLATFORMS = ("boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com")


def say(msg):
    print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)


def approved_ids() -> list[str]:
    """Re-read from disk every time: removing an id from review.yaml cancels it, even mid-run."""
    data = yaml.safe_load(REVIEW.read_text(encoding="utf-8")) if REVIEW.exists() else None
    return [str(x) for x in (data or {}).get("approve") or []]


def log_rows() -> list[dict]:
    return [json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip()] if LOG.exists() else []


def record(job, result, reason="", **extra):
    SENT.mkdir(exist_ok=True)
    row = {"ts": datetime.now().isoformat(timespec="seconds"), "id": job["id"], "company": job["company"],
           "title": job["title"], "url": job["url"], "result": result, "reason": reason, **extra}
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


def sent_today() -> int:
    t = date.today().isoformat()  # unconfirmed counts: it may have gone through
    return sum(r["result"] in ("submitted", "unconfirmed") and r["ts"].startswith(t) for r in log_rows())


def packages() -> list[dict]:
    """Step 2's finished packages (read-only)."""
    st = STEP2 / "run" / "state.json"
    state = json.loads(st.read_text(encoding="utf-8")) if st.exists() else {}
    out = []
    for jid, s in state.items():
        if s.get("status") == "ready_for_review" and s.get("dir"):
            summ = json.loads((Path(s["dir"]) / "summary.json").read_text(encoding="utf-8"))
            out.append({"id": jid, "title": s["title"], "company": s["company"], "url": summ["url"], "dir": Path(s["dir"]),
                        "needs_input": summ.get("needs_input", ["package predates the needs-input check: re-run step 2 for it"])})
    return out


def static_stop(job) -> str:
    """Reasons that need no network."""
    if job["id"] in {r["id"] for r in log_rows() if r["result"] in ("submitted", "unconfirmed")}:
        return "already sent"
    if not any(p in job["url"] for p in PLATFORMS):
        return "not a Greenhouse, Lever or Ashby form: apply by hand"
    if job["needs_input"]:
        return "step 2 flagged questions it could not answer: " + "; ".join(job["needs_input"])[:200]
    return ""


def gate(job, live=liveness.is_live) -> str:
    """Reason this job must come back to you, or '' when it may be filled."""
    why = static_stop(job)
    if why:
        return why
    ok, how = live(job["url"])
    return "" if ok is True else f"could not confirm the posting is still live ({how})"


def cmd_list():
    ok = set(approved_ids())
    for p in packages():
        print(f"{p['id']}  {'APPROVED' if p['id'] in ok else 'pending '}  {p['title']} @ {p['company']}")
        if static_stop(p):
            print(f"      would be handed back: {static_stop(p)}")
    print(f"sent today: {sent_today()}/{CFG['daily_limit']}")


def edit_review(ids, add: bool):
    lines = REVIEW.read_text(encoding="utf-8").splitlines()
    pk = {p["id"]: p for p in packages()}
    i = next((k for k, l in enumerate(lines) if l.startswith("approve:")), None)
    if i is None:
        lines += ["approve:"]
        i = len(lines) - 1
    lines[i] = "approve:"
    for jid in ids:
        lines = [l for l in lines if not re.match(rf"\s*-\s*{re.escape(jid)}\b", l)]
        if add:
            if jid not in pk:
                sys.exit(f"{jid} is not a package step 2 has finished")
            lines.insert(lines.index("approve:") + 1, f"  - {jid}  # {pk[jid]['title']} @ {pk[jid]['company']}")
    REVIEW.write_text("\n".join(lines) + "\n", encoding="utf-8")


def process(job, br, submit: bool):
    """Fill one job. Returns the log row."""
    pdir = job["dir"]
    profile = yaml.safe_load((STEP2 / "data" / "profile.yaml").read_text(encoding="utf-8")) or {}
    answers = fill.answers_from((pdir / "answers.md").read_text(encoding="utf-8"))
    br.open(job["url"])
    stops = br.blockers()
    plan, back = fill.plan_fields(br.fields(), profile, answers, str(pdir / "resume.pdf"), str(pdir / "cover_letter.pdf"))
    stops += back
    if stops:
        return record(job, "handed_back", "; ".join(stops)[:600])
    br.fill(plan)
    out = SENT / f"{job['id']}_{date.today()}"
    out.mkdir(parents=True, exist_ok=True)
    br.screenshot(out / "before.png")
    (out / "fields.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")  # exactly what was typed or uploaded
    if not submit:
        return record(job, "dry_run", "filled and stopped before Submit", dir=str(out))
    if job["id"] not in approved_ids():  # cancelled while this run was working
        return record(job, "cancelled", "removed from review.yaml before Submit", dir=str(out))
    if sent_today() >= CFG["daily_limit"]:
        return record(job, "handed_back", "daily limit reached", dir=str(out))
    confirmed = br.submit()
    br.screenshot(out / "after.png")
    return record(job, "submitted" if confirmed else "unconfirmed",
                  "" if confirmed else "no confirmation page seen: check by hand before resending", dir=str(out))


def cmd_run(make_browser=None):
    submit = bool(CFG.get("submit"))
    say(f"mode: {'SUBMIT' if submit else 'dry run (fills the form, stops before Submit)'}; "
        f"sent today {sent_today()}/{CFG['daily_limit']}")
    ok = approved_ids()
    todo = [p for p in packages() if p["id"] in ok]
    if not todo:
        say("nothing approved: no job is in review.yaml `approve:` (use `apply.py approve ID`). Nothing was done.")
        return write_status()
    br = None
    try:
        for job in todo:
            if submit and sent_today() >= CFG["daily_limit"]:
                say(f"daily limit of {CFG['daily_limit']} reached; the rest wait for tomorrow")
                break
            why = gate(job)
            if why:
                record(job, "handed_back", why)
                say(f"HAND BACK  {job['title']} @ {job['company']}: {why}")
                continue
            try:
                br = br or (make_browser or (lambda: fill.Browser(bool(CFG.get("headless"))))) ()
            except ImportError:
                sys.exit("Playwright is not installed: pip install playwright && playwright install chromium")
            try:
                row = process(job, br, submit)
            except Exception as e:  # one bad page never ends the batch
                row = record(job, "handed_back", f"error while filling: {type(e).__name__}: {e}"[:300])
            say(f"{row['result'].upper():<11}{job['title']} @ {job['company']}  {row['reason']}")
    finally:
        if br:
            br.close()
        write_status()


def write_status():
    """run/status.json for the agent panel: real counts from sent/log.jsonl only."""
    t, rows = date.today().isoformat(), log_rows()
    RUN.mkdir(exist_ok=True)
    (RUN / "status.json").write_text(json.dumps({
        "agent": "apply", "pipeline_step": 3, "fed_by": "resume-tailor", "mode": "submit" if CFG.get("submit") else "dry_run",
        "last_run": datetime.now().isoformat(timespec="seconds"), "sent_today": sent_today(), "daily_limit": CFG["daily_limit"],
        "today": {k: sum(r["result"] == k and r["ts"].startswith(t) for r in rows)
                  for k in ("submitted", "unconfirmed", "dry_run", "handed_back", "cancelled")}}, indent=1), encoding="utf-8")


def cmd_status():
    t = date.today().isoformat()
    for r in [r for r in log_rows() if r["ts"].startswith(t)]:
        print(f"{r['ts'][11:]}  {r['result']:<11} {r['title']} @ {r['company']}  {r['reason']}")
    print(f"sent today: {sent_today()}/{CFG['daily_limit']}")


if __name__ == "__main__":
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else "status"), sys.argv[2:]
    if cmd == "approve" and args:
        edit_review(args, True)
    elif cmd == "cancel" and args:
        edit_review(args, False)
    else:
        {"list": cmd_list, "run": cmd_run, "status": cmd_status}.get(cmd, lambda: sys.exit(__doc__))()
