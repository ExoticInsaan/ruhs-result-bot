"""
RUHS auto result fetcher (no-CAPTCHA portal: https://results.ruhsraj.org/Results)

Reads students.csv, fills Roll No / Enrolment No / Year for every student, saves each
result as a PDF in ./results. Works on your laptop OR in GitHub Actions (CI=true).

Optional Supabase sync (set env SUPABASE_URL + SUPABASE_KEY): uploads each PDF to the
'results' storage bucket, records it in the 'results' table, and skips students already done.

Env options:
  RESULT_URL   result page link (default below)
  EXAM_TEXT    text of the exam link to click on the page, e.g. "SEMESTER-II"  (optional)
  ONLY_SERIALS comma list, e.g. "16" to fetch only one student
"""
import csv, os, re, sys, time, json, urllib.request
from playwright.sync_api import sync_playwright

RESULT_URL = os.getenv("RESULT_URL", "https://results.ruhsraj.org/Results")
EXAM_TEXT = os.getenv("EXAM_TEXT", "").strip()
ONLY = [int(x) for x in os.getenv("ONLY_SERIALS", "").split(",") if x.strip()]
CI = os.getenv("CI", "").lower() == "true"
RETRY_MINUTES = 10
SB_URL, SB_KEY = os.getenv("SUPABASE_URL", "").rstrip("/"), os.getenv("SUPABASE_KEY", "")
OUT, DEBUG = "results", "debug"
os.makedirs(OUT, exist_ok=True); os.makedirs(DEBUG, exist_ok=True)

# ---------- Supabase (optional) ----------
def sb(method, path, data=None, headers=None, raw=False):
    h = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}"}
    h.update(headers or {})
    body = data if raw else (json.dumps(data).encode() if data is not None else None)
    if not raw and data is not None: h["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{SB_URL}{path}", data=body, headers=h, method=method)
    with urllib.request.urlopen(req) as r:
        t = r.read().decode()
        return json.loads(t) if t else None

def done_rolls():
    if not SB_URL: return set()
    try: return {r["roll_no"] for r in sb("GET", "/rest/v1/results?select=roll_no")}
    except Exception as e: print("  (supabase read failed:", e, ")"); return set()

def upload(s, fn):
    if not SB_URL: return
    try:
        key = os.path.basename(fn)
        sb("POST", f"/storage/v1/object/results/{key}", open(fn, "rb").read(),
           {"Content-Type": "application/pdf", "x-upsert": "true"}, raw=True)
        sb("POST", "/rest/v1/results", {"roll_no": s["roll_no"], "name": s["name"],
           "enrolment_no": s["enrolment_no"], "pdf_path": key},
           {"Prefer": "resolution=merge-duplicates"})
        print("  uploaded to Supabase")
    except Exception as e: print("  (supabase upload failed:", e, ")")

# ---------- form helpers ----------
def meta_of(el):
    return " ".join(filter(None, [el.get_attribute("name"), el.get_attribute("id"),
          el.get_attribute("placeholder"),
          el.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : '')")])).lower()

def visible_inputs(page):
    return [el for el in page.query_selector_all(
        "input:not([type=hidden]):not([type=submit]):not([type=button]), select") if el.is_visible()]

def find_input(page, keywords, exclude=(), skip=()):
    for el in visible_inputs(page):
        if any(el is x for x in skip): continue
        meta = meta_of(el)
        if any(k in meta for k in keywords) and not any(k in meta for k in exclude): return el
    return None

def fill(el, value):
    if el.evaluate("e => e.tagName") == "SELECT":
        try: el.select_option(label=value)
        except Exception: el.select_option(value=value)
    else: el.fill(value)

def open_form(page):
    page.goto(RESULT_URL, wait_until="networkidle")
    if EXAM_TEXT:
        link = page.get_by_text(re.compile(re.escape(EXAM_TEXT), re.I)).first
        if link.count(): link.click(); page.wait_for_load_state("networkidle")
        else: print(f"  ! exam link containing '{EXAM_TEXT}' not found on page")

def note(kind, msg):
    print(f"::{kind}::" + re.sub(r"\s+", " ", msg)[:400])

def fetch_one(page, s):
    open_form(page)
    note("notice", f"page title={page.title()!r} url={page.url} text={page.inner_text('body')[:200]!r}")
    roll = find_input(page, ["roll"])
    year = find_input(page, ["year"], exclude=["number"])
    enrol = find_input(page, ["enrol", "enrl", "number"], exclude=["year", "roll"], skip=[x for x in (roll, year) if x])
    if roll and year and not enrol:  # fallback: form order is Roll, Year, Number
        boxes = [b for b in visible_inputs(page) if b.evaluate("e => e.tagName") != "SELECT"]
        rest = [b for b in boxes if not any(b is x for x in (roll, year))]
        enrol = rest[0] if rest else None
    if not (roll and enrol):
        page.screenshot(path=f'{DEBUG}/form_{s["serial"]}.png'); open(f'{DEBUG}/form_{s["serial"]}.html', "w").write(page.content())
        print("  ! form boxes not found (see debug/ folder)"); note("error", "form boxes not found"); return False
    fill(roll, s["roll_no"])
    if year: fill(year, s["enrol_year"]); fill(enrol, s["enrolment_no"])
    else: fill(enrol, f'{s["enrol_year"]}/{s["enrolment_no"]}')
    if year:  # verify what actually landed in the boxes
        got = (roll.input_value(), year.input_value(), enrol.input_value())
        want = (s["roll_no"], s["enrol_year"], s["enrolment_no"])
        if got != want:
            note("error", f"form values wrong: got {got}, wanted {want}")
            print(f"  ! form values wrong: got {got}, wanted {want}"); return False
    btn = page.query_selector("input[type=submit], button[type=submit], button:has-text('View'), input[value*=View]")
    (btn.click() if btn else page.keyboard.press("Enter"))
    page.wait_for_load_state("networkidle")
    body = page.inner_text("body").lower()
    bad = ["no record", "not found", "invalid", "not declared", "does not exist", "incorrect"]
    ok = not any(w in body for w in bad) and (s["roll_no"] in body or s["name"].split()[0].lower() in body)
    if not ok:
        page.screenshot(path=f'{DEBUG}/after_{s["serial"]}.png')
        note("notice", f"after submit text={page.inner_text('body')[:300]!r}")
    return ok

def main():
    students = list(csv.DictReader(open("students.csv")))
    if ONLY: students = [s for s in students if int(s["serial"]) in ONLY]
    have = done_rolls()
    pending = [s for s in students if s["roll_no"] not in have]
    print(f"{len(pending)} students to fetch")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=CI)
        page = browser.new_page()
        while pending:
            still = []
            for s in pending:
                print(f'[{s["serial"]}] {s["name"]} ...', end=" ")
                try: ok = fetch_one(page, s)
                except Exception as e: print("error:", e); note("error", f"exception: {e}"); ok = False
                if ok:
                    fn = f'{OUT}/{s["serial"]}_{re.sub(r"[^A-Za-z0-9]+","_",s["name"])}_{s["roll_no"]}.pdf'
                    page.pdf(path=fn); print("saved", fn); upload(s, fn)
                else: print("not available"); still.append(s)
            pending = still
            if pending and not CI:
                print(f"{len(pending)} left. Re-checking in {RETRY_MINUTES} min..."); time.sleep(RETRY_MINUTES * 60)
            else: break
        browser.close()
    print("Done." if not pending else f"{len(pending)} still pending (will retry on next run).")

if __name__ == "__main__": main()
