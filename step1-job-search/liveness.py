"""Is a posting still open? Asks the employer board's own API (not the web page: Lever and Ashby answer 200 for
dead postings). Returns (True, why), (False, why) or (None, why) when it cannot tell. Step 3 treats None as "no".

    python liveness.py URL      e.g. python liveness.py https://jobs.lever.co/acme/1234-abcd
"""
import json, re, sys, urllib.error, urllib.request

UA = {"User-Agent": "job-board-reader"}


def _get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:
        return None, b""


def is_live(url: str):
    m = re.match(r"https?://(?:job-boards|boards)\.greenhouse\.io/([^/]+)/jobs/(\d+)", url)
    if m:
        code, _ = _get(f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs/{m[2]}")
        return {200: (True, "listed on Greenhouse"), 404: (False, "gone from Greenhouse")}.get(code, (None, f"Greenhouse answered {code}"))
    m = re.match(r"https?://jobs\.lever\.co/([^/]+)/([0-9a-f-]+)", url)
    if m:
        code, _ = _get(f"https://api.lever.co/v0/postings/{m[1]}/{m[2]}")
        return {200: (True, "listed on Lever"), 404: (False, "gone from Lever")}.get(code, (None, f"Lever answered {code}"))
    m = re.match(r"https?://jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]+)", url)
    if m:
        code, body = _get(f"https://api.ashbyhq.com/posting-api/job-board/{m[1]}")
        if code != 200:
            return None, f"Ashby answered {code}"
        ids = {j.get("id") for j in json.loads(body).get("jobs", []) if j.get("isListed", True)}
        return (True, "listed on Ashby") if m[2] in ids else (False, "gone from Ashby")
    m = re.search(r"jobs\.workable\.com/.*#wid=([0-9a-f-]+)", url)
    if m:
        code, _ = _get(f"https://jobs.workable.com/api/v1/jobs/{m[1]}")
        return {200: (True, "listed on Workable"), 404: (False, "gone from Workable")}.get(code, (None, f"Workable answered {code}"))
    return None, "not a Greenhouse, Lever, Ashby or Workable link"


if __name__ == "__main__":
    print(is_live(sys.argv[1]))
