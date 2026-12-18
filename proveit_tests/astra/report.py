"""Render one verification result for terminals, automation or a browser."""

import json
from dataclasses import asdict
from html import escape

from ._logo import LOGO_DATA_URI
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


def _mutation_summary(run):
    return (f"{run.kill_rate:.1f}% kill rate · {run.killed} killed · {run.survived} survived · "
            f"{run.timed_out} timed out (included in kill rate)")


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
    mutation = report.evidence.mutation
    if mutation:
        lines.extend(["\nCounterfactual Mutant Kill Matrix", _mutation_summary(mutation)])
        for m in mutation.mutants:
            lines.append(f"  {m.id} [{m.status}] {m.file}:{m.line} {m.kind}  {m.original} -> {m.mutated}")
    if report.blackbox_seal:
        lines.extend(["\nFlight Recorder Black Box", "seal_sha256 " + report.blackbox_seal])
        lines.extend(f"  {s['index']} {s['stage']}  {s['stage_sha256']}" for s in report.blackbox_stages)
    return "\n".join(lines)


_VERDICTS = {"MISMATCH": "Mismatches", "VERIFIED": "Verified", "UNVERIFIED": "Unverified"}
_RUN_FIELDS = ("passed", "failed", "errors", "skipped", "total", "exit_code")
_CORNER_PINS = '<i class="pin" aria-hidden="true"></i>' * 4

_STYLE = """
:root{
  color-scheme:light;
  --ink:#0B1B2E;--steel:#475569;--sky:#60B2FF;
  --line:1px solid rgba(148,163,184,0.44);
  --mono:"SFMono-Regular", Menlo, Consolas, ui-monospace, monospace;
  --brush:repeating-linear-gradient(0deg,#ffffff38 0 1px,transparent 1px 3px),
    linear-gradient(105deg,#e1e7ee,#f8fafc 38%,#dfe6ed 85%,#edf1f5);
  --well:inset 0 1px 3px rgba(11,27,46,0.08), inset 0 -1px 0 rgba(255,255,255,0.92);
  --dot:#64748b;--text:var(--steel);
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{
  margin:0;color:var(--ink);overflow-wrap:anywhere;min-height:100vh;
  background:
    radial-gradient(rgba(11,27,46,0.065) 1px, transparent 1px) 0 0/24px 24px,
    radial-gradient(circle at 12% 8%, rgba(96,178,255,0.12), transparent 42%),
    radial-gradient(circle at 88% 90%, rgba(200,121,70,0.10), transparent 40%),
    linear-gradient(155deg, #F3F6FA 0%, #E7ECF3 52%, #EDF0F4 100%) fixed;
  font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;
  font-variant-numeric:tabular-nums;
}
main{width:min(1160px,92%);margin:auto;padding:32px 0 64px}
h1,h2,h3,h4,p,dl,dd,blockquote{margin:0}
h1,h2,.audit h3{
  font-family:"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
  letter-spacing:-0.025em;line-height:1.15;
}
h1{font-size:clamp(30px,3.5vw,46px);margin:4px 0}
h2{font-size:29px}
p,td{color:var(--steel)}
.panel{
  background:linear-gradient(180deg, rgba(255,255,255,0.88) 0%, rgba(245,248,252,0.78) 100%);
  backdrop-filter:blur(18px) saturate(145%);
  border:var(--line);border-radius:14px;overflow:hidden;
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.96), inset 0 -1px 0 rgba(11,27,46,0.06),
    0 2px 5px rgba(11,27,46,0.06), 0 18px 42px rgba(11,27,46,0.08);
}
.row,.brand,.legend span,.observation{display:flex;align-items:center;gap:10px}
.row{flex-wrap:wrap}
.spread{justify-content:space-between}
.eyebrow,dt,.compare h3,.observation,th,.source,.breakdown h3{
  font-size:11px;letter-spacing:0.12em;text-transform:uppercase;color:var(--steel);font-weight:700;
}
.eyebrow:before,.compare h3:before{
  content:"";display:inline-block;width:21px;height:2px;margin-right:9px;
  vertical-align:middle;background:#bd713e;
}
header{position:relative;padding:27px 35px 25px}
header:before{
  content:"";position:absolute;inset:0 0 auto;height:3px;
  background:linear-gradient(90deg, #8A4820 0%, #E29B6B 25%, #FAD7BA 50%, #C67642 75%, #7C3E18 100%);
}
.pin{
  position:absolute;width:6px;height:6px;border-radius:50%;
  background:radial-gradient(circle at 35% 25%,#ffead7,#d7915c 36%,#88441f 76%);
  box-shadow:0 1px 1px white,0 -1px 1px #62382070;
}
.pin:nth-child(odd){left:12px}.pin:nth-child(even){right:12px}
.pin:nth-child(-n+2){top:13px}.pin:nth-child(n+3){bottom:11px}
.brand{gap:22px;min-width:0;flex:1}
.bezel{
  flex:none;border-radius:50%;padding:3px;
  background:linear-gradient(145deg, #F7CBA8, #B86430 55%, #E6A06F);
  box-shadow:0 5px 16px rgba(11,27,46,0.22), inset 0 1px 1px rgba(255,255,255,0.65);
}
.bezel img{display:block;border-radius:50%;background:#091322}
header p{font-size:14px}
.VERIFIED,[data-verdict="VERIFIED"],.PASS{--text:#046649;--dot:#059669;--lamp:#34D399;--lamp-deep:#047857;--backlit:#86EFAC}
.MISMATCH,[data-verdict="MISMATCH"],.BLOCK{--text:#9F1239;--dot:#DC2626;--lamp:#FF5A6E;--lamp-deep:#991B1B;--backlit:#FDA4AF}
.UNVERIFIED,[data-verdict="UNVERIFIED"],.WARN{--text:#914508;--dot:#D97706;--lamp:#FBBF24;--lamp-deep:#92400E;--backlit:#FDE68A}
b,time,code,.metrics dd,.context dd,.legend,.runner dd,.dataplate{font-family:var(--mono)}
/* Unified engraved / stamped metal legend plates (2px radius, brushed face, 1px inset bevel) */
b,.tag,.location{
  display:inline-flex;align-items:center;max-width:100%;gap:7px;
  padding:3px 9px;font-size:10.5px;font-weight:700;line-height:1.35;
  letter-spacing:.09em;text-transform:uppercase;
  color:#1E293B;border-radius:2px;
  border:1px solid #B5C0CE;
  background:linear-gradient(180deg,#F8F9FB 0%,#EEF2F7 52%,#E2E8F0 100%);
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.96),inset 0 -1px 0 rgba(11,27,46,0.16),0 1px 2px rgba(11,27,46,0.08);
  text-shadow:0 1px 0 rgba(255,255,255,0.88);
}
.tag{border-left:2px solid #7C8CA1;color:#334155}
.location{text-transform:none;letter-spacing:.02em;font-weight:600;border-left:2px solid #BD713E;color:#0F172A}
b{border-left:2.5px solid var(--dot);color:#0F172A}
b:before,.legend span:before{
  content:"";width:7px;height:7px;border-radius:50%;flex:none;
  background:radial-gradient(circle at 34% 26%,#FFFFFF 0%,var(--lamp,var(--dot)) 48%,var(--lamp-deep,var(--dot)) 100%);
  box-shadow:0 0 0 1px #334155,inset 0 -1px 1px rgba(9,19,34,0.45),0 0 5px color-mix(in srgb,var(--dot) 55%,transparent);
}
/* Backlit dark-cockpit annunciator legend for primary verdict */
header b,.matrix b{
  font-size:14px;letter-spacing:.14em;gap:12px;padding:12px 18px;border-radius:2px;
  color:var(--backlit);text-shadow:0 0 10px color-mix(in srgb,var(--lamp) 45%,transparent);
  background:linear-gradient(180deg,#0B1422 0%,#142236 100%);
  border:1px solid #2A3B52;border-left:3px solid var(--lamp);
  box-shadow:inset 0 2px 4px rgba(0,0,0,0.68),inset 0 -1px 0 rgba(255,255,255,0.12),
    0 0 0 2px #CBD5E1,0 0 0 3px #94A3B8,0 4px 10px rgba(11,27,46,0.16);
}
header b:before,.matrix b:before{
  width:11px;height:11px;
  background:radial-gradient(circle at 34% 26%,#FFFFFF 0%,var(--lamp) 46%,var(--lamp-deep) 100%);
  box-shadow:0 0 0 1.5px #050910,0 0 0 2.5px #334155,0 0 12px var(--lamp);
}
/* Engraved header nameplate strip (replaces pill metadata tags) */
.dataplate{
  display:inline-flex;flex-wrap:wrap;align-items:stretch;margin-top:8px;border-radius:2px;
  border:1px solid #B5C0CE;overflow:hidden;
  background:linear-gradient(180deg,#F8F9FB 0%,#EEF2F7 54%,#E2E8F0 100%);
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.96),inset 0 -1px 0 rgba(11,27,46,0.14),0 1px 2px rgba(11,27,46,0.06);
}
.dataplate span{
  display:inline-flex;align-items:center;gap:6px;padding:4px 10px;font-size:10.5px;
  color:#0F172A;font-weight:700;letter-spacing:.03em;border-left:1px solid #C5CEDB;
  text-shadow:0 1px 0 rgba(255,255,255,0.85);
}
.dataplate span:first-child{border-left:0}
.dataplate em{
  font-style:normal;font-size:9px;font-weight:700;letter-spacing:.12em;
  text-transform:uppercase;color:#64748B;
}
.overview{margin:18px 0 30px;padding:20px 22px}
.metrics,.runner{display:grid;grid-template-columns:repeat(3,1fr) 1.5fr 2fr;gap:10px}
.metrics>div,.runner,.screen,.filters{
  background:linear-gradient(180deg,#dce4ec70,#f6f9fc99),var(--brush);
  border:var(--line);border-radius:8px;box-shadow:var(--well);
}
.metrics>div{
  position:relative;overflow:hidden;padding:13px 16px;min-width:0;--dot:#2563eb;
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.95),var(--well);
}
.metrics dd:after{
  content:"";position:absolute;inset:auto 0 0;height:2px;
  background:var(--dot);opacity:.65;
}
.metrics dd{margin-top:6px;min-height:36px;gap:8px;font-size:14px;font-weight:600}
.metrics .count{
  font-family:inherit;font-size:28px;font-weight:700;line-height:36px;
  font-variant-numeric:tabular-nums;color:var(--text);
}
.breakdown{margin-top:18px}
.legend{font-size:12px;gap:18px;color:var(--steel)}
.legend span{gap:7px}
.gauge{position:relative;margin-top:10px}
.gauge svg{display:block;width:100%;height:10px;overflow:hidden;border-radius:3px;background:#cad4df}
.gauge:after{
  content:"";position:absolute;inset:0 0 auto;height:10px;border-radius:3px;
  box-shadow:inset 0 2px 3px #09132250,0 1px white;
  background:linear-gradient(#fff5,transparent 55%,#09132215);
}
.segment{fill:var(--dot)}
.gauge .scale{height:23px;margin-top:3px;background:none;overflow:visible}
.scale line{stroke:#94A3B8;shape-rendering:crispEdges}
.scale text{font:9px var(--mono);fill:#64748B}
.toolbar{margin-bottom:14px}
.filters{
  padding:3px;gap:2px;border-radius:3px;
  background:linear-gradient(180deg,#D5DDE8 0%,#E3E9F1 100%);
  border:1px solid #AEB9C7;
  box-shadow:inset 0 1px 3px rgba(11,27,46,0.22),0 1px 0 rgba(255,255,255,0.92);
}
button{
  position:relative;line-height:1.3;font-family:var(--mono);font-size:10.5px;font-weight:700;
  letter-spacing:.08em;text-transform:uppercase;color:#475569;
  border:1px solid transparent;background:transparent;padding:8px 13px;
  border-radius:2px;cursor:pointer;font-variant-numeric:tabular-nums;
  text-shadow:0 1px 0 rgba(255,255,255,0.7);
}
.filters button+button:not([aria-pressed=true]){border-left:1px solid rgba(11,27,46,0.11)}
.filters button:hover,.filters button:focus-visible{
  background:rgba(255,255,255,0.55);color:#0F172A;border-color:#B5C0CE;
}
.filters button:focus-visible{outline:2px solid #2563eb;outline-offset:1px}
.filters button[aria-pressed=true]{
  background:linear-gradient(180deg,#FFFFFF 0%,#F1F5F9 56%,#E2E8F0 100%);
  color:#0B1B2E;border:1px solid #A8B5C5;
  box-shadow:0 1px 3px rgba(11,27,46,0.24),inset 0 1px 0 #FFFFFF;
}
.filters button[aria-pressed=true]:before{
  content:"";position:absolute;left:6px;right:6px;top:0;height:2px;
  background:linear-gradient(90deg,#8A4820 0%,#DE9A62 50%,#8A4820 100%);
}
:focus-visible{outline:3px solid #2563eb;outline-offset:2px}
article{margin-bottom:20px}
.meta,th{background:var(--brush);box-shadow:inset 0 1px white}
.meta{padding:12px 24px;border-bottom:var(--line)}
time{display:inline-flex;align-items:center;gap:6px;font-size:14px;font-weight:700;color:var(--ink);background:none;border:none;padding:0 6px 0 0}
.source{margin-left:auto}
.compare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.compare section{padding:23px 26px 26px}
.compare section+section{border-left:var(--line);background:#eaf0f636}
.compare section:first-child h3:before{background:var(--sky)}
h4{font-size:21px;line-height:1.35;letter-spacing:-.02em;margin-top:13px}
.observation{margin-top:16px;gap:7px}
.observation svg,time svg{width:16px;height:16px;flex:none;stroke:currentColor;fill:none;stroke-width:1.7}
blockquote,.screen,.reason{margin-top:6px;white-space:pre-wrap}
blockquote{
  background:linear-gradient(105deg,#eaf5ff,#ffffff90);border-left:3px solid var(--sky);
  padding:10px 14px;font:italic 17px/1.45 Georgia,serif;
}
.screen{
  display:block;padding:10px 0;font-size:13px;line-height:1.65;background:#edf2f7;
  border:1px solid rgba(148,163,184,0.45);
  box-shadow:inset 0 1px 3px rgba(11,27,46,0.09),0 1px 0 rgba(255,255,255,0.9);
}
.screen span{display:block;min-height:1.65em;padding:0 13px}
.add{background:#d9f6e9;color:#046649}
.remove{background:#ffe5e5;color:#a71d25}
.reason{border-left:3px solid var(--dot);padding:3px 0 3px 15px;margin:14px 0 22px;
  color:var(--ink);font-size:17px;font-weight:600}
.context>div{display:grid;grid-template-columns:130px 1fr;align-items:center;
  border-top:var(--line);padding:13px 0;font-size:13px}
.context dd{min-width:0}
.context dt a{color:inherit;text-decoration:none}
.context dt a:hover{color:#1655a2}
.audit{position:relative;margin-top:30px;padding:25px}
.matrix b{padding:6px 9px;font-size:11px;letter-spacing:.08em;gap:9px}
.matrix td{vertical-align:top}
.instrument{margin:16px 0 8px;background:var(--brush);box-shadow:var(--well);
  border:var(--line);border-radius:6px;padding:12px 15px;display:block;font:13px var(--mono)}
.chain code{font-size:12px}
.audit h3{margin:24px 0 12px;font-size:20px;scroll-margin-top:18px}
table{width:100%;border-collapse:collapse;text-align:left;font-size:14px}
th,td{padding:12px;border-bottom:var(--line)}
.runner{grid-template-columns:repeat(6,1fr);gap:0}
.runner>div{padding:12px 18px;border-left:var(--line)}
.runner>div:first-child{border-left:0}
.runner dd{font-size:20px;font-weight:600}
@media(max-width:1050px){
  .metrics{grid-template-columns:repeat(6,1fr)}
  .metrics>div{grid-column:span 2}
  .metrics>div:nth-child(n+4){grid-column:span 3}
  .context>div{display:block}.context dd{margin-top:8px}
}
@media(max-width:800px){
  main{padding:16px 0 32px;width:94%}
  header.row{padding:24px;display:block}
  .brand{gap:14px;align-items:flex-start}
  header b{margin:14px 0 0 78px;font-size:14px;padding:9px 16px}
  .audit,.meta,.compare section,.overview{padding:16px}
  .metrics{gap:6px}
  .metrics>div,.runner>div{padding:10px 8px}
  .metrics dt,.runner dt{letter-spacing:.04em}
  .legend{gap:9px;font-size:11px}
  .filters{width:100%}button{flex:auto;padding:10px 6px}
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
@media(max-width:510px){
  header b,.source{margin-left:0}
  .filters{display:grid;grid-template-columns:1fr 1fr}
  .metrics>div{padding:10px 4px;text-align:center}
  .metrics dd{justify-content:center;font-size:12px}
  .legend{gap:6px 12px}
  .breakdown>.row{display:block}.legend{margin-top:8px}
}
"""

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
    ticks = "".join(
        f'<line x1="{pct}%" x2="{pct}%" y2="{8 if pct % 25 == 0 else 5}"/>'
        for pct in range(0, 101, 5)
    )
    anchors = {0: "start", 100: "end"}
    labels = "".join(
        f'<text x="{pct}%" y="20" text-anchor="{anchors.get(pct, "middle")}">{pct}%</text>'
        for pct in range(0, 101, 25)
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
<div class="gauge"><svg role="img" aria-label="Verification breakdown for {total} claims"
 viewBox="0 0 {total or 1} 1" preserveAspectRatio="none">{''.join(segments)}</svg>
<svg class="scale" aria-hidden="true">{ticks}{labels}</svg></div>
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
    icons = {
        "Audio": "M3 9v6m4-10v14m5-17v20m5-16v12m4-9v6",
        "Screen": "M2 4h20v14H2zM12 18v3m-5 0h10",
    }
    for label, value in _observations(claim):
        block = _screen(value) if label == "Screen" else f"<blockquote>“{escape(value)}”</blockquote>"
        icon = f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{icons[label]}"/></svg>'
        observations.append(f'<p class="observation">{icon}{label}</p>{block}')
    return f"""<article data-verdict="{escape(result.verdict)}" class="panel">
<div class="row meta"><time><svg viewBox="0 0 24 24" aria-hidden="true">
<circle cx="12" cy="12" r="10"/><path d="M12 5v7l5 3"/></svg>{_timestamp(claim.timestamp_seconds)}</time>{_badge(result.verdict)}
<code class="tag">{escape(claim.category)}</code><span class="source">{source}</span></div>
<div class="compare">
<section aria-label="Agent Demo ({model})">
<h3>Agent claimed · {model}</h3>
<h4>{escape(claim.claim_text)}</h4>{''.join(observations)}</section>
<section aria-label="Actual Evidence (ProveIt Tests + Test Suite)">
<h3>Ground truth · Git diff + test runner</h3>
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
    return f"""<section class="panel audit">{_CORNER_PINS}<h2>Ground Truth Audit</h2>
<h3 id="findings">ProveIt AST Findings</h3>
<table><thead><tr><th>File:line</th><th>Rule</th><th>Detail</th></tr></thead>
<tbody>{rows or f'<tr><td colspan="3">{empty}</td></tr>'}</tbody></table>
<h3 id="runner">Test Runner Summary</h3>{summary}</section>"""


def _matrix(run):
    if not run:
        return ""
    tones = {"KILLED": "PASS", "SURVIVED": "BLOCK", "TIMEOUT": "WARN"}
    rows = "".join(
        f'<tr><td><b class="{tones[m.status]}">{m.status}</b></td>'
        f'<td><code>{escape(m.id)} · {escape(m.kind)}</code><br>'
        f'<code class="location">{escape(m.file)}:{m.line}</code></td>'
        f'<td>{_screen("- " + m.original + chr(10) + "+ " + m.mutated)}</td></tr>'
        for m in run.mutants
    )
    return f"""<section class="panel audit matrix">{_CORNER_PINS}
<h2>Counterfactual Mutant Kill Matrix</h2><p class="instrument">{_mutation_summary(run)}</p>
<table><thead><tr><th>Outcome</th><th>Mutation</th><th>Original → mutated</th></tr></thead>
<tbody>{rows}</tbody></table></section>"""


def _recorder(report):
    if not report.blackbox_seal:
        return ""
    rows = "".join(
        f'<tr><td><code class="tag">{s["index"]} · {escape(s["stage"])}</code></td>'
        f'<td><code>{escape(s["prev_hash"])}</code></td><td><code>{escape(s["stage_sha256"])}</code></td></tr>'
        for s in report.blackbox_stages
    )
    return f"""<section class="panel audit chain">{_CORNER_PINS}<h2>Flight Recorder Black Box</h2>
<code class="instrument">seal_sha256 · {escape(report.blackbox_seal)}</code>
<table><thead><tr><th>Stage</th><th>Previous SHA-256</th><th>Stage SHA-256</th></tr></thead>
<tbody>{rows}</tbody></table></section>"""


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
    # Live/offline comes only from report.mode; a claims label never upgrades it to live.
    mode_label = escape(report.mode)
    if report.claims_source and report.claims_source != report.mode:
        mode_label += f" · {source}"
    empty = "No claims match this filter." if total else "No claims extracted."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Astra Watch &amp; Verify · {escape(report.verdict)}</title><style>{_STYLE}</style></head>
<body><main><header class="panel row spread">
{_CORNER_PINS}
<div class="brand"><div class="bezel">
<img src="{LOGO_DATA_URI}" alt="ProveIt Tests" width="58" height="58"></div>
<div><div class="eyebrow">ProveIt Tests / {source} · {model}</div>
<h1>Astra Watch &amp; Verify</h1><p>{subtitle}</p>
<div class="dataplate"><span><em>Mode</em>{mode_label}</span><span><em>Claims</em>{total}</span><span><em>Gate</em>{escape(audit.verdict if audit else "NONE")}</span><span><em>Findings</em>{len(audit.findings) if audit else 0}</span></div></div></div>{_badge(report.verdict)}</header>
{_overview(counts, gate, runner)}
<section><div class="row spread toolbar"><h2>Claim evidence</h2>
<div class="row filters" role="group" aria-label="Filter claims" hidden>{''.join(buttons)}</div></div>
{''.join(cards)}<p id="empty" role="status"{' hidden' if total else ''}>{empty}</p></section>
{_audit(report)}{_matrix(report.evidence.mutation)}{_recorder(report)}</main>{_FILTERS}</body></html>"""
