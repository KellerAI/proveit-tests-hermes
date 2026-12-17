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


_VERDICTS = {"MISMATCH": "Mismatches", "VERIFIED": "Verified", "UNVERIFIED": "Unverified"}
_RUN_FIELDS = ("passed", "failed", "errors", "skipped", "total", "exit_code")

_STYLE = """
:root{
  color-scheme:light;
  --ink:#0F172A;--secondary:#475569;--muted:#64748B;--subtle:#F3F5F8;
  --line:1px solid #E4E7EC;
  --mono:"SFMono-Regular", "JetBrains Mono", ui-monospace, Menlo, Consolas, monospace;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{
  margin:0;background:#F8F9FB;color:var(--ink);overflow-wrap:anywhere;
  font:15px/1.5 Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-variant-numeric:tabular-nums;
}
main{width:min(1280px,92%);margin:36px auto 64px}
h1,h2,h3,h4,p,dl,dd,blockquote{margin:0}
h1{font-size:clamp(26px,3vw,38px);letter-spacing:-.045em;line-height:1.15}
h2{font-size:21px;letter-spacing:-.03em}
h3{font-size:16px;letter-spacing:-.02em}
p,dt,blockquote,td{color:var(--secondary)}
.panel{
  background:#FFFFFF;border:var(--line);border-radius:16px;
  box-shadow:0 1px 2px rgba(15,23,42,0.04), 0 6px 20px rgba(15,23,42,0.03);
}
.row{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.spread{justify-content:space-between}
header{padding:26px 30px;gap:20px}
.brand{display:flex;align-items:center;gap:18px;min-width:0}
.brand svg{flex:none;width:54px}
.eyebrow{font-size:14px;color:var(--secondary);font-weight:600;margin-bottom:5px}
header p{margin-top:7px}
.VERIFIED,[data-verdict="VERIFIED"],.PASS{
  --bg:#ECFDF5;--text:#047857;--edge:#A7F3D0;--dot:#10B981
}
.MISMATCH,[data-verdict="MISMATCH"],.BLOCK{
  --bg:#FEF2F2;--text:#B91C1C;--edge:#FECACA;--dot:#EF4444
}
.UNVERIFIED,[data-verdict="UNVERIFIED"],.WARN{
  --bg:#FFFBEB;--text:#B45309;--edge:#FDE68A;--dot:#F59E0B
}
b,time,.tag,.location{
  display:inline-flex;align-items:center;max-width:100%;gap:8px;border-radius:7px;
  padding:4px 9px;font-size:12px;line-height:1.45;background:var(--subtle);
  border:var(--line);color:var(--secondary)
}
b{border-radius:30px;letter-spacing:.035em;color:var(--text,var(--secondary));
  background:var(--bg,var(--subtle));border-color:var(--edge,#E4E7EC)}
b:before,.legend span:before{content:"";width:8px;height:8px;border-radius:50%;
  background:var(--dot,var(--muted));flex:none}
header b{font-size:15px;padding:9px 17px;gap:10px}
header b:before{width:11px;height:11px}
time,code,.tag,.exit{font-family:var(--mono)}
time{font-size:14px;font-weight:600;color:var(--ink)}
.overview{margin:18px 0 30px}
.metrics,.runner{display:grid;grid-template-columns:repeat(3,1fr) 1.3fr 1.65fr}
.metrics>div,.runner>div{padding:19px 24px;min-width:0}
dl>div+div{border-left:var(--line)}
dt,.legend,.source,th{font-size:13px;font-weight:600;color:var(--secondary)}
.metrics dd{margin-top:6px;min-height:38px;gap:8px;font-size:14px;font-weight:600}
.count{font-size:32px;line-height:38px;letter-spacing:-.04em;color:var(--text)}
.breakdown{border-top:var(--line);padding:16px 24px 21px}
.breakdown svg{display:block;width:100%;height:10px;margin-top:12px;
  background:var(--subtle);border-radius:8px;overflow:hidden}
rect{fill:var(--dot)}
.legend{gap:18px;font-weight:500}
.legend span{display:flex;align-items:center;gap:7px}
.toolbar{margin-bottom:15px}
.filters{padding:4px;background:#EFF2F6;border:var(--line);border-radius:11px;gap:2px}
button{font:inherit;font-size:13px;font-weight:600;color:var(--secondary);border:0;
  background:transparent;padding:7px 14px;border-radius:7px;cursor:pointer}
button:hover{background:#E4E7EC}
button[aria-pressed=true]{background:var(--ink);color:white}
:focus-visible{outline:3px solid #2563EB;outline-offset:3px}
article{margin-bottom:18px}
.meta{padding:15px 24px;border-bottom:var(--line)}
.source{margin-left:auto;color:var(--muted)}
.compare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.compare section{padding:22px 25px 25px}
.compare section+section{border-left:var(--line)}
.compare h3,th{font-size:12px;letter-spacing:.075em;text-transform:uppercase;color:var(--secondary)}
h4{font-size:20px;line-height:1.35;letter-spacing:-.02em;margin-top:12px}
.observation{margin-top:16px;font-size:13px;font-weight:600;color:var(--secondary)}
blockquote,.screen,.reason{margin-top:6px;white-space:pre-wrap}
.screen{display:block;background:var(--subtle);border:var(--line);border-radius:8px;
  padding:10px 0;font-size:13px;line-height:1.65}
.screen span{display:block;min-height:1.65em;padding:0 13px}
.add{background:#ECFDF5;color:#047857}
.remove{background:#FEF2F2;color:#B91C1C}
.reason{border-left:3px solid var(--dot);padding:3px 0 3px 15px;margin:14px 0 20px;
  color:var(--ink);font-size:17px;font-weight:600}
.context>div{display:grid;grid-template-columns:105px 1fr;align-items:baseline;
  border:0;border-top:var(--line);padding:10px 0;font-size:14px}
.context dd{min-width:0}
a{color:var(--secondary);text-underline-offset:3px}
.audit{margin-top:30px;padding:24px}
.audit h3{margin:22px 0 12px}
table{width:100%;border-collapse:collapse;text-align:left;font-size:14px}
th,td{padding:12px;border-bottom:var(--line)}
th{background:var(--subtle)}
.runner{grid-template-columns:repeat(6,1fr);border:var(--line);border-radius:10px}
.runner>div{padding:12px 18px}
.runner dd{font-size:20px;font-weight:600}
@media(max-width:1050px){
  .metrics{grid-template-columns:repeat(6,1fr)}
  .metrics>div{grid-column:span 2}
  .metrics>div:nth-child(n+4){grid-column:span 3;border-top:var(--line)}
  .metrics>div:nth-child(4){border-left:0}
}
@media(max-width:760px){
  main{margin:16px auto 30px}
  header,.audit,.meta,.compare section,.breakdown{padding:16px}
  .brand{gap:10px;align-items:flex-start}.brand svg{width:32px}
  .eyebrow{font-size:12px}
  header b{margin-left:42px;font-size:12px;padding:5px 10px}
  .metrics>div,.runner>div{padding:12px 9px}
  dt,.legend{font-size:12px}.legend{gap:9px}
  .filters{display:grid;grid-template-columns:1fr 1fr;width:100%}
  button{padding:8px 2px}
  .source{margin-left:0}
  .compare{display:block}
  .compare section+section{border:0;border-top:var(--line)}
  .runner{grid-template-columns:repeat(3,1fr)}
  .runner>div:nth-child(n+4){border-top:var(--line)}
  .runner>div:nth-child(4){border-left:0}
  thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
  table,tbody,tr,td{display:block}
  tr{border-top:var(--line);padding:10px 0}
  td{padding:4px 0;border:0}
}
"""

_MARK = """<svg viewBox="0 0 52 58" aria-hidden="true">
<path fill="#0F172A" d="M26 1 50 10v16q0 20-24 31Q2 46 2 26V10Z"/>
<path fill="none" stroke="white" stroke-width="3" d="M9 26Q26 5 43 26Q26 47 9 26Z"/>
<path fill="none" stroke="#6EE7B7" stroke-width="3.5" stroke-linecap="round"
 stroke-linejoin="round" d="m20 26 4 4 8-9"/></svg>"""

_FILTERS = """<script type="module">
const filters = document.querySelector('.filters');
const buttons = filters.querySelectorAll('button');
const cards = document.querySelectorAll('article[data-verdict]');
for (const button of buttons) {
  button.addEventListener('click', () => {
    for (const item of buttons) item.setAttribute('aria-pressed', item === button);
    const verdict = button.dataset.filter;
    let visible = 0;
    for (const card of cards) {
      card.hidden = verdict !== 'ALL' && card.dataset.verdict !== verdict;
      if (!card.hidden) visible++;
    }
    document.querySelector('#empty').hidden = visible > 0;
  });
}
filters.hidden = false;
</script>"""


def _badge(value):
    safe = escape(value)
    return f'<b class="{safe}">{safe}</b>'


def _runner_label(run):
    if not run:
        return "No runner data"
    parts = []
    if run.passed is not None:
        total = f"/{run.total}" if run.total is not None else ""
        parts.append(f"{run.passed}{total} passed")
    elif run.total is not None:
        parts.append(f"{run.total} total")
    show_zeros = not parts
    for key in ("failed", "errors", "skipped"):
        value = getattr(run, key)
        if value is not None and (value or show_zeros):
            parts.append(f"{value} {key}")
    if not parts and run.test_cases:
        n = len(run.test_cases)
        parts.append(f"{n} test result{'s' if n != 1 else ''}")
    label = escape(" · ".join(parts))
    if run.exit_code is not None:
        tone = "PASS" if run.exit_code == 0 else "BLOCK"
        label += f' <b class="exit {tone}">exit {escape(str(run.exit_code))}</b>'
    return label.strip() or "No runner data"


def _overview(counts, gate, runner):
    total = sum(counts.values())
    metrics = "".join(
        f'<div><dt>{label}</dt><dd class="count {key}">{counts[key]}</dd></div>'
        for key, label in _VERDICTS.items()
    )
    segments, legend = [], []
    offset = 0
    for key in ("VERIFIED", "MISMATCH", "UNVERIFIED"):
        count = counts[key]
        segments.append(f'<rect class="segment {key}" x="{offset}" width="{count}" height="1"/>')
        legend.append(f'<span class="key {key}">{_VERDICTS[key]} ({count})</span>')
        offset += count
    return f"""<section class="panel overview" aria-label="Summary">
<dl class="metrics">{metrics}
<div><dt>ProveIt Gate</dt><dd class="row">{gate}</dd></div>
<div><dt>Test Runner</dt><dd class="row">{runner}</dd></div></dl>
<div class="breakdown"><div class="row spread"><h3>Verification breakdown</h3>
<div class="row legend">{''.join(legend)}</div></div>
<svg role="img" aria-label="Verification breakdown for {total} claims"
 viewBox="0 0 {total or 1} 1" preserveAspectRatio="none">{''.join(segments)}</svg>
</div></section>"""


def _screen(text):
    lines = []
    for line in text.splitlines():
        tone = {"+": "add", "-": "remove"}.get(line[:1], "plain")
        lines.append(f'<span class="{tone}">{escape(line)}</span>')
    return f'<code class="screen">{"".join(lines)}</code>'


def _card(result, model, gate, runner):
    claim = result.claim
    source = "audio + screen" if claim.source == "both" else escape(claim.source)
    observations = []
    for label, value in _observations(claim):
        block = _screen(value) if label == "Screen" else f"<blockquote>“{escape(value)}”</blockquote>"
        observations.append(f'<p class="observation">{label}</p>{block}')
    return f"""<article data-verdict="{escape(result.verdict)}" class="panel">
<div class="row meta"><time>{_timestamp(claim.timestamp_seconds)}</time>{_badge(result.verdict)}
<code class="tag">{escape(claim.category)}</code><span class="source">{source}</span></div>
<div class="compare">
<section aria-label="Agent Demo ({model})">
<h3>Agent claimed (from video · {model})</h3>
<h4>{escape(claim.claim_text)}</h4>{''.join(observations)}</section>
<section aria-label="Actual Evidence (ProveIt Tests + Test Suite)">
<h3>Ground truth (Git diff + test runner)</h3>
<p class="reason">{escape(result.reason)}</p>
<dl class="context">
<div><dt><a href="#findings">ProveIt Gate</a></dt><dd class="row">{gate}</dd></div>
<div><dt><a href="#runner">Test Runner</a></dt><dd class="row">{runner}</dd></div>
</dl></section></div></article>"""


def _audit(report):
    run = report.evidence.tests
    rows = "".join(
        f'<tr><td><code class="location">{escape(loc)}</code></td>'
        f'<td><code class="tag">{escape(rule)}</code></td><td>{escape(detail)}</td></tr>'
        for loc, rule, detail in _findings(report)
    )
    empty = "No findings" if report.evidence.proveit else "No audit supplied"
    summary = "<p>No runner data</p>"
    if run:
        fields = []
        for key in _RUN_FIELDS:
            value = getattr(run, key)
            display = "—" if value is None else escape(str(value))
            fields.append(f"<div><dt>{key}</dt><dd>{display}</dd></div>")
        summary = f'<dl class="runner">{"".join(fields)}</dl>'
    return f"""<section class="panel audit"><h2>Ground Truth Audit</h2>
<h3 id="findings">ProveIt AST Findings</h3>
<table><thead><tr><th>File:line</th><th>Rule</th><th>Detail</th></tr></thead>
<tbody>{rows or f'<tr><td colspan="3">{empty}</td></tr>'}</tbody></table>
<h3 id="runner">Test Runner Summary</h3>{summary}</section>"""


def format_html(report: WatchVerifyReport) -> str:
    model = "GPT-6.3 Astra" if report.model == DEFAULT_MODEL else escape(report.model)
    source = escape(report.claims_source or report.mode)
    audit = report.evidence.proveit
    gate = _badge(audit.verdict if audit else "N/A")
    if audit:
        n = len(audit.findings)
        gate += f" {n} finding{'s' if n != 1 else ''}"
    runner = _runner_label(report.evidence.tests)
    total = len(report.claims)
    counts = dict.fromkeys(_VERDICTS, 0)
    cards = []
    for result in report.claims:
        counts[result.verdict] += 1
        cards.append(_card(result, model, gate, runner))
    buttons = [f'<button data-filter="ALL" aria-pressed="true">All ({total})</button>']
    for key, label in _VERDICTS.items():
        buttons.append(f'<button data-filter="{key}" aria-pressed="false">{label} ({counts[key]})</button>')
    subtitle = f"{total} claim{'s' if total != 1 else ''} reviewed."
    if audit and audit.blocked:
        subtitle += " ProveIt blocked the change."
    elif total and counts["VERIFIED"] == total:
        subtitle += " All claims match the evidence."
    elif total:
        subtitle += f" {counts['MISMATCH']} contradicted by evidence, {counts['UNVERIFIED']} unverified."
    empty = "No claims match this filter." if total else "No claims extracted."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Astra Watch &amp; Verify · {escape(report.verdict)}</title><style>{_STYLE}</style></head>
<body><main><header class="panel row spread"><div class="brand">{_MARK}
<div><div class="eyebrow">ProveIt Tests / {source} · {model}</div>
<h1>Astra Watch &amp; Verify</h1><p>{subtitle}</p></div></div>{_badge(report.verdict)}</header>
{_overview(counts, gate, runner)}
<section><div class="row spread toolbar"><h2>Claim evidence</h2>
<div class="row filters" role="group" aria-label="Filter claims" hidden>{''.join(buttons)}</div></div>
{''.join(cards)}<p id="empty" role="status"{' hidden' if total else ''}>{empty}</p></section>
{_audit(report)}</main>{_FILTERS}</body></html>"""
