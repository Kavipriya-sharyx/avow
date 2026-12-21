"""Builds the batch report: JSON, Markdown and a histogram PNG. All in memory."""

from __future__ import annotations

import io
import time
from typing import List, Optional

import numpy as np

from . import scoring

HISTOGRAM_FILE = "histogram.png"


def build(pairs: List[dict], calls: List[dict], skipped: List[dict], threshold: float) -> dict:
    same = [p["score"] for p in pairs if p["same_speaker"]]
    diff = [p["score"] for p in pairs if not p["same_speaker"]]
    eer = scoring.equal_error_rate(same, diff)
    at_default = None
    if same and diff:
        far, frr = scoring.error_rates(same, diff, threshold)
        at_default = {"threshold": threshold, "false_accept_rate": round(far, 6), "false_reject_rate": round(frr, 6)}
    warnings = []
    if not same:
        warnings.append("No same-speaker pairs: at least one staff member needs two usable calls.")
    if not diff:
        warnings.append("No different-speaker pairs: at least two staff members are needed.")
    return {
        "generated_at": int(time.time()),
        "model": "speechbrain/spkrec-ecapa-voxceleb",
        "calls_used": len(calls),
        "calls": calls,
        "skipped": skipped,
        "pairs_total": len(pairs),
        "same_speaker": scoring.summary(same),
        "different_speaker": scoring.summary(diff),
        "eer": None if eer is None else round(eer[0], 6),
        "suggested_threshold": None if eer is None else round(eer[1], 6),
        "default_threshold": at_default,
        "warnings": warnings,
        "pairs": pairs,
    }


def histogram_png(report: dict) -> Optional[bytes]:
    if not report["pairs"]:
        return None
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    from matplotlib.figure import Figure  # noqa: PLC0415 - no global pyplot state: safe in a thread

    fig = Figure(figsize=(8, 4.5), dpi=120)
    ax = fig.subplots()
    low = min(-0.2, min(p["score"] for p in report["pairs"]))
    bins = np.linspace(low, 1.0, 37)
    for same, label, color, hatch in ((True, "same speaker", "#1f77b4", "//"), (False, "different speaker", "#ff7f0e", "..")):
        scores = [p["score"] for p in report["pairs"] if p["same_speaker"] is same]
        if scores:
            ax.hist(scores, bins=bins, alpha=0.55, label=f"{label} (n={len(scores)})", color=color, hatch=hatch)
    if report["suggested_threshold"] is not None:
        ax.axvline(report["suggested_threshold"], color="black", linestyle="--", label=f"EER threshold {report['suggested_threshold']:.3f}")
    ax.set_xlabel("cosine score")
    ax.set_ylabel("pairs")
    ax.set_title("ECAPA-TDNN scores")
    ax.legend()
    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png")
    return buffer.getvalue()


def _num(v) -> str:
    return "n/a" if v is None else f"{v:.3f}"


def markdown(report: dict) -> str:
    s, d = report["same_speaker"], report["different_speaker"]
    eer = "n/a" if report["eer"] is None else f"{report['eer'] * 100:.1f}%"
    lines = [
        "# Speaker verification report",
        "",
        f"- Model: {report['model']}",
        f"- Generated: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(report['generated_at']))}",
        f"- Calls used: {report['calls_used']} (skipped: {len(report['skipped'])})",
        f"- Pairs: {report['pairs_total']}",
        f"- EER: {eer}",
        f"- Suggested threshold (at EER): {_num(report['suggested_threshold'])}",
    ]
    t = report["default_threshold"]
    if t:
        lines.append(f"- At the configured threshold {t['threshold']:g}: false accepts {t['false_accept_rate'] * 100:.1f}%, false rejects {t['false_reject_rate'] * 100:.1f}%")
    lines += [
        "",
        "## Same vs different speaker",
        "",
        "| Group | Pairs | Mean | Min | Max |",
        "|---|---|---|---|---|",
        f"| Same speaker | {s['count']} | {_num(s['mean'])} | {_num(s['min'])} | {_num(s['max'])} |",
        f"| Different speaker | {d['count']} | {_num(d['mean'])} | {_num(d['min'])} | {_num(d['max'])} |",
        "",
    ]
    if report["pairs"]:
        lines += [f"![Score histogram]({HISTOGRAM_FILE})", ""]
    for w in report["warnings"]:
        lines.append(f"> {w}")
    if report["warnings"]:
        lines.append("")
    lines += [
        "This is a first look on a small set. Pairs share calls, so they are not independent, and the",
        "suggested threshold is measured on the same data it was chosen from. It is not a validated setting.",
        "",
        "## Calls",
        "",
        "| Call | Staff | Speech (s) | Note |",
        "|---|---|---|---|",
    ]
    lines += [f"| {c['call_id']} | {c['staff_id']} | {c['speech_seconds']:.1f} | {c.get('note', '')} |" for c in report["calls"]]
    if report["skipped"]:
        lines += ["", "## Skipped calls", "", "| Call | Reason | Detail |", "|---|---|---|"]
        lines += [f"| {c['call_id']} | {c['reason']} | {c['detail']} |" for c in report["skipped"]]
    lines += ["", "## All pairs", "", "| Call A | Call B | Staff A | Staff B | Same speaker | Score |", "|---|---|---|---|---|---|"]
    lines += [
        f"| {p['call_a']} | {p['call_b']} | {p['staff_a']} | {p['staff_b']} | {'yes' if p['same_speaker'] else 'no'} | {p['score']:.3f} |"
        for p in sorted(report["pairs"], key=lambda p: -p["score"])
    ]
    return "\n".join(lines) + "\n"
