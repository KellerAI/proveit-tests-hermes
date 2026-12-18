"""Render a standalone SVG from sealed evidence."""

from html import escape

from .blackbox import verify_blackbox


def _score(box):
    stage = next(s for s in box["stages"] if s["stage"] == "MUTATION_PROVE")
    mutation = stage["payload"].get("mutation")
    if isinstance(mutation, dict):
        try:
            rate = float(mutation["kill_rate"])
        except (KeyError, ValueError, TypeError, OverflowError):
            return "SEALED"
        if 0 <= rate <= 100:
            return f"{rate:g}% KILL"
    return "SEALED"


def render_badge(blackbox_obj: dict) -> tuple[str, bool]:
    try:
        valid = isinstance(blackbox_obj, dict) and verify_blackbox(blackbox_obj)["valid"]
    except (ValueError, RecursionError, TypeError):
        valid = False
    if valid:
        label = blackbox_obj["verdict"]
        color = {"VERIFIED": "#15803d", "MISMATCH": "#b91c1c", "UNVERIFIED": "#a16207"}[label]
        score = _score(blackbox_obj)
        seal = "bb-" + blackbox_obj["seal_sha256"][:8]
    else:
        label, color, score, seal = "SEAL BROKEN", "#dc2626", "TAMPERED", "—"
    label, score, seal = map(escape, (label, score, seal))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="420" height="42" viewBox="0 0 420 42" role="img">
  <title>PROVEIT · {label} · {score} · {seal}</title>
  <defs>
    <linearGradient id="plate" x2="0" y2="1">
      <stop stop-color="#f0eee8"/><stop offset=".46" stop-color="#faf9f5"/>
      <stop offset="1" stop-color="#e5e2d8"/>
    </linearGradient>
  </defs>
  <rect x=".5" y=".5" width="419" height="41" rx="5" fill="url(#plate)" stroke="#96948b"/>
  <path d="M91.5 8v26m130-26v26m91-26v26" stroke="#b5b2a9"/>
  <circle cx="108" cy="21" r="6" fill="{color}" stroke="#433f39"/>
  <circle cx="106.5" cy="19" r="1.7" fill="white" opacity=".68"/>
  <g font-family="monospace" font-size="13" font-weight="bold" fill="#292c2c" text-anchor="middle">
    <text x="46" y="26" letter-spacing="1">PROVEIT</text>
    <text x="168" y="26" fill="{color}">{label}</text>
    <text x="267" y="26" font-size="12">{score}</text>
    <text x="366" y="25" font-size="12" font-weight="normal">{seal}</text>
  </g>
</svg>
"""
    return svg, valid
