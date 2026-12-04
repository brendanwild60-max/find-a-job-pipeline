"""Offline check of the whole pipeline with a fake writer. No API key needed.

    python selftest.py
"""
import json
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

import tailor

ROOT = Path(__file__).resolve().parent
EM = chr(0x2014)


class FakeWriter:
    """Breaks every rule on purpose, so the code has to catch it."""

    def write(self, prompt, name=""):
        # contact details never reach the writer (job locations in entry headers are resume content, so allowed)
        for secret in ("brendanwild60", "Brendan", "github.io"):
            assert secret not in prompt, f"{secret} leaked into the prompt"
        assert "<<<POSTING" in prompt
        if "Broken Co" in prompt:
            raise RuntimeError("simulated API failure")
        ids = re.findall(r"\[(\d+\.\d+)\] ([A-Z ]+): ", prompt)
        bullets = re.findall(r"\[(\d+\.\d+\.\d+)\] ", prompt)
        proj = [i for i, sec in ids if "PROJECT" in sec]
        return {
            "keywords": ["automation", "AI"],
            "summary": "Student who led 40 engineers at Google.",  # invented: must be reverted
            "skills_order": ["s3", "s0"],
            "entries": [{"id": proj[0], "bullets": [
                {"id": bullets[0], "text": "Built it in Python and cut costs 40%" + EM + "fast."},  # invented
                {"id": bullets[1], "text": "Set up editable prompts and sql dashboards so interrupted scans can resume."},  # posting skill
            ]}],  # experience entries omitted on purpose: must still appear
            "cover_letter": ("I am writing to say I am passionate" + EM + "really. " * 1) + "I have 3 years of SQL. " + ("This is filler text. " * 150),
            "requirements": [{"item": "Why Acme?", "type": "why_company", "draft": "Because of Acme" + EM + "s mission."},
                             {"item": "Are you authorized to work in the US?", "type": "work_authorization", "draft": "Yes, citizen."},
                             {"item": "Describe a time you led a team", "type": "short_answer", "draft": "NEEDS YOUR INPUT: no example"}],
            "gaps": ["Python professional experience"],
            "match_notes": "Decent fit.",
        }


def main():
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "step1" / "jobs.db"
    db.parent.mkdir()
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE jobs (id TEXT, source TEXT, title TEXT, company TEXT, url TEXT, location TEXT,"
                  " salary TEXT, description TEXT, tags TEXT, posted_at TEXT, first_seen TEXT, score INT,"
                  " reason TEXT, scored_at TEXT, status TEXT)")
        for jid, co, score in [("aaa", "Acme | Inc" + EM, 90), ("bbb", "Broken Co", 80), ("ccc", "Low Co", 10)]:
            c.execute("INSERT INTO jobs (id,source,title,company,url,description,score,reason,status) VALUES (?,?,?,?,?,?,?,?,'new')",
                      (jid, "test", "Junior AI Ops | Remote", co, "https://example.com/" + jid,
                       "We automate things with python, sql and dashboards. Please answer: Why Acme?", score, "fits"))
    (tmp / "step1" / "config.yaml").write_text("output:\n  min_score: 55\n")
    cfg_path = tmp / "config.yaml"
    cfg_path.write_text(
        f"step1_dir: {db.parent}\nmaster_resume: {ROOT / 'data/master_resume.md'}\nprofile: {ROOT / 'data/profile.yaml'}\n"
        f"output_dir: {tmp / 'output'}\nrun_dir: {tmp / 'run'}\nwriter: {{backend: fake, model: fake}}\n")

    tailor.build_writer = lambda cfg: FakeWriter()
    sys.argv = ["tailor.py", "--all-new", "-c", str(cfg_path)]
    tailor.main()

    state = json.loads((tmp / "run/state.json").read_text())
    assert state["aaa"]["status"] == "ready_for_review", state
    assert state["bbb"]["status"] == "failed", "a failing job must not stop the batch"
    assert "ccc" not in state, "jobs under min_score are skipped"

    out = Path(state["aaa"]["dir"])
    assert re.fullmatch(r"[A-Za-z0-9_-]+", out.name), out.name
    s = json.loads((out / "summary.json").read_text())
    assert s["status"] == "ready_for_review"
    assert any("reverted summary" in w for w in s["warnings"]), s["warnings"]
    assert any("reverted reworded bullet" in w for w in s["warnings"]), s["warnings"]
    assert any("placeholder" in g for g in s["gaps"]), "master resume placeholders must be listed"
    assert any("sql" in w for w in s["warnings"]), "posting skill slipped into a bullet"
    assert "sql" in [t.lower() for t in s["unverified_terms"]["cover_letter"]], s["unverified_terms"]
    assert s["cover_letter_words"] <= 250
    assert tailor.graduated("I graduate in December 2026 and I am finishing my B.S.") == "I graduated in December 2026 and I finished my B.S.", tailor.graduated("I graduate in December 2026 and I am finishing my B.S.")
    assert tailor.pretty_company("rws", {"company_names": {"rws": "RWS"}}) == "RWS" and tailor.pretty_company("deepgram", {}) == "Deepgram"
    assert len(s["needs_input"]) == 2, s["needs_input"]  # work auth (profile blank) + the unanswerable one
    assert "citizen" not in (out / "answers.md").read_text(), "model must not answer work authorization"
    assert any("cliche" in w for w in s["warnings"])
    for f in ("answers.md", "summary.json"):
        data = (out / f).read_bytes()
        assert all(b < 128 for b in data), f

    pdf = (out / "resume.pdf").read_bytes()
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1, "resume must be one page"

    # resume text itself: ASCII, invented terms gone, experience kept
    cfg = tailor.load_config(str(cfg_path))
    master = cfg["master_resume"].read_text(encoding="utf-8")
    resume = tailor.parse_resume(master)
    skills = tailor.skill_lines(resume, {})
    fake_prompt = "\n".join(f"[{e['id']}] {sec['name']}: x\n" + "\n".join(f"   [{b['id']}] y" for b in e["bullets"])
                            for sec in resume["sections"] for e in sec["entries"]) + "\n<<<POSTING"
    plan, _ = tailor.apply_plan(FakeWriter().write(fake_prompt), resume, skills, tailor.tokens(master), set())
    assert any(es for es in plan["entries"].values()), "project pick should be used"
    first_project = next(e["header"] for sec in resume["sections"] if "PROJECT" in sec["name"] for e in sec["entries"])
    assert first_project in [e["header"] for es in plan["entries"].values() for e in es]
    text = " ".join(v for _, v in tailor.resume_items({"name": "X"}, resume, plan, skills))
    assert all(ord(ch) < 128 for ch in text)
    assert "Google" not in text and "40%" not in text
    assert "Lifeguard" in text, "experience entries are never dropped"

    # killed mid-job: "tailoring" goes back to "pending" on next start
    st = json.loads((tmp / "run/state.json").read_text())
    st["aaa"]["status"] = "tailoring"
    (tmp / "run/state.json").write_text(json.dumps(st))
    assert tailor.Run(cfg).state["aaa"]["status"] == "pending"

    status = json.loads((tmp / "run/status.json").read_text())
    assert status["status"] == "error" and status["jobs_processed"] == 1, status
    print("selftest ok:", tmp)


if __name__ == "__main__":
    main()
