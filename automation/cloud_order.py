"""
Cloud order step (runs on GitHub Actions, no PC needed).

- No inputs (daily schedule)  -> orders yesterday: D-1 16:30 -> D 20:30 UTC
- FROM_INPUT / UNTIL_INPUT    -> custom window, DD/MM/YYYY hh:mm:ss (UTC),
                                 max 2 months
After placing the order it appends it to pending_orders.txt (the fetch
workflow picks it up) and sends a Telegram message.
"""

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

WORK = Path.cwd() / "work"
os.environ.setdefault("FIRE_OUTPUT_DIR", str(WORK))

import requests                      # noqa: E402
import order_fire_cap_browser as ofc  # noqa: E402

PENDING = Path("pending_orders.txt")
ORDERED_DAYS = Path("ordered_days.txt")   # daily runs already done (prevents duplicates)
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
FORMATS = ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M")


def tg(text):
    print(text)
    if not (TG_TOKEN and TG_CHAT):
        print("::warning::Telegram NOT sent - secret TELEGRAM_BOT_TOKEN or "
              "TELEGRAM_CHAT_ID is missing/empty (check the exact secret names).")
        return
    tg_call("sendMessage", json={"chat_id": TG_CHAT.strip(), "text": text[:4000]})


def tg_call(method, attempts=6, **kw):
    """Call the Telegram API; on 429 wait the time Telegram asks for and retry."""
    import time
    for i in range(attempts):
        try:
            r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN.strip()}/{method}",
                              timeout=900, **kw)
        except Exception as e:
            print(f"::warning::Telegram failed: {e}")
            return None
        if r.status_code == 429:
            wait = r.json().get("parameters", {}).get("retry_after", 30) + 5
            print(f"Telegram rate limit - waiting {wait}s (attempt {i + 1}/{attempts})")
            time.sleep(wait)
            for f in (kw.get("files") or {}).values():
                f[1].seek(0)
            continue
        if not r.ok:
            print(f"::warning::Telegram refused the message: {r.status_code} {r.text}")
        return r
    print("::warning::Telegram still rate-limited after all retries.")
    return None


def run_url():
    s = os.environ.get("GITHUB_SERVER_URL", "")
    r = os.environ.get("GITHUB_REPOSITORY", "")
    i = os.environ.get("GITHUB_RUN_ID", "")
    return f"{s}/{r}/actions/runs/{i}" if r else "(local run)"


def parse(text):
    for f in FORMATS:
        try:
            return datetime.strptime(text.strip(), f)
        except ValueError:
            pass
    return None


def fmt(dt):
    return dt.strftime("%d/%m/%Y %H:%M:%S")


def fail(msg):
    tg(f"❌ Order NOT placed.\n{msg}\n\nRun details (screenshots under Artifacts):\n{run_url()}")
    sys.exit(1)


def main():
    f_in = os.environ.get("FROM_INPUT", "").strip()
    u_in = os.environ.get("UNTIL_INPUT", "").strip()
    fdt = udt = None

    if f_in or u_in:
        if not (f_in and u_in):
            fail("Fill BOTH From and To, or leave both empty to order yesterday.")
        fdt, udt = parse(f_in), parse(u_in)
        if fdt is None or udt is None:
            fail("Dates must be DD/MM/YYYY hh:mm:ss, e.g. 16/11/2026 16:30:00\n"
                 f"You entered: '{f_in}' and '{u_in}'")
        err = ofc.check_window(fdt, udt)
        if err:
            fail(f"⚠️ {err}\nYou asked: {fmt(fdt)} → {fmt(udt)} UTC")

    daily = fdt is None
    if daily:
        from datetime import timedelta
        target = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
        done = ORDERED_DAYS.read_text().split() if ORDERED_DAYS.exists() else []
        if target in done:
            print(f"Daily order for {target} was already placed earlier today - nothing to do.")
            return

    try:
        ofc.run(show=False, target_day=None, from_dt=fdt, until_dt=udt)
    except SystemExit as e:
        if e.code not in (None, 0):
            fail(str(e.code))

    last = ofc.LOG_DIR / "last_order.txt"
    parts = [p.strip() for p in last.read_text().split(",")] if last.exists() else []
    order_id, label, f_s, u_s = (parts + ["", "", "", ""])[:4]
    if not order_id.isdigit():
        fail(f"Order went through the pages but no order id was found ('{order_id}'). "
             "Check Order Status on the EUMETSAT site.")

    if daily:
        with open(ORDERED_DAYS, "a", encoding="utf-8") as fh:
            fh.write(label + "\n")

    placed = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with open(PENDING, "a", encoding="utf-8") as fh:
        fh.write(f"{order_id},{label},{f_s},{u_s},{placed}\n")

    count = ""
    for line in reversed(ofc.LOG_FILE.read_text(encoding="utf-8").splitlines()):
        m = re.search(r"Products: (\d+)", line)
        if m:
            count = m.group(1)
            break

    rng = f"{fmt(datetime.strptime(f_s, '%Y-%m-%d %H:%M:%S'))} → " \
          f"{fmt(datetime.strptime(u_s, '%Y-%m-%d %H:%M:%S'))} UTC"
    tg(f"✅ Order placed\nOrder ID: {order_id}\nDate range: {rng}\n"
       f"Products: {count}\n\nI'll send the ZIP here when EUMETSAT delivers "
       "(checked at 09:30 IST, then every 3 hours).")


if __name__ == "__main__":
    main()
