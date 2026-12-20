![BBB Readiness Monitor](banner.svg)

# BBB Readiness Monitor

![BBB Readiness Monitor demo](docs/screenshot.svg)

Zero-cost uptime/change monitor for up to 5 public URLs: HTTP status, response time, expected-keyword check and SSL certificate expiry, with local history, state-change detection and an HTML report. **Alert drafts only — there is deliberately no send function in this code.**

## What it does

Checks the pages a small business actually depends on (homepage, booking page, contact page) and scores each one 0–100 as `up`, `degraded` or `down`, with the exact reasons. A page that loads but lost its "Book now" text, or whose certificate expires in 5 days, is degraded — not silently "fine".

## The problem

Small businesses cannot justify paid monitoring, yet a silently broken booking/contact page costs them customers. The failure that matters is rarely a full outage; it is the page that still loads but no longer works.

## How it works

1. **Configure targets** — name, URL, optional expected keyword, timeout, slow threshold (default 3000 ms) and certificate warning window (default 14 days) in a JSON config.
2. **Check** — HTTP status, response time, keyword presence in the body, and SSL expiry for HTTPS targets.
3. **Classify** — pure, unit-tested scoring: 5xx/unreachable/expired cert = `down` (0); 4xx, missing keyword, slow response, expiring or unverifiable cert = `degraded` with points deducted and reasons listed.
4. **Remember** — every run appends to a local JSONL history; state changes versus the previous run are detected and reported.
5. **Report + draft** — a self-contained HTML report (Arabic RTL) and a ready-to-send alert *draft*. Sending stays a human action; timestamps are always shown in Africa/Cairo with UTC alongside, never naive local time.
6. **Schedule (optional)** — a GitHub Actions workflow template is included in `docs/monitor-workflow.yml.txt` (hourly cron, runs tests first, commits history/report). Copy it into `.github/workflows/` in your own repo to enable it.

## Quick start

Python 3, standard library only. No server, no paid APIs.

```bash
cp config.example.json config.json   # edit: your URLs + expected keywords
python3 monitor.py --config config.json --history history.jsonl --report report.html
echo $?   # 0 = every target up, 2 = at least one degraded/down
```

## Example output

Synthetic targets (classification verified by the test suite):

```text
Homepage: up score=100 http=200 182ms cert=2027-03-01 | 2026-12-20 02:00:00 Africa/Cairo (UTC+02:00) | 2026-12-20 00:00:00 UTC
Booking page: degraded score=65 http=200 412ms cert=2027-03-01 | ...
  - expected keyword not found: 'Book now'
Contact page: down score=0 http=503 96ms cert=None | ...
  - HTTP 503

Report: report.html | History: history.jsonl
```

## Features

- Keyword and SSL-expiry checks, not just "does it return 200"
- Explainable 0–100 readiness score with reasons per deduction
- History + state-change detection (up → degraded → down)
- Arabic RTL HTML report; dual Cairo/UTC timestamps
- No send function by design — a test asserts it does not exist
- Stdlib only, runs locally or on free GitHub Actions minutes

## Tech stack

Python 3 (stdlib only: `urllib`, `ssl`, `zoneinfo`, `unittest`), JSON config, JSONL history, HTML report, GitHub Actions template.

## Tests

19/19 passing, re-run 2026-12-20:

```bash
python3 -m unittest test_monitor -v
# Ran 19 tests in 1.051s — OK
```

Coverage includes classification (up/degraded/down, slow, keyword, cert expiring/expired/unverifiable), certificate-date parsing, Cairo timezone/DST handling, naive-datetime refusal, live checks against a local test server (200/404/500/closed port), history/change detection, and the no-send-function guarantee.

## Original vs ready-made

Honestly: if you need a public status page, many monitors, or SMS/phone alerting with an SLA, use a mature ready-made tool — open-source options like Upptime (GitHub Actions based) or a paid uptime service do that better than this. This monitor exists for the narrower job those tools overshoot: a handful of business-critical pages, checked for *content* (keyword) and certificate expiry as well as status, scored with reasons, reported in Arabic, with alert drafts a human approves — at zero cost and with no account, server or status page to maintain. It makes no SLA, SMS or multi-region claims.

## Status

Working pilot kit, pre-revenue. Scope is deliberately small (up to 5 public URLs); it is an add-on tool in the portfolio alongside [operations-dashboard](https://github.com/enjyalkady1988155-design/operations-dashboard) and [ze-outsourcing](https://github.com/enjyalkady1988155-design/ze-outsourcing).

## Privacy

This repository contains no client data, no credentials and no personal contact details. Example config and demo data use `example.com` only. History and reports are local files you control.

---
Part of the portfolio of **Enjy Alkady** — AI operations & automation for small businesses (Egypt / GCC). More projects: https://github.com/enjyalkady1988155-design
