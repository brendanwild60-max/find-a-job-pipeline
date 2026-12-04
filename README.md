# Find a Job pipeline

A three-step local pipeline that finds entry-level jobs, writes a tailored application package
for each good match, and fills the application form, stopping before Submit so a person
approves every application.

```
step1-job-search ──▶ jobs.db ──▶ step2-resume-tailor ──▶ output/<company>_<role>_<date>/
 Greenhouse, Lever,   scored       resume.pdf, cover_letter.pdf, answers.md, summary.json
 Ashby boards         0-100                       │
                                                  ▼
                                  step3-apply-bot (fills the form, stops before Submit)
```

| Step | What it does |
|---|---|
| [step1-job-search](step1-job-search) | Scans public employer job boards, drops closed or senior roles, scores each posting with plain rules and saves them to SQLite. |
| [step2-resume-tailor](step2-resume-tailor) | For each match, has an AI model pick and reorder bullets from a master resume, then writes a cover letter and drafts answers. Code enforces the rules: nothing invented, one page, plain ASCII, 250-word letter. |
| [step3-apply-bot](step3-apply-bot) | Uses Playwright to fill Greenhouse, Lever and Ashby forms for jobs you approved. `submit: false` by default. |

## Design choices

- **Nothing invented.** The model returns bullet IDs, not free text. Code fills employers, titles and dates from the source file and reverts any reworded line that adds a number, name or skill the candidate doesn't have.
- **A person approves everything.** Packages end at `ready_for_review`. Nothing is sent on its own.
- **One failure never stops a batch.** Each job has its own state (`pending`, `tailoring`, `ready_for_review`, `applied`, `failed`), and a killed run picks up where it left off.
- **Each step runs on its own.** Steps talk through files (`jobs.db`, `state.json`, `summary.json`), so any one can be rerun alone. Each also writes a `status.json` for the [agent panel](https://github.com/brendanwild60-max/agent-panel).

## Try it

```powershell
pip install -r step2-resume-tailor/requirements.txt
python step2-resume-tailor/selftest.py        # offline, uses a fake model and the example resume
```

`step2-resume-tailor/data/` holds an example resume and profile. Replace them with your own.

Built by directing Claude Code, an AI coding assistant. I wrote the requirements and rules, then tested and reviewed the results.
