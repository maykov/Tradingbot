# Spearhead hut weekend monitor

Checks the Kees and Claire Hut booking page
(https://hotels.cloudbeds.com/en/reservation/7cNBuE) for open Friday and
Saturday nights and notifies you when a new one opens.

Run it on your own computer. The booking site blocks cloud servers.

## Setup (once)

```bash
cd hut_monitor
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

## First run: check that it reads the page

```bash
python hut_monitor.py --show --debug
```

Each date should print `open` or `full`. If you see `unknown` or `error`,
look in the `debug/` folder (page text, screenshot and raw responses for
each date) and send me those files so I can adjust the script.

`python hut_monitor.py --test-notify` checks that notifications pop up.

## Options

| Flag | Meaning |
|---|---|
| `--days 90` | Look further ahead (default 60; 90 for BCMC/ACC members) |
| `--nights weekend` | Check Fri-Sun 2-night stays instead of Fri and Sat nights separately |
| `--nights fri` / `sat` | Only Friday or only Saturday nights |
| `--every 30` | Keep running and check every 30 minutes |
| `--show` | Visible browser window (try this if headless gets blocked) |
| `--debug` | Save page text and screenshots per date |

You're only notified about nights that became open since the last check
(tracked in `state.json`).

## Running it periodically

Simplest: leave it running in a terminal with `--every 30`.

Or schedule a single check:

- **macOS / Linux (cron)**: `crontab -e`, then add
  `*/30 * * * * cd /path/to/hut_monitor && .venv/bin/python hut_monitor.py >> monitor.log 2>&1`
  (macOS desktop notifications from cron can be unreliable; use email or `--every`.)
- **Windows**: Task Scheduler, run `.venv\Scripts\python.exe hut_monitor.py`
  in the `hut_monitor` folder every 30 minutes.

Please don't check more often than every 15-30 minutes.

## Email alerts (optional)

Set these environment variables, for example with a Gmail app password:

```
HUT_SMTP_HOST=smtp.gmail.com
HUT_SMTP_PORT=587
HUT_SMTP_USER=you@gmail.com
HUT_SMTP_PASS=your-app-password
HUT_EMAIL_TO=you@gmail.com
```
