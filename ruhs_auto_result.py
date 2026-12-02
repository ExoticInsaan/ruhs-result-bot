"""
RUHS auto result fetcher.
Reads students.csv, opens the RUHS result page, fills Roll No / Enrolment No / Year
for every student and saves each result as a PDF in the 'results' folder.
If the result is not out yet, it waits and retries automatically.

Setup (once):   pip install playwright && playwright install chromium
Run:            python ruhs_auto_result.py
"""
import csv, os, re, time, sys
from playwright.sync_api import sync_playwright

# ---- CHANGE THIS: paste the exact result page link (the page that has the 3 boxes) ----
RESULT_URL = "https://ruhsraj.org/results"
RETRY_MINUTES = 10          # how often to re-check if result is not out
ONLY_SERIALS = None         # e.g. [16] to fetch only Jatin; None = everyone
OUT = "results"
os.makedirs(OUT, exist_ok=True)

def find_input(page, keywords):
    """Find a text input/select whose name, id, placeholder or label contains a keyword."""
    for el in page.query_selector_all("input:not([type=hidden]):not([type=submit]), select"):
        meta = " ".join(filter(None, [el.get_attribute("name"), el.get_attribute("id"),
                                      el.get_attribute("placeholder"),
                                      el.evaluate("e => (e.labels && e.labels[0] ? e.labels[0].innerText : '')")])).lower()
        if any(k in meta for k in keywords):
            return el
    return None

def fill(el, value):
    if el.evaluate("e => e.tagName") == "SELECT":
        try: el.select_option(label=value)
        except Exception: el.select_option(value=value)
    else:
        el.fill(value)

def fetch_one(page, s):
    page.goto(RESULT_URL, wait_until="networkidle")
    roll = find_input(page, ["roll"])
    enrol = find_input(page, ["enrol", "enrl"])
    year = find_input(page, ["year"])
    if not (roll and enrol):
        print("  ! Could not find the form boxes. Check RESULT_URL (open the page with the 3 boxes).")
        return False
    fill(roll, s["roll_no"])
    # if a separate year box exists, enrolment is just the number; else use 2024/10632 style
    if year:
        fill(year, s["enrol_year"]); fill(enrol, s["enrolment_no"])
    else:
        fill(enrol, f'{s["enrol_year"]}/{s["enrolment_no"]}')
    cap = find_input(page, ["captcha"])
    if cap:
        print("  CAPTCHA found - type it in the browser window, then press ENTER here.")
        input()
    btn = page.query_selector("input[type=submit], button[type=submit], button:has-text('View')")
    (btn.click() if btn else page.keyboard.press("Enter"))
    page.wait_for_load_state("networkidle")
    body = page.inner_text("body").lower()
    if any(w in body for w in ["no record", "not found", "invalid", "not declared", "does not exist"]):
        return False
    return s["name"].split()[0].lower() in body or "marks" in body or "result" in body

def main():
    students = list(csv.DictReader(open("students.csv")))
    if ONLY_SERIALS:
        students = [s for s in students if int(s["serial"]) in ONLY_SERIALS]
    pending = students[:]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        while pending:
            still = []
            for s in pending:
                print(f'[{s["serial"]}] {s["name"]} ...', end=" ")
                try:
                    ok = fetch_one(page, s)
                except Exception as e:
                    print("error:", e); ok = False
                if ok:
                    fn = f'{OUT}/{s["serial"]}_{re.sub(r"[^A-Za-z0-9]+","_",s["name"])}_{s["roll_no"]}.pdf'
                    page.pdf(path=fn)
                    print("saved", fn)
                else:
                    print("not available yet"); still.append(s)
            pending = still
            if pending:
                print(f"{len(pending)} left. Re-checking in {RETRY_MINUTES} min...")
                time.sleep(RETRY_MINUTES * 60)
        browser.close()
    print("All done. Check the 'results' folder.")

if __name__ == "__main__":
    main()
