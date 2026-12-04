"""Form filling for Greenhouse, Lever and Ashby. No AI is used here: a field is filled only when a fixed rule maps it
to a value from profile.yaml, the resume/cover-letter files, or an exact-match answer in answers.md. Anything
required that no rule maps is handed back to you. Posting text can never change what is filled.

plan_fields() is pure (testable without a browser). The Playwright part is imported only when a browser is needed.
"""
import re

# (pattern on "label name", key). First match wins. Order matters.
RULES = [
    (r"first name|given name", "first"),
    (r"last name|family name|surname", "last"),
    (r"e-?mail", "email"),
    (r"phone|mobile|telephone", "phone"),
    (r"linkedin", "linkedin"),
    (r"github", "github"),
    (r"portfolio|personal (web)?site|website|your url", "portfolio"),
    (r"current location|city|where are you (located|based)|^location", "location"),
    (r"^(legal |full |your |preferred )?name\b", "full"),
]
NOT_A_PERSON_NAME = re.compile(r"company|employer|school|university|manager|reference|pronoun", re.I)
CONSENT = re.compile(r"agree|consent|acknowledg|privacy|terms|certify|confirm", re.I)
HAND_BACK_TEXT = re.compile(r"create (an )?account|sign in to apply|log in to apply|register to apply", re.I)


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def values_from(profile: dict) -> dict:
    full = (profile.get("name") or "").strip()
    links = {k.lower(): v for k, v in (profile.get("links") or {}).items()}
    return {"full": full, "first": full.split(" ")[0] if full else "", "last": " ".join(full.split(" ")[1:]),
            "email": profile.get("email") or "", "phone": profile.get("phone") or "",
            "location": profile.get("location") or "", "linkedin": links.get("linkedin", ""),
            "github": links.get("github", ""), "portfolio": links.get("portfolio") or links.get("website") or links.get("github", "")}


def plan_fields(fields: list[dict], profile: dict, answers: dict[str, str], resume: str, cover: str):
    """fields: [{i, label, name, type, required}]. Returns (assignments, handbacks).
    assignment = {i, type, value}; handback = a plain-language reason for you."""
    vals, out, back = values_from(profile), [], []
    for f in fields:
        text, req = norm(f"{f['label']} {f['name']}"), bool(f.get("required"))
        label = norm(f["label"])
        value, why = "", ""
        if f["type"] == "file":
            if re.search(r"cover", text):
                value = cover
            elif re.search(r"resume|cv", text):
                value = resume
            else:
                why = "file upload I cannot match"
        elif f["type"] == "checkbox":
            why = "checkbox (consent or terms: you accept those yourself)" if CONSENT.search(f["label"]) else "checkbox"
        elif f["type"] in ("password",):
            back.append("password field (I never enter passwords)")
            continue
        else:
            key = next((k for rx, k in RULES if re.search(rx, text) and not (k == "full" and NOT_A_PERSON_NAME.search(f["label"]))), None)
            if key:
                value = vals[key]
                why = "" if value else f"profile.yaml has no {key}"
            elif label in answers:  # exact same question as in answers.md, and that answer is not a NEEDS YOUR INPUT
                value = answers[label]
            else:
                why = "question I cannot answer from your files"
        if value:
            out.append({"i": f["i"], "type": f["type"], "value": value})
        elif req:
            back.append(f"required field '{f['label'] or f['name']}': {why or 'no value'}")
    return out, back


def answers_from(md: str) -> dict[str, str]:
    """answers.md -> {normalized question: answer}, skipping drafts that still need your input."""
    out = {}
    for block in re.split(r"^## ", md, flags=re.M)[1:]:
        q, _, rest = block.partition("\n")
        body = "\n".join(l for l in rest.splitlines() if not l.startswith("_type:")).strip()
        if body and "NEEDS YOUR INPUT" not in body:
            out[norm(q)] = body
    return out


# --------------------------------------------------------------------------- #
# Browser layer (Playwright). Untested against live employer forms; see README.
# --------------------------------------------------------------------------- #

COLLECT_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const out = []; let n = 0;
  for (const e of document.querySelectorAll('input, textarea, select')) {
    const t = (e.type || e.tagName).toLowerCase();
    if (['hidden','submit','button','image','reset'].includes(t)) continue;
    if (!vis(e) && t !== 'file') continue;
    const lab = (e.labels && e.labels[0] && e.labels[0].innerText) || e.getAttribute('aria-label') ||
                (e.closest('label') && e.closest('label').innerText) || e.placeholder || '';
    e.setAttribute('data-ab', n);
    out.push({i: n++, label: lab.trim(), name: e.name || e.id || '', type: t === 'textarea' ? 'text' : t,
              required: e.required || e.getAttribute('aria-required') === 'true' || /\\*/.test(lab)});
  }
  return out; }"""

CAPTCHA_JS = """() => [...document.querySelectorAll(
  'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile')]
  .some(e => { const r = e.getBoundingClientRect(); return r.width > 100 && r.height > 60; })"""


def apply_url(url: str) -> str:
    if "jobs.lever.co" in url and not url.rstrip("/").endswith("/apply"):
        return url.rstrip("/") + "/apply"
    if "jobs.ashbyhq.com" in url and not url.rstrip("/").endswith("/application"):
        return url.rstrip("/") + "/application"
    return url


class Browser:
    def __init__(self, headless: bool):
        from playwright.sync_api import sync_playwright  # not installed by default: see README
        self._pw = sync_playwright().start()
        self.b = self._pw.chromium.launch(headless=headless)

    def close(self):
        self.b.close()
        self._pw.stop()

    def open(self, url):
        self.page = self.b.new_page()
        self.page.goto(apply_url(url), wait_until="domcontentloaded", timeout=60000)
        self.page.wait_for_timeout(2500)
        return self.page

    def blockers(self) -> list[str]:
        p, out = self.page, []
        if p.evaluate(CAPTCHA_JS):
            out.append("a visible CAPTCHA (I never solve those)")
        if p.query_selector("input[type=password]"):
            out.append("a password field: this site wants an account or login")
        if HAND_BACK_TEXT.search(p.inner_text("body")[:5000]):
            out.append("the page asks you to create an account or sign in")
        return out

    def fields(self):
        return self.page.evaluate(COLLECT_JS)

    def fill(self, assignments):
        for a in assignments:
            el = self.page.locator(f'[data-ab="{a["i"]}"]')
            if a["type"] == "file":
                el.set_input_files(a["value"])
            else:
                el.fill(a["value"])

    def screenshot(self, path):
        self.page.screenshot(path=str(path), full_page=True)

    def submit(self) -> bool:
        """Click the submit button. True when a confirmation is seen; False means 'unconfirmed: check by hand'."""
        p = self.page
        btn = p.locator("button[type=submit], input[type=submit], button:has-text('Submit')").first
        before = p.url
        btn.click()
        p.wait_for_timeout(6000)
        text = p.inner_text("body")[:4000]
        return bool(re.search(r"thank you|application (has been )?(submitted|received)|successfully submitted", text, re.I)
                    or p.url != before and "confirm" in p.url)
