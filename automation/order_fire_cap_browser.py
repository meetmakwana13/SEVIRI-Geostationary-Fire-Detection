"""
Daily EUMETSAT archive order: Active Fire Monitoring (CAP) - MSG - Indian Ocean

Follows the SOP exactly:
  1. Open the SELECT DATE / TIME step for the product (deep link + CAS login).
  2. Type From/Until date and time, click "Apply".
  3. WAIT until "Selected Products: N" shows N > 0  (safety: never order empty).
  4. Click "GO TO CHECK OUT", then "PLACE ORDER".
  5. Save screenshots + order id; write last_order.txt for cloud_fetch.py.

Run:
  python order_fire_cap_browser.py                    -> yesterday (UTC), headless
  python order_fire_cap_browser.py --show             -> visible browser
  python order_fire_cap_browser.py --show 2026-11-10  -> specific target day D
                                  (window = D-1 16:30 UTC -> D 20:30 UTC)

Credentials from environment variables EUMETSAT_USER / EUMETSAT_PASS.
"""

import re
import os
import sys
import argparse
import calendar
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

USERNAME = os.environ.get("EUMETSAT_USER", "")
PASSWORD = os.environ.get("EUMETSAT_PASS", "")

FROM_TIME = "16:30:00"   # on D-1 (UTC)
UNTIL_TIME = "20:30:00"  # on D   (UTC)

# Date/time step of the ordering flow, product pre-selected:
ARCHIVE_URL = ("https://archive.eumetsat.int/usc/UserServicesClient.html"
               "#st:;id=EO:EUM:DAT:MSG:FIRC-IODC;delm=O;form=NATIVE;"
               "subl=1,1,3712,3712;comp=NONE;med=DVDL;noti=1;"
               "satellite=MSG1,MSG2;udsp=OPE;subSat=45.5,41.5;qqov=ALL;seev=0")

SCRIPT_DIR = Path(__file__).parent
OUTPUT_DIR = Path(os.environ.get("FIRE_OUTPUT_DIR", "work"))
LOG_DIR = OUTPUT_DIR / "logs"            # log + screenshots go here
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "order_log.txt"


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def shot(page, name):
    path = LOG_DIR / f"{name}_{datetime.now():%Y%m%d_%H%M%S}.png"
    page.screenshot(path=str(path), full_page=True)
    return path


def click_button(page, pattern, label):
    """Click a button/text matching regex `pattern`; fail with a screenshot."""
    rx = re.compile(pattern, re.IGNORECASE)
    for loc in (page.get_by_role("button", name=rx), page.get_by_text(rx)):
        try:
            if loc.count() > 0:
                loc.first.click(timeout=10000)
                return
        except Exception:
            continue
    shot(page, f"FAIL_no_button_{label}")
    sys.exit(f"Could not find the '{label}' button - screenshot saved. "
             "Update the button text in this script if EUMETSAT changed its site.")


def selected_products_count(page):
    """Read N from the 'Selected Products: N' footer; -1 if not readable."""
    try:
        txt = page.locator("body").inner_text()
        m = re.search(r"Selected Products:\s*([\d,]+)", txt)
        if m:
            return int(m.group(1).replace(",", ""))
    except Exception:
        pass
    return -1


MAX_MONTHS = 2   # largest window allowed in one order


def add_months(dt, n):
    y = dt.year + (dt.month - 1 + n) // 12
    m = (dt.month - 1 + n) % 12 + 1
    d = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=d)


def check_window(from_dt, until_dt):
    """Return an error message, or None if the window is OK."""
    if until_dt <= from_dt:
        return "Until must be after From."
    if until_dt > add_months(from_dt, MAX_MONTHS):
        return (f"Window is longer than {MAX_MONTHS} months - above the order limit. "
                f"Please make it {MAX_MONTHS} months or less.")
    if until_dt > datetime.now(timezone.utc).replace(tzinfo=None):
        return "Until is in the future - that data does not exist yet."
    return None


def run(show=False, target_day=None, from_dt=None, until_dt=None):
    if not USERNAME or not PASSWORD:
        sys.exit("Set EUMETSAT_USER and EUMETSAT_PASS environment variables first, "
                 "then open a NEW prompt.")

    if from_dt is None or until_dt is None:
        # Daily mode: target day D -> D-1 FROM_TIME .. D UNTIL_TIME
        if target_day is None:
            target_day = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        from_dt = datetime.strptime(
            f"{target_day - timedelta(days=1)} {FROM_TIME}", "%Y-%m-%d %H:%M:%S")
        until_dt = datetime.strptime(f"{target_day} {UNTIL_TIME}", "%Y-%m-%d %H:%M:%S")
        label = target_day.isoformat()
    else:
        label = f"{from_dt:%Y%m%d-%H%M}_to_{until_dt:%Y%m%d-%H%M}"

    err = check_window(from_dt, until_dt)
    if err:
        log(f"REJECTED window {from_dt} -> {until_dt}: {err}")
        sys.exit(err)

    log(f"Order window {from_dt:%Y-%m-%d %H:%M:%S} -> "
        f"{until_dt:%Y-%m-%d %H:%M:%S} UTC  (label {label})")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not show)
        context = browser.new_context()
        page = context.new_page()

        # --- Open the date/time step; log in via CAS if asked ---
        page.goto(ARCHIVE_URL)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(4000)  # allow CAS redirect

        login_box = page.get_by_role("textbox", name="Username")
        if "cas/login" in page.url or login_box.count() > 0:
            login_box.wait_for(timeout=15000)
            login_box.fill(USERNAME)
            page.get_by_role("textbox", name="Password").fill(PASSWORD)
            page.get_by_role("button", name="Log in").click()
            page.wait_for_url("**/usc/**", timeout=30000)
            log("Logged in.")

        if "#st:" not in page.url:   # CAS drops the fragment - reopen the step
            page.goto(ARCHIVE_URL)
            page.wait_for_load_state("networkidle")

        try:
            page.get_by_text("SELECT DATE / TIME").first.wait_for(timeout=30000)
        except Exception:
            shot(page, "FAIL_no_date_dialog")
            sys.exit("Date dialog did not appear - see FAIL_no_date_dialog screenshot.")
        page.wait_for_timeout(2000)

        # --- Type the window (box order: 0 From date, 1 From time,
        #                                 2 Until date, 3 Until time) ---
        boxes = page.get_by_role("textbox")
        if boxes.count() < 4:
            shot(page, "FAIL_boxes_missing")
            sys.exit(f"Expected 4 date/time boxes, found {boxes.count()} - "
                     "see FAIL_boxes_missing screenshot.")

        values = [from_dt.strftime("%Y-%m-%d"), from_dt.strftime("%H:%M:%S"),
                  until_dt.strftime("%Y-%m-%d"), until_dt.strftime("%H:%M:%S")]
        for i, value in enumerate(values):
            boxes.nth(i).click()
            boxes.nth(i).press("ControlOrMeta+a")
            boxes.nth(i).fill(value)
            boxes.nth(i).press("Tab")

        shot(page, "1_dates_filled")

        # --- Apply, then wait for the product count to come in ---
        click_button(page, r"^\s*Apply\s*$", "Apply")
        log("Clicked Apply - waiting for product count...")

        count = -1
        for _ in range(30):              # up to ~60 s
            page.wait_for_timeout(2000)
            count = selected_products_count(page)
            if count > 0:
                break
        if count <= 0:
            shot(page, "FAIL_zero_products")
            sys.exit(f"Selected Products is {count} - filter not applied or no data "
                     "in this window. NOT placing the order. "
                     "See FAIL_zero_products screenshot.")
        log(f"Filter applied: {count} products selected.")
        shot(page, "2_filter_applied")

        # --- Checkout and place the order ---
        click_button(page, r"GO\s*TO\s*CHECK\s*OUT", "GO_TO_CHECK_OUT")
        log("Clicked GO TO CHECK OUT.")
        page.wait_for_timeout(5000)
        shot(page, "3_checkout")

        click_button(page, r"PLACE\s*(YOUR\s*)?ORDER", "PLACE_ORDER")
        log("Clicked PLACE ORDER.")
        page.wait_for_timeout(8000)

        final = shot(page, "4_confirmation")
        order_id = page.url.split("id=")[-1] if "#os:" in page.url else "unknown"
        log(f"Order placed. Order id: {order_id}. Products: {count}. "
            f"Confirmation: {final.name}")
        log(f"Final URL: {page.url}")

        with open(LOG_DIR / "last_order.txt", "w") as f:
            f.write(f"{order_id},{label},{from_dt:%Y-%m-%d %H:%M:%S},"
                    f"{until_dt:%Y-%m-%d %H:%M:%S}")

        browser.close()


if __name__ == "__main__":
    # python order_fire_cap_browser.py [YYYY-MM-DD] [--show]
    # python order_fire_cap_browser.py --from 2026-11-16T16:30:00 --until 2026-11-17T20:30:00
    ap = argparse.ArgumentParser()
    ap.add_argument("target_day", nargs="?", help="target day D (YYYY-MM-DD)")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--from", dest="from_dt", help="YYYY-MM-DDTHH:MM:SS (UTC)")
    ap.add_argument("--until", dest="until_dt", help="YYYY-MM-DDTHH:MM:SS (UTC)")
    a = ap.parse_args()

    td = datetime.strptime(a.target_day, "%Y-%m-%d").date() if a.target_day else None
    fdt = datetime.fromisoformat(a.from_dt) if a.from_dt else None
    udt = datetime.fromisoformat(a.until_dt) if a.until_dt else None
    run(show=a.show, target_day=td, from_dt=fdt, until_dt=udt)
