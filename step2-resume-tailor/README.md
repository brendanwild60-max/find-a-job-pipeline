# Resume tailor (Find a Job, step 2)

Takes every good match from the job search agent (step 1) and writes an application
package for you to review. Nothing is ever submitted.

```
step 1 jobs.db  ──▶  tailor.py  ──▶  output/{company}_{role}_{date}/
(read-only,          Claude picks,      resume.pdf, cover_letter.pdf,
 score >= min)       code enforces      answers.md, summary.json
                     the rules
```

## Setup

```powershell
pip install -r requirements.txt
```

The writer runs through Claude Code (`claude -p`) with your own login: no API key, no API credits.
It counts against your Claude plan. Log in once with `claude.exe auth login`. An `ANTHROPIC_API_KEY`
in the environment is ignored on purpose so it can never switch to API billing.

1. Fill in `data/master_resume.md`: every `[Phone]`, `[Employer]` and `[Month Year]`.
   It is the only source of resume facts. Placeholders still in it are listed as gaps.
2. Fill in `data/profile.yaml`: phone, links, work authorization.
3. Check `config.yaml`: `step1_dir` points at the job search agent, and `writer.model`.

## Usage

| Command | What it does |
|---|---|
| `python tailor.py --all-new` | package every job scoring >= min_score that isn't done yet |
| `python tailor.py --all-new --limit 2` | same, stop after 2 |
| `python tailor.py --job-id 5ef8f93f74bbaffc` | package one job (the `id` column in step 1's jobs.db), even if done before |
| `python tailor.py --mark-applied 5ef8f93f74bbaffc` | record that you sent it |
| `python selftest.py` | offline test with a fake writer, no API key |

`min_score` defaults to step 1's own `output.min_score`. Set it in `config.yaml` to override.

## How "never invent" is enforced

The model never writes the resume freely. It gets your bullets with IDs and returns which
ones to use, in what order, with light rewording. The code then:

- takes names, employers, titles, dates, education and contact details straight from your files;
- puts back the original wording of any bullet or summary whose rewrite added a number or a
  proper noun that is not in `master_resume.md` or `profile.yaml`;
- never drops an EXPERIENCE entry;
- converts everything to plain ASCII (no em-dashes), caps the cover letter at 250 words, and
  drops the lowest-priority bullets until the resume fits one page.

The cover letter and answers can mention the company, so they are not reverted. Any
unverified terms in them are listed under `unverified_terms` in `summary.json`. Read those first.

## State and logs (`run/`)

- `state.json`: job id -> pending / tailoring / ready_for_review / applied / failed. Done jobs are
  skipped; failed ones are retried only with `--job-id`. A run that was killed resets
  `tailoring` to `pending`.
- `tailor.log`: one line per job. Prompts and resume text are never logged.
- `status.json`: for the agent panel (see below).

## Agent panel

Registered in `A:\agent-panel\agents.yaml` as two moons of the `find-a-job` planet:
`1-job-search` feeds `2-resume-tailor`. The panel already gives Start, Stop, running/stopped/
crashed and a log tail. Stop sends Ctrl+Break; the tailor catches it and puts the current job
back to pending.

`run/status.json` holds what the panel can't see from the process:
`status` (idle/running/error), `last_run`, `jobs_processed`, per-status `counts` and `log_tail`.
The panel does not read it yet. To show it, the panel would read `status_file` from an agents.yaml entry.

## Not built

- Fetching the company's About page (optional in the brief).
- Reading application-form questions from Greenhouse or Ashby. Extra requirements come from
  the posting text only, so also check the form itself.
- Ollama keyword pre-pass. One Claude call does the analysis and the writing.
