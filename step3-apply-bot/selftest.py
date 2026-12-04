"""Offline check of step 3 with a fake browser and fake live check. Nothing touches the network or a real form.

    python selftest.py
"""
import json, tempfile
from pathlib import Path

import apply, fill

PROFILE = {"name": "Pat Example", "email": "pat@example.com", "phone": "555-0100", "location": "Atlanta, GA",
           "links": {"linkedin": "https://linkedin.com/in/pat"}}


def F(i, label, type="text", required=True, name=""):
    return {"i": i, "label": label, "name": name, "type": type, "required": required}


def test_mapping():
    fields = [F(0, "First Name"), F(1, "Last Name"), F(2, "Email"), F(3, "Phone"), F(4, "Resume/CV", "file"),
              F(5, "Cover Letter", "file", False), F(6, "LinkedIn Profile", required=False),
              F(7, "Company name", required=False), F(8, "Why do you want to work here?"),
              F(9, "I agree to the privacy policy", "checkbox"), F(10, "Password", "password"),
              F(11, "Favourite tool?", required=False)]
    answers = fill.answers_from("# x\n\n## Why do you want to work here?\n_type: why_company_\n\nBecause.\n\n## Other\n\nNEEDS YOUR INPUT: x\n")
    plan, back = fill.plan_fields(fields, PROFILE, answers, "r.pdf", "c.pdf")
    got = {a["i"]: a["value"] for a in plan}
    assert got[0] == "Pat" and got[1] == "Example" and got[2] == "pat@example.com" and got[3] == "555-0100"
    assert got[4] == "r.pdf" and got[5] == "c.pdf" and got[6].endswith("/pat") and got[8] == "Because."
    assert 7 not in got and 11 not in got, "optional unmapped fields stay blank"
    assert len(back) == 2 and any("privacy" in b for b in back) and any("password" in b for b in back), back
    _, back = fill.plan_fields([F(0, "Phone")], dict(PROFILE, phone=""), {}, "r", "c")
    assert "profile.yaml has no phone" in back[0], back
    _, back = fill.plan_fields([F(0, "Are you authorized to work in the US?")], PROFILE, {}, "r", "c")
    assert back, "unanswerable required question is handed back, never guessed"


class FakeBrowser:
    def __init__(self, blockers=(), fields=None, review_edit=None):
        self.blk, self.review_edit, self.submitted, self.filled = list(blockers), review_edit, 0, 0
        self.f = fields if fields is not None else [F(0, "First Name"), F(1, "Last Name"), F(2, "Email"), F(3, "Phone"), F(4, "Resume", "file")]

    def open(self, url): pass
    def blockers(self): return self.blk
    def fields(self): return self.f
    def fill(self, a):
        self.filled += 1
        if self.review_edit:
            self.review_edit()
    def screenshot(self, path): Path(path).write_bytes(b"png")
    def submit(self):
        self.submitted += 1
        return True
    def close(self): pass


def main():
    test_mapping()
    tmp = Path(tempfile.mkdtemp())
    s1, s2 = tmp / "s1", tmp / "s2"
    (s2 / "run").mkdir(parents=True), (s2 / "data").mkdir(), s1.mkdir()
    (s2 / "data/profile.yaml").write_text(json.dumps(PROFILE))
    state = {}
    for jid, url, needs in [("j1", "https://jobs.lever.co/a/1", []), ("j2", "https://jobs.lever.co/a/2", []),
                            ("j3", "https://jobs.lever.co/a/3", ["a question"]), ("j4", "https://example.com/x", []),
                            ("j5", "https://jobs.lever.co/a/5", [])]:
        d = s2 / "output" / jid
        d.mkdir(parents=True)
        (d / "summary.json").write_text(json.dumps({"url": url, "needs_input": needs}))
        (d / "answers.md").write_text("# a\n")
        state[jid] = {"status": "ready_for_review", "dir": str(d), "title": "AI Role " + jid, "company": "acme"}
    (s2 / "run/state.json").write_text(json.dumps(state))
    (s1 / "review.yaml").write_text("skip: {}\napprove: []\n")
    apply.STEP2, apply.REVIEW, apply.SENT = s2, s1 / "review.yaml", tmp / "sent"
    apply.LOG = apply.SENT / "log.jsonl"
    apply.RUN = tmp / "run"
    apply.CFG.update(daily_limit=2, submit=False)
    apply.liveness.is_live = lambda u: (False, "gone") if u.endswith("/5") else (True, "ok")
    apply.gate.__defaults__ = (apply.liveness.is_live,)

    def run(br):
        apply.cmd_run(lambda: br)

    run(FakeBrowser())  # nothing approved -> nothing happens
    assert not apply.LOG.exists(), "no approval, no action"

    apply.edit_review(["j1", "j2", "j3", "j4", "j5"], True)
    assert apply.approved_ids() == ["j5", "j4", "j3", "j2", "j1"] or set(apply.approved_ids()) == {"j1", "j2", "j3", "j4", "j5"}
    run(FakeBrowser())  # dry run: fills, never submits
    rows = {r["id"]: r for r in apply.log_rows()}
    assert rows["j1"]["result"] == "dry_run" and rows["j2"]["result"] == "dry_run", rows
    assert rows["j3"]["result"] == "handed_back" and "question" in rows["j3"]["reason"]
    assert rows["j4"]["result"] == "handed_back" and "by hand" in rows["j4"]["reason"]
    assert rows["j5"]["result"] == "handed_back" and "live" in rows["j5"]["reason"]
    assert apply.sent_today() == 0

    apply.LOG.unlink()
    apply.CFG["submit"] = True
    fb = FakeBrowser()
    run(fb)
    assert fb.submitted == 2, "daily_limit 2 stops the third"
    assert apply.sent_today() == 2
    assert (apply.SENT / f"j1_{__import__('datetime').date.today()}" / "after.png").exists(), "what was sent is saved"
    n = fb.submitted
    run(fb)
    assert fb.submitted == n, "limit holds on a second run, and sent jobs are not sent twice"

    apply.LOG.unlink()
    apply.edit_review(["j1"], False)
    apply.edit_review(["j2", "j3", "j4", "j5"], False)
    apply.edit_review(["j1"], True)
    fb = FakeBrowser(review_edit=lambda: apply.edit_review(["j1"], False))  # you cancel while it is filling
    run(fb)
    assert fb.submitted == 0 and apply.log_rows()[-1]["result"] == "cancelled", apply.log_rows()

    apply.edit_review(["j1"], True)
    fb = FakeBrowser(blockers=["a visible CAPTCHA"])
    run(fb)
    assert fb.submitted == 0 and apply.log_rows()[-1]["result"] == "handed_back"
    print("selftest ok")


if __name__ == "__main__":
    main()
