# Apply (Find a Job, step 3)

Fills application forms for jobs **you approved**, from the packages step 2 made. No AI is used in this step.
Greenhouse, Lever and Ashby only.

```
step 1 jobs.db + review.yaml ─▶ step 2 packages ─▶ apply.py ─▶ sent/  (log.jsonl, screenshots, fields.json)
(read-only)                      (read-only)
```

## Your controls

| Control | How |
|---|---|
| Approve in batches | `python apply.py list`, then `python apply.py approve ID ID ID` (writes `approve:` in `..\\step1-job-search\review.yaml`) |
| Cancel before sending | `python apply.py cancel ID`, or delete the line in `review.yaml`. It is re-read right before each Submit click |
| See what was sent | `sent/<id>_<date>/` has `before.png`, `after.png` and `fields.json` (every value typed or uploaded); `sent/log.jsonl` has one line per attempt |
| Daily limit | `daily_limit: 10` in `config.yaml`. Counted from `sent/log.jsonl`; an unconfirmed send counts too |
| Real sending | **Off.** `submit: false` fills the form and stops before Submit. Set `submit: true` only when you want it to send |

## Always handed back to you

A job comes back, with the reason in `sent/log.jsonl`, `apply.py status` and the panel log, when:
- the posting is not confirmed live on the employer's board (checked right before filling);
- step 2 left `needs_input` questions, or its package predates that check;
- there is a visible CAPTCHA (never solved), a password field, an account or login wall;
- a consent or terms checkbox is required (you accept terms yourself);
- a required field has no rule: a field is filled only from profile.yaml, the resume and cover letter files, or an
  exact match with a question in `answers.md`. Nothing is guessed;
- it is not a Greenhouse, Lever or Ashby link.

## Setup

```powershell
pip install playwright
playwright install chromium     # about 150 MB
```

Fill in `phone` and `work_authorization` in `..\\step2-resume-tailor\data\profile.yaml`, or almost every job will be handed back.

## Not verified

The form-filling layer has only been tested against a fake browser. It has not been run against a live Greenhouse, Lever or
Ashby page, so field detection, the CAPTCHA check and "confirmation seen" may need adjusting after the first dry run.
Do a dry run (`submit: false`) on one approved job and look at `before.png` before turning on `submit`.
