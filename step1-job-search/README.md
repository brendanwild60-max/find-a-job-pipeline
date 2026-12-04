# Step 1: job search

Scans public Greenhouse, Lever and Ashby job boards for the companies in
`job-search-skill/assets/slugs.txt`, drops closed, senior or out-of-area roles, scores each posting
0-100 with plain rules (the reasons go in the `reason` column) and saves new ones to `jobs.db`
for step 2.

```powershell
python step1_search.py              # fetch, score, save
python step1_search.py --selftest   # offline check
```

`config.yaml` sets the score that counts as a good match, the maximum posting age, a company
blocklist and the skills you have, which are shown as met or missing on each posting.
`liveness.py` re-checks that a posting is still open before it reaches the apply step.
