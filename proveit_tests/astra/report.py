"""Render one verification result for terminals, automation or a browser."""

import json
from dataclasses import asdict
from html import escape

from .client import DEFAULT_MODEL
from .models import WatchVerifyReport


def to_dict(report: WatchVerifyReport) -> dict:
    data = asdict(report)
    data["claims_source"] = report.claims_source or report.mode
    return data


def format_json(report: WatchVerifyReport) -> str:
    return json.dumps(to_dict(report), ensure_ascii=False, indent=2)


def _timestamp(seconds):
    minutes, tenths = divmod(round(seconds * 10), 600)
    return f"{minutes:02d}:{tenths / 10:04.1f}"


def _observations(claim):
    if claim.observed_in_audio:
        yield "Audio", claim.observed_in_audio
    if claim.observed_on_screen:
        yield "Screen", claim.observed_on_screen


def _summary(report):
    audit, run = report.evidence.proveit, report.evidence.tests
    parts = ["ProveIt " + (audit.verdict if audit else "unavailable")]
    if run:
        for key in ("passed", "failed", "errors", "skipped", "total", "exit_code"):
            if getattr(run, key) is not None:
                parts.append(f"{key}={getattr(run, key)}")
    else:
        parts.append("No runner evidence")
    return " · ".join(parts)


def _findings(report):
    if report.evidence.proveit:
        for f in report.evidence.proveit.findings:
            yield (f"{f.get('file') or 'command'}:{f.get('line') or 0}", f["rule"],
                   ("Waived · " if f.get("waived") else "") + str(f.get("detail", "")))


def format_text(report: WatchVerifyReport) -> str:
    source = report.claims_source or report.mode
    lines = [f"Astra Watch & Verify  [{report.verdict}]  {report.model} · {source}",
             _summary(report)]
    for result in report.claims:
        claim = result.claim
        lines.append(f"\n{_timestamp(claim.timestamp_seconds)}  [{result.verdict}]  {claim.claim_text}")
        lines.extend(f"  Astra ({label.lower()})  {value}" for label, value in _observations(claim))
        lines.append(f"  Evidence  {result.reason}")
    if not report.claims:
        lines.append("No claims extracted.")
    if report.evidence.proveit and report.evidence.proveit.findings:
        lines.append("\nProveIt findings")
        for location, rule, detail in _findings(report):
            lines.append(f"  {location}  {rule}  {detail}".rstrip())
    return "\n".join(lines)


_STYLE = """
*{box-sizing:border-box}
body{background:#0b1018;color:#e4ecf6;font:16px/1.55 system-ui,sans-serif;margin:0}
main{max-width:1080px;margin:auto;padding:5vw 4vw}
h1,h2,h3,p{margin:0 0 .65em}
h1{font-size:clamp(1.8rem,5vw,3.4rem);letter-spacing:-.045em}
h2{font-size:1.2rem}
h3,small{color:#9bc7fa;font-size:.78rem;letter-spacing:.08em;text-transform:uppercase}
header,article,section{margin-bottom:1.2rem}
article,section{background:#131e2d;border:1px solid #29384c;border-radius:14px;padding:1.4rem}
time,code{font: .94rem ui-monospace,monospace;color:#a6d7ff}
b{display:inline-block;border-radius:2rem;padding:.25em .85em;font:bold .82rem/1.6 system-ui;
letter-spacing:.05em;background:#ffdc91;color:#402900;vertical-align:middle}
.MISMATCH{background:#ffaaa8;color:#490811}.VERIFIED{background:#85e6c1;color:#04392b}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:1.6rem}
.grid div+div{border-left:1px solid #384a61;padding-left:1.6rem}
p,td{color:#c6d4e6;overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse;text-align:left}
td,th{padding:.7em;border-bottom:1px solid #34445b}
section{overflow:auto}
@media(max-width:720px){.grid{display:block}.grid div+div{padding:0;border:0}article{padding:1rem}}
"""


def format_html(report: WatchVerifyReport) -> str:
    def badge(value):
        return f'<b class="{escape(value)}">{escape(value)}</b>'

    model = "GPT-6.3 Astra" if report.model == DEFAULT_MODEL else escape(report.model)
    cards = []
    for result in report.claims:
        claim = result.claim
        observations = "".join(f"<p><strong>{label}</strong> · {escape(text)}</p>"
                               for label, text in _observations(claim))
        cards.append(f"""
<article>
<p><time>{_timestamp(claim.timestamp_seconds)}</time> &nbsp; {badge(result.verdict)}</p>
<div class="grid">
<div><h3>Agent Demo ({model})</h3><h2>{escape(claim.claim_text)}</h2>{observations}</div>
<div><h3>Actual Evidence (ProveIt Tests + Test Suite)</h3><p>{escape(result.reason)}</p></div>
</div></article>""")
    rows = "".join(f"<tr><td><code>{escape(loc)}</code></td><td>{escape(rule)}</td>"
                   f"<td>{escape(detail)}</td></tr>" for loc, rule, detail in _findings(report))
    empty = "No findings" if report.evidence.proveit else "No audit supplied"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Astra Watch &amp; Verify · {escape(report.verdict)}</title><style>{_STYLE}</style></head>
<body><main><header><small>ProveIt Tests / {escape(report.claims_source or report.mode)} · {model}</small>
<h1>Astra Watch &amp; Verify {badge(report.verdict)}</h1>
<p>{escape(_summary(report))}</p></header>
{''.join(cards) or '<p>No claims extracted.</p>'}
<section><h2>ProveIt findings</h2>
<table><thead><tr><th>File:line</th><th>Rule</th><th>Detail</th></tr></thead>
<tbody>{rows or f'<tr><td colspan="3">{empty}</td></tr>'}</tbody></table></section>
</main></body></html>"""
