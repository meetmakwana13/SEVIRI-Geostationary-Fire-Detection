"""
Cloud fetch step (runs at 09:30 IST, then every 3 hours, on GitHub Actions, no PC needed).

For every order in pending_orders.txt it checks ONCE whether EUMETSAT has
delivered it. If yes: download .tar, extract the .NAT files, zip them, send the
ZIP to Telegram ("Order completed - order id - date range"), and remove the
order from the pending list. Orders not delivered within 7 days are dropped
with a warning.

  python cloud_fetch.py            -> process the pending list
  python cloud_fetch.py 4893854    -> also fetch this specific order id now
"""

import os
import re
import sys
import shutil
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

USERNAME = os.environ.get("EUMETSAT_USER", "")
PASSWORD = os.environ.get("EUMETSAT_PASS", "")
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

PENDING = Path("pending_orders.txt")
WORK = Path("work")
KEEP_DAYS = 7
TG_LIMIT_MB = 49


def run_url():
    s = os.environ.get("GITHUB_SERVER_URL", "")
    r = os.environ.get("GITHUB_REPOSITORY", "")
    i = os.environ.get("GITHUB_RUN_ID", "")
    return f"{s}/{r}/actions/runs/{i}" if r else "(local run)"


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


def tg_file(path, caption):
    size_mb = path.stat().st_size / 1e6
    if size_mb > TG_LIMIT_MB or not (TG_TOKEN and TG_CHAT):
        tg(f"{caption}\n\nThe ZIP is {size_mb:.0f} MB - too big for Telegram (50 MB limit). "
           f"Download it from this run's Artifacts (kept 7 days):\n{run_url()}")
        return
    with open(path, "rb") as f:
        r = tg_call("sendDocument",
                    data={"chat_id": TG_CHAT.strip(), "caption": caption[:1000]},
                    files={"document": (path.name, f)})
    if r is None or not r.ok:
        tg(f"{caption}\n\nCould not send the ZIP ({r.status_code if r is not None else 'no response'}). "
           f"Download it from this run's Artifacts:\n{run_url()}")


def fmt(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M:%S")
    except Exception:
        return s


def try_fetch(session, order_id, label):
    """Return (zip_path, n_files) if delivered, None if not yet."""
    base = f"https://archive.eumetsat.int/umarf-gwt/onlinedownload/{USERNAME}/{order_id}/"
    r = session.get(base, timeout=60)
    if r.status_code in (401, 403):
        raise RuntimeError(f"EUMETSAT authentication failed ({r.status_code}) - "
                           "check the EUMETSAT_USER / EUMETSAT_PASS secrets.")
    if r.status_code != 200:
        return None
    tars = sorted(set(re.findall(r'href="([^"]*?\.tar)"', r.text)))
    if not tars:
        return None

    out = WORK / label
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for name in tars:
        url = name if name.startswith("http") else base + name.lstrip("/")
        local = out / Path(name).name
        print(f"Downloading {url}")
        with session.get(url, stream=True, timeout=900) as resp:
            resp.raise_for_status()
            with open(local, "wb") as fh:
                shutil.copyfileobj(resp.raw, fh)
        with tarfile.open(local) as t:
            for m in t.getmembers():
                if not m.isfile():
                    continue
                fname = Path(m.name).name
                if fname.lower().endswith((".htm", ".html", ".txt")):
                    continue
                with t.extractfile(m) as src, open(out / fname, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                n += 1
        local.unlink()
    if n == 0:
        raise RuntimeError("Order delivered but contained no product files.")
    zip_path = shutil.make_archive(str(WORK / f"FIRC_{label}_order{order_id}"), "zip",
                                   root_dir=out)
    shutil.rmtree(out)
    return Path(zip_path), n


def main():
    if not USERNAME or not PASSWORD:
        sys.exit("EUMETSAT_USER / EUMETSAT_PASS secrets are missing.")
    WORK.mkdir(exist_ok=True)

    lines = PENDING.read_text(encoding="utf-8").splitlines() if PENDING.exists() else []
    header = [l for l in lines if l.startswith("#")]
    entries = [l for l in lines if l.strip() and not l.startswith("#")]

    manual = sys.argv[1].strip() if len(sys.argv) > 1 and sys.argv[1].strip() else None
    if manual and not manual.isdigit():
        sys.exit(f"Order id must be a number, got '{manual}'.")
    pending_ids = {e.split(",")[0].strip() for e in entries}
    todo = list(entries)
    if manual and manual not in pending_ids:
        todo.append(f"{manual},{manual},,,")

    if not todo:
        print("No pending orders.")
        return

    session = requests.Session()
    session.auth = HTTPBasicAuth(USERNAME, PASSWORD)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    keep = []

    for line in todo:
        oid, label, f_s, u_s, placed = ([p.strip() for p in line.split(",")] + [""] * 5)[:5]
        persistent = oid in pending_ids
        try:
            res = try_fetch(session, oid, label or oid)
        except Exception as e:
            tg(f"⚠️ Problem fetching order {oid}: {e}\n{run_url()}")
            if persistent:
                keep.append(line)
            continue

        if res:
            zp, n = res
            caption = (f"✅ Order completed\nOrder ID: {oid}\n"
                       + (f"Date range: {fmt(f_s)} → {fmt(u_s)} UTC\n" if f_s else "")
                       + f"Files: {n}")
            tg_file(zp, caption)
            continue

        print(f"Order {oid} not delivered yet.")
        if not persistent:
            tg(f"Order {oid} is not delivered yet (or does not exist). Try again later.")
            continue
        try:
            age = now - datetime.strptime(placed, "%Y-%m-%d %H:%M:%S")
        except Exception:
            age = timedelta(0)
        if age > timedelta(days=KEEP_DAYS):
            tg(f"⚠️ Order {oid} still not delivered after {KEEP_DAYS} days - "
               "dropped from the watch list. Check Order Status on the EUMETSAT site.")
        else:
            keep.append(line)

    PENDING.write_text("\n".join(header + keep) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
