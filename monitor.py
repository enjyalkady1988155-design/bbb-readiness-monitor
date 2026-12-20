#!/usr/bin/env python3
"""BBB Readiness Monitor — lightweight, offline/local, zero-budget.

Python stdlib only. No server, no Docker, no paid APIs.
Checks public URLs: HTTP status, response time, expected keyword,
SSL certificate expiry (HTTPS). Keeps a local JSONL history, detects
state changes (up / degraded / down), drafts an alert text.

IMPORTANT: there is deliberately NO send function in this file.
Alerts are drafts only; sending is disabled by design and must be
done manually by the owner after review.

All timestamps are shown in Africa/Cairo with UTC alongside
(timezone fix: never naive local time).
"""
from __future__ import annotations

import argparse
import html
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

CAIRO = ZoneInfo("Africa/Cairo")
USER_AGENT = "BBB-Readiness-Monitor/1.0 (manual pilot check)"


# ---------------------------------------------------------------- time
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def format_dual(dt_utc: datetime) -> str:
    """'2026-12-20 02:19:10 Africa/Cairo (UTC+02:00) | 2026-12-20 00:19:10 UTC'"""
    if dt_utc.tzinfo is None:
        raise ValueError("naive datetime refused: timestamps must carry a timezone")
    cairo = dt_utc.astimezone(CAIRO)
    offset = cairo.strftime("%z")
    offset = f"UTC{offset[:3]}:{offset[3:]}"
    return (
        f"{cairo:%Y-%m-%d %H:%M:%S} Africa/Cairo ({offset}) | "
        f"{dt_utc.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S} UTC"
    )


# ---------------------------------------------------------------- model
@dataclass
class Target:
    name: str
    url: str
    keyword: str | None = None          # expected text in body (optional)
    timeout_s: float = 10.0
    slow_ms: int = 3000                 # above this -> degraded
    cert_warn_days: int = 14            # cert expiring sooner -> degraded


@dataclass
class Result:
    name: str
    url: str
    state: str                          # up | degraded | down
    score: int                          # 0..100 readiness
    status: int | None
    response_ms: int | None
    keyword_found: bool | None
    cert_expires: str | None            # ISO date (UTC) or None
    cert_days_left: int | None
    reasons: list[str] = field(default_factory=list)
    checked_at_utc: str = ""
    checked_at_display: str = ""


# ---------------------------------------------------------------- checks
def parse_cert_not_after(value: str) -> datetime:
    """Parse OpenSSL notAfter, e.g. 'Jan  5 12:00:00 2027 GMT' -> aware UTC."""
    dt = datetime.strptime(value.strip(), "%b %d %H:%M:%S %Y %Z")
    return dt.replace(tzinfo=timezone.utc)


def cert_expiry(host: str, port: int = 443, timeout_s: float = 10.0) -> datetime:
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout_s) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
    return parse_cert_not_after(cert["notAfter"])


def classify(status, response_ms, keyword_found, cert_days_left, target: Target,
             error: str | None, cert_error: str | None = None) -> tuple[str, int, list[str]]:
    """Pure classification so it is fully unit-testable."""
    reasons: list[str] = []
    if error:
        return "down", 0, [f"unreachable: {error}"]
    score = 100
    state = "up"
    if status is None or status >= 500:
        return "down", 0, [f"HTTP {status}"]
    if status >= 400:
        state, score = "degraded", score - 40
        reasons.append(f"HTTP {status}")
    elif status >= 300:
        score -= 5
        reasons.append(f"redirect HTTP {status} (not followed to final page check)")
    if keyword_found is False:
        state, score = "degraded", score - 35
        reasons.append(f"expected keyword not found: {target.keyword!r}")
    if response_ms is not None and response_ms > target.slow_ms:
        state, score = "degraded", score - 20
        reasons.append(f"slow: {response_ms}ms > {target.slow_ms}ms")
    if cert_days_left is not None:
        if cert_days_left < 0:
            state, score = "down", 0
            reasons.append("SSL certificate expired")
        elif cert_days_left <= target.cert_warn_days:
            state, score = "degraded", score - 25
            reasons.append(f"SSL certificate expires in {cert_days_left} day(s)")
    if cert_error:
        # Page answered but cert could not be verified from here (e.g.
        # proxy-only network): degraded, never down on this alone.
        state, score = "degraded", score - 15
        reasons.append(f"SSL expiry not verified: {cert_error}")
    return state, max(0, min(100, score)), reasons


def check_target(target: Target) -> Result:
    started = time.monotonic()
    status = None
    keyword_found = None
    error = None
    req = urllib.request.Request(target.url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=target.timeout_s) as resp:
            status = resp.status
            body = resp.read(512_000).decode("utf-8", errors="ignore")
            if target.keyword:
                keyword_found = target.keyword.lower() in body.lower()
    except urllib.error.HTTPError as exc:      # 4xx/5xx still a real answer
        status = exc.code
        try:
            body = exc.read(512_000).decode("utf-8", errors="ignore")
            if target.keyword:
                keyword_found = target.keyword.lower() in body.lower()
        except Exception:
            pass
    except Exception as exc:                    # DNS / connect / TLS / timeout
        error = f"{type(exc).__name__}: {exc}"
    response_ms = int((time.monotonic() - started) * 1000)

    cert_expires = None
    cert_days_left = None
    cert_error = None
    parsed = urlparse(target.url)
    if parsed.scheme == "https" and parsed.hostname and not error:
        try:
            expiry = cert_expiry(parsed.hostname, parsed.port or 443, target.timeout_s)
            cert_expires = expiry.date().isoformat()
            cert_days_left = (expiry - now_utc()).days
        except Exception as exc:
            cert_error = f"{type(exc).__name__}: {exc}"

    state, score, reasons = classify(
        status, response_ms if not error else None, keyword_found,
        cert_days_left, target, error, cert_error)
    checked = now_utc()
    return Result(
        name=target.name, url=target.url, state=state, score=score,
        status=status, response_ms=None if error else response_ms,
        keyword_found=keyword_found, cert_expires=cert_expires,
        cert_days_left=cert_days_left, reasons=reasons,
        checked_at_utc=checked.isoformat(),
        checked_at_display=format_dual(checked),
    )


# ---------------------------------------------------------------- history
def append_history(path: Path, results: list[Result]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")


def last_states(path: Path) -> dict[str, str]:
    """Last recorded state per target name (before the current run)."""
    states: dict[str, str] = {}
    if not path.exists():
        return states
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            states[rec["name"]] = rec["state"]
        except (json.JSONDecodeError, KeyError):
            continue
    return states


def detect_changes(previous: dict[str, str], results: list[Result]) -> list[dict]:
    changes = []
    for r in results:
        old = previous.get(r.name)
        if old is not None and old != r.state:
            changes.append({"name": r.name, "from": old, "to": r.state})
    return changes


# ---------------------------------------------------------------- alert draft
def alert_draft(result: Result, change: dict | None = None) -> str:
    """Draft text only. Nothing in this program sends it anywhere."""
    head = "🚨 تنبيه جاهزية (مسودة — لم يُرسل)" if result.state != "up" \
        else "✅ عاد للعمل (مسودة — لم يُرسل)"
    lines = [head, f"الخدمة: {result.name}", f"الرابط: {result.url}",
             f"الحالة: {result.state} | الدرجة: {result.score}/100"]
    if change:
        lines.append(f"تغيّرت الحالة: {change['from']} ← {change['to']}")
    if result.reasons:
        lines.append("الأسباب: " + "؛ ".join(result.reasons))
    lines.append(f"وقت الفحص: {result.checked_at_display}")
    return "\n".join(lines)


# ---------------------------------------------------------------- HTML report
_STATE_AR = {"up": ("يعمل", "#137333"), "degraded": ("متدهور", "#b06000"),
             "down": ("متوقف", "#b3261e")}


def render_html(results: list[Result], changes: list[dict]) -> str:
    generated = format_dual(now_utc())
    cards = []
    for r in results:
        label, color = _STATE_AR[r.state]
        rows = [
            ("الحالة", f'<b style="color:{color}">{label} ({r.state})</b>'),
            ("درجة الجاهزية", f"{r.score}/100"),
            ("HTTP", str(r.status) if r.status is not None else "—"),
            ("زمن الاستجابة", f"{r.response_ms} ms" if r.response_ms is not None else "—"),
            ("الكلمة المتوقعة",
             "—" if r.keyword_found is None else ("موجودة" if r.keyword_found else "غير موجودة")),
            ("انتهاء شهادة SSL",
             f"{r.cert_expires} (متبقٍ {r.cert_days_left} يوم)" if r.cert_expires else "—"),
            ("وقت الفحص", html.escape(r.checked_at_display)),
        ]
        if r.reasons:
            rows.append(("ملاحظات", html.escape("؛ ".join(r.reasons))))
        trs = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows)
        cards.append(
            f'<section class="card"><h2>{html.escape(r.name)}</h2>'
            f'<p class="url" dir="ltr">{html.escape(r.url)}</p>'
            f"<table>{trs}</table></section>")
    change_html = ""
    if changes:
        items = "".join(
            f"<li>{html.escape(c['name'])}: {c['from']} ← {c['to']}</li>"
            for c in changes)
        change_html = f'<section class="card"><h2>تغيّرات الحالة</h2><ul>{items}</ul></section>'
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BBB Readiness Monitor — تقرير الجاهزية</title>
<style>
body{{font-family:system-ui,sans-serif;margin:0;padding:16px;background:#f6f7f9;color:#1a1a1a}}
h1{{font-size:20px}} h2{{font-size:17px;margin:0 0 4px}}
.card{{background:#fff;border:1px solid #ddd;border-radius:12px;padding:14px;margin:12px 0}}
.url{{color:#555;font-size:13px;word-break:break-all;text-align:left}}
table{{width:100%;border-collapse:collapse;font-size:15px}}
td{{padding:6px 4px;border-top:1px solid #eee;vertical-align:top}}
td:first-child{{color:#555;width:38%}}
.meta{{color:#555;font-size:13px}}
</style></head><body>
<h1>BBB Readiness Monitor — تقرير الجاهزية</h1>
<p class="meta">تولّد: {html.escape(generated)}<br>
تقرير محلي ثابت — لم يُنشر، ولم يُرسل أي تنبيه.</p>
{change_html}
{''.join(cards)}
</body></html>
"""


# ---------------------------------------------------------------- CLI
def load_targets(config_path: Path) -> list[Target]:
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return [Target(**item) for item in data["targets"]]


def run(targets: list[Target], history_path: Path, report_path: Path | None) -> dict:
    previous = last_states(history_path)
    results = [check_target(t) for t in targets]
    changes = detect_changes(previous, results)
    append_history(history_path, results)
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(render_html(results, changes), encoding="utf-8")
    drafts = [alert_draft(r, next((c for c in changes if c["name"] == r.name), None))
              for r in results if r.state != "up"
              or any(c["name"] == r.name for c in changes)]
    return {"results": [asdict(r) for r in results], "changes": changes,
            "alert_drafts": drafts}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="BBB Readiness Monitor (local, zero-budget)")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--history", default="history.jsonl")
    ap.add_argument("--report", default="report.html")
    args = ap.parse_args(argv)
    out = run(load_targets(Path(args.config)), Path(args.history), Path(args.report))
    for r in out["results"]:
        print(f"{r['name']}: {r['state']} score={r['score']} http={r['status']} "
              f"{r['response_ms']}ms cert={r['cert_expires']} | {r['checked_at_display']}")
        for reason in r["reasons"]:
            print(f"  - {reason}")
    for c in out["changes"]:
        print(f"CHANGE {c['name']}: {c['from']} -> {c['to']}")
    for d in out["alert_drafts"]:
        print("\n--- alert draft (NOT sent) ---\n" + d)
    print(f"\nReport: {args.report} | History: {args.history}")
    return 0 if all(r["state"] == "up" for r in out["results"]) else 2


if __name__ == "__main__":
    sys.exit(main())
