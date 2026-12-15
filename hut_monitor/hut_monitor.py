#!/usr/bin/env python3
"""
Watch the Spearhead Huts (Kees and Claire Hut) Cloudbeds booking page for
open Friday and Saturday nights, and tell you when one opens up.

Run it on your own computer: the booking site blocks cloud servers.

Usage:
    python hut_monitor.py                 # check once, notify on new openings
    python hut_monitor.py --every 30      # keep running, check every 30 minutes
    python hut_monitor.py --days 90       # look 90 days ahead (club members)
    python hut_monitor.py --show          # use a visible browser window
    python hut_monitor.py --debug         # save page text/screenshots per date

See README.md for setup.
"""

import argparse
import datetime as dt
import json
import os
import platform
import re
import smtplib
import subprocess
import sys
import time
from email.message import EmailMessage
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

BOOKING_URL = "https://hotels.cloudbeds.com/en/reservation/7cNBuE"
CURRENCY = "cad"

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / "state.json"
DEBUG_DIR = HERE / "debug"

# Text the Cloudbeds booking engine shows (from its en-US strings).
NO_AVAIL = [
    "there's no availability for the specified dates",
    "there’s no availability for the specified dates",
    "no vacancies",
]
AVAIL = ["available rooms", "book now", "add to cart", "select accommodation"]
SOLD_OUT = ["sold out", "none available"]


def weekend_nights(days_ahead, nights):
    """Yield (checkin, checkout, label) for each Fri/Sat night in the window."""
    today = dt.date.today()
    end = today + dt.timedelta(days=days_ahead)
    d = today
    while d <= end:
        if nights in ("fri", "both", "weekend") and d.weekday() == 4:  # Friday
            if nights == "weekend":
                yield d, d + dt.timedelta(days=2), f"Fri {d:%b %d} - Sun {d + dt.timedelta(days=2):%b %d} (2 nights)"
            else:
                yield d, d + dt.timedelta(days=1), f"Fri {d:%b %d} night"
        if nights in ("sat", "both") and d.weekday() == 5:  # Saturday
            yield d, d + dt.timedelta(days=1), f"Sat {d:%b %d} night"
        d += dt.timedelta(days=1)


def classify(text):
    t = text.lower()
    if any(s in t for s in NO_AVAIL):
        return "full"
    if any(s in t for s in AVAIL):
        # Page lists rooms; make sure they aren't all "Sold Out".
        book_now = t.count("book now") + t.count("add to cart")
        if book_now == 0 and any(s in t for s in SOLD_OUT):
            return "full"
        return "open"
    return "unknown"


def check_date(page, checkin, checkout, debug):
    url = (f"{BOOKING_URL}?currency={CURRENCY}"
           f"&checkin={checkin:%Y-%m-%d}&checkout={checkout:%Y-%m-%d}")
    captured = []
    if debug:
        def on_resp(r):
            if "hotels.cloudbeds.com/booking/" in r.url:
                try:
                    captured.append({"url": r.url, "status": r.status, "body": r.text()[:20000]})
                except Exception:
                    pass
        page.on("response", on_resp)

    page.goto(url, wait_until="domcontentloaded", timeout=60000)

    # Wait until the page says either "available" or "no availability".
    status, text = "unknown", ""
    deadline = time.time() + 40
    while time.time() < deadline:
        page.wait_for_timeout(1500)
        try:
            text = page.inner_text("body")
        except Exception:
            continue
        status = classify(text)
        if status != "unknown":
            # Give room cards a moment to finish rendering, then re-read.
            page.wait_for_timeout(1500)
            text = page.inner_text("body")
            status = classify(text)
            break
        if "something went wrong" in text.lower():
            status = "error"
            break

    if debug:
        page.remove_listener("response", on_resp)
        DEBUG_DIR.mkdir(exist_ok=True)
        stem = DEBUG_DIR / f"{checkin:%Y-%m-%d}_{checkout:%Y-%m-%d}"
        stem.with_suffix(".txt").write_text(f"{url}\nstatus={status}\n\n{text}")
        page.screenshot(path=str(stem.with_suffix(".png")), full_page=True)
        stem.with_suffix(".json").write_text(json.dumps(captured, indent=1))

    return status, url


def notify(title, body):
    print(f"\n*** {title} ***\n{body}\n")
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.run(["osascript", "-e",
                            f'display notification {json.dumps(body[:200])} with title {json.dumps(title)} sound name "Glass"'],
                           check=False)
        elif system == "Linux":
            subprocess.run(["notify-send", title, body[:300]], check=False)
        elif system == "Windows":
            ps = ("[reflection.assembly]::loadwithpartialname('System.Windows.Forms') | Out-Null;"
                  "$n=New-Object System.Windows.Forms.NotifyIcon;$n.Icon=[System.Drawing.SystemIcons]::Information;"
                  f"$n.Visible=$true;$n.ShowBalloonTip(10000,{json.dumps(title)},{json.dumps(body[:200])},'Info');Start-Sleep 11")
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps])
    except FileNotFoundError:
        pass

    # Optional email: set HUT_SMTP_HOST, HUT_SMTP_USER, HUT_SMTP_PASS, HUT_EMAIL_TO
    host = os.environ.get("HUT_SMTP_HOST")
    to = os.environ.get("HUT_EMAIL_TO")
    if host and to:
        msg = EmailMessage()
        msg["Subject"] = title
        msg["From"] = os.environ.get("HUT_SMTP_USER", to)
        msg["To"] = to
        msg.set_content(body)
        try:
            with smtplib.SMTP(host, int(os.environ.get("HUT_SMTP_PORT", "587"))) as s:
                s.starttls()
                if os.environ.get("HUT_SMTP_USER"):
                    s.login(os.environ["HUT_SMTP_USER"], os.environ["HUT_SMTP_PASS"])
                s.send_message(msg)
        except Exception as e:
            print(f"Email failed: {e}")


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except Exception:
        return {}


def run_once(args):
    state = load_state()
    prev_open = set(state.get("open", []))
    now_open, results = [], []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.show,
                                    executable_path=os.environ.get("HUT_CHROMIUM_PATH") or None)
        ctx = browser.new_context(locale="en-CA", timezone_id="America/Vancouver")
        page = ctx.new_page()
        for checkin, checkout, label in weekend_nights(args.days, args.nights):
            try:
                status, url = check_date(page, checkin, checkout, args.debug)
            except PWTimeout:
                status, url = "error", ""
            results.append((label, status))
            print(f"{dt.datetime.now():%H:%M} {label:<36} {status}")
            if status == "open":
                now_open.append(f"{checkin}|{checkout}|{label}|{url}")
            time.sleep(args.pause)
        browser.close()

    statuses = [s for _, s in results]
    if statuses and all(s in ("unknown", "error") for s in statuses):
        print("\nCould not read any dates. Re-run with --show --debug and look in the debug/ folder.")

    new = [o for o in now_open if o not in prev_open]
    if new:
        lines = [f"{o.split('|')[2]}\n  {o.split('|')[3]}" for o in new]
        notify(f"Spearhead hut: {len(new)} weekend night(s) open", "\n".join(lines))
    elif now_open:
        print(f"\n{len(now_open)} open night(s), already notified.")
    else:
        print("\nNo open weekend nights.")

    STATE_FILE.write_text(json.dumps({"checked": dt.datetime.now().isoformat(timespec="seconds"),
                                      "open": now_open}, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=60, help="how many days ahead to check (default 60)")
    ap.add_argument("--nights", choices=["both", "fri", "sat", "weekend"], default="both",
                    help="both = Fri and Sat nights separately (default); weekend = Fri-Sun 2-night stays")
    ap.add_argument("--every", type=float, default=0, help="repeat every N minutes (default: run once)")
    ap.add_argument("--pause", type=float, default=3, help="seconds between date checks (default 3)")
    ap.add_argument("--show", action="store_true", help="show the browser window")
    ap.add_argument("--debug", action="store_true", help="save page text, screenshot and API responses per date")
    ap.add_argument("--test-notify", action="store_true", help="send a test notification and exit")
    args = ap.parse_args()

    if args.test_notify:
        notify("Spearhead hut monitor", "Test notification: it works.")
        return

    while True:
        try:
            run_once(args)
        except Exception as e:
            print(f"Check failed: {e}", file=sys.stderr)
        if not args.every:
            break
        print(f"Next check in {args.every:g} min.\n")
        time.sleep(args.every * 60)


if __name__ == "__main__":
    main()
