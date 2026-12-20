![BBB Readiness Monitor](banner.svg)

# BBB Readiness Monitor

Zero-cost uptime/change monitor for up to 5 public URLs, with history and an HTML report.

## The problem
Small businesses cannot justify paid monitoring, yet a silently broken booking/contact page costs them customers.

## What was built
A Python monitor (stdlib) that checks public URLs on a schedule (GitHub Actions workflow template in `docs/monitor-workflow.yml.txt`), records history, detects changes/downtime and renders an HTML report. No SMS/SLA claims; alerting is report-based.

## Tech
Python (stdlib only), GitHub Actions, HTML report

## Tests / verification
Automated tests: 19/19 passing (recorded 2026-12-20).

## Status (honest)
Working pilot kit. Pre-revenue. Repository exists on this account; code upload pending repository selection in the GitHub App.

## Privacy note
This repository contains no client data, no prospect lists, no credentials and no personal contact details. Demo/sample data is synthetic.

---
Part of the portfolio of **Enjy Alkady** — AI operations & automation for small businesses (Egypt / GCC). More projects: https://github.com/enjyalkady1988155-design
