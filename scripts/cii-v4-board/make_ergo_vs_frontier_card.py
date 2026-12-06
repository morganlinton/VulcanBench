"""Amazon Ergo 1.0 on VulcanBench Frontier v4, beside the best column from each frontier lab.

The compact 16:9 card in the owner's minimal style: the model and version as the title, then
two charts, combined score and time per task, and one footnote that keeps judged run counts,
the judge panels and the zero-counted figure visible. Ergo is one column at Kiro's default
(owner decision 2026-12-03: Kiro withdrew Ergo's effort levels mid-sweep), so instead of an
effort curve the card sets Ergo beside each frontier lab's best published column on the board.
Kiro reports credits, not tokens, so there is no API-equivalent cost for Ergo and the right
panel shows minutes. The table behind the card is written to the CSV beside it.

Sources, nothing re-run or re-judged:

- Claude Fable 5.2 Max, Grok 4.7 Extra high, GPT-6.2 Astra Max and Gemini 4 Neon High: their
  published rows in the leaderboard table (VulcanBenchCOM assets/data/swe-v4-board.csv; Code
  quality v3.30.2 and v3.20, Muse Spark 1.3 and GPT-6.1 Sol; v3.33 and v3.32, Muse Spark 1.3
  and Grok 4.6), whose sha256 is recorded in the card's JSON, with
  run counts from each model's evidence bundle beside the board CSV.
- Amazon Ergo 1.0: the Code quality v3.35 summary (GPT-6.1 Sol and Grok 4.6) and its run
  summaries in runs-effort-amazon-ergo-kiro/default. Four of the 23 runs are not judged under
  the existing rules (three stopped at Kiro's 300-request cap, one left no source change); the
  card also marks the combined score counting them as 0, as the board does for timeouts.

    python scripts/cii-v4-board/make_ergo_vs_frontier_card.py --judging <v3.35 run directory> \\
        --board <VulcanBenchCOM checkout>/assets/data/swe-v4-board.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from harness.retrospective_judging import digest, save  # noqa: E402

OUTPUT = ROOT / "docs/results/swe-v4-amazon-ergo-2026-12"
RUNS = ROOT / "runs-effort-amazon-ergo-kiro/default"
SPEC = "kiro:amazon-ergo"
STEM = "ergo-vs-frontier"
# Top to bottom on the card: Ergo first, then each lab's best published column by combined score.
MODELS = ("ergo", "fable52", "grok47", "gpt62astra", "neon")
BOARD = {
    "fable52": ("Fable 5.2", "max", "swe-v4-fable52-v330"),
    "grok47": ("Grok 4.7", "extra-high", "swe-v4-grok47-cursor-v320"),
    "gpt62astra": ("GPT-6.2 Astra", "max", "swe-v4-gpt62-astra-v333"),
    "neon": ("Gemini 4 Neon", "high", "swe-v4-gemini4-neon-v332"),
}
LABS = {"fable52": "Anthropic", "grok47": "xAI", "gpt62astra": "OpenAI", "neon": "Google"}
NAMES = {
    "ergo": "Amazon Ergo 1.0",
    "fable52": "Claude Fable 5.2",
    "grok47": "Grok 4.7",
    "gpt62astra": "GPT-6.2 Astra",
    "neon": "Gemini 4 Neon",
}
# Lab colors as on every card; Amazon orange for Ergo. Markers carry identity as well as color.
COLORS = {
    "ergo": "#FF9900",
    "fable52": "#D97757",
    "grok47": "#0A0A0A",
    "gpt62astra": "#10A37F",
    "neon": "#A142F4",
}
MARKERS = {"ergo": "D", "fable52": "s", "grok47": "^", "gpt62astra": "o", "neon": "v"}
PAPER, INK, RULE, MUTED = "#f7f5f0", "#171917", "#c6c5bc", "#6b6b66"
ERGO_JUDGED = 19


def require(condition, message):
    if not condition:
        raise SystemExit(f"Card refused: {message}")


def label(effort):
    return effort.replace("-", " ").capitalize()


def load_groups(judging: Path, board: Path):
    """Ergo from v3.35 and its run summaries; the others from their published board rows."""
    groups = {}
    board_rows = list(csv.DictReader(board.open()))
    for m, (name, effort, bundle) in BOARD.items():
        rows = [r for r in board_rows if r["model"] == name]
        require(rows, f"{name} is not on the board")
        best = max(rows, key=lambda r: float(r["combined_33"]))
        require(
            best["effort"] == effort and best["best_effort"] == "True",
            f"{name}'s best column is no longer {effort}",
        )
        runs = json.loads((board.parent / bundle / "runs.json").read_text())["rows"]
        groups[m] = {
            "effort": effort,
            "n": sum(r["effort"] == effort for r in runs),
            "combined": {
                "n": int(best["n"]),
                "mean": float(best["combined_33"]),
                "se": float(best["combined_33_se"]),
            },
            "combined_unjudged_zero": float(best["combined_timeouts_zero"] or best["combined_33"]),
            "code_quality": float(best["code_quality"]),
            "passed": int(best["passed"]),
            "minutes": float(best["mean_minutes"]),
            "protocol": best["protocol"],
        }
    summary = json.loads((judging / "summary.json").read_text())
    require(
        summary["failed_panels"] == []
        and summary["passing_panels"] == ["sol", "grok"]
        and summary["ready_for_publication"] is True,
        "a v3.35 panel failed or the summary is not ready",
    )
    runs = [json.loads(p.read_text()) for p in sorted(RUNS.glob("legacy-*/summary.json"))]
    require(len(runs) == 23, f"Ergo has {len(runs)} runs, expected 23")
    require(all(r["model"] == SPEC for r in runs), "Ergo has another solver")
    g = summary["groups"]["ergo/default"]
    combined = g["composite_v3"]
    require(combined["n"] == ERGO_JUDGED, f"Ergo is {combined['n']} judged")
    groups["ergo"] = {
        "effort": "default",
        "n": len(runs),
        "combined": combined,
        # Unjudged runs counted as 0, as the board's combined_timeouts_zero column does.
        "combined_unjudged_zero": combined["mean"] * combined["n"] / len(runs),
        "code_quality": g["code_quality"]["mean"],
        "passed": sum(r["scores"]["functional"] >= 1 for r in runs),
        "minutes": statistics.mean(r["duration_s"] for r in runs) / 60,
        "credits": statistics.mean(r["cli_agent"]["cli_reported_credits"] for r in runs),
        "protocol": summary["protocol"],
    }
    sources = {
        "board_csv_sha256": digest(board.read_bytes()),
        "v3.35_summary_sha256": digest((judging / "summary.json").read_bytes()),
    }
    return groups, sources


def main():  # noqa: PLR0915, one linear figure
    parser = argparse.ArgumentParser()
    parser.add_argument("--judging", type=Path, required=True)
    parser.add_argument("--board", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    groups, sources = load_groups(args.judging, args.board)

    for font in (ROOT / "scripts/rankings-chart").glob("*.ttf"):
        font_manager.fontManager.addfont(font)
    plt.rcParams.update({"font.family": "Geist", "text.color": INK, "svg.fonttype": "path"})
    W, H = 16, 9.0
    fig = plt.figure(figsize=(W, H), dpi=150, facecolor=PAPER)
    yf = lambda i: 1 - i / H  # noqa: E731

    def text(x, y, s, size=13, bold=False, heading=False, numeric=False, ha="left", color=INK):
        fam = (
            "IBM Plex Mono"
            if numeric
            else ("Chakra Petch SemiBold" if bold else "Chakra Petch Medium")
            if heading
            else "Geist"
        )
        wt = (
            (500 if bold else 400)
            if numeric
            else ((600 if bold else 500) if heading else (700 if bold else 400))
        )
        return fig.text(
            x, yf(y), s, fontsize=size, fontfamily=fam, weight=wt, ha=ha, va="center", color=color
        )

    def line(x1, x2, y, color=RULE, width=0.8):
        fig.add_artist(
            plt.Line2D([x1, x2], [yf(y), yf(y)], transform=fig.transFigure, color=color, lw=width)
        )

    left, right = 0.06, 0.94
    logo = fig.add_axes([left, yf(0.86), 0.42 / W, 0.42 / H])
    mark = logo.imshow(plt.imread(ROOT / "docs/assets/vulcanbench-logo.png"))
    mark.set_clip_path(
        FancyBboxPatch(
            (0, 0), 1, 1, boxstyle="round,pad=0,rounding_size=.22", transform=logo.transAxes
        )
    )
    logo.axis("off")
    text(left + 0.038, 0.65, "VulcanBench", 20, True, heading=True)
    text(right, 0.65, "Frontier v4  ·  December 2026", 14, ha="right", color=MUTED)
    line(left, right, 1.05, INK, 1.2)
    text(left, 1.72, "Amazon Ergo 1.0", 30, True, heading=True)

    rows = list(range(len(MODELS)))[::-1]  # Ergo on top

    def axis(x0, w, top, h):
        ax = fig.add_axes([x0, yf(top + h), w, h / H], facecolor=PAPER)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(RULE)
        ax.tick_params(axis="y", length=0, labelsize=12.5, pad=10)
        ax.tick_params(axis="x", length=0, labelsize=11, pad=6)
        ax.grid(axis="x", color=RULE, linewidth=0.5)
        ax.set_axisbelow(True)
        ax.set_ylim(-0.6, len(MODELS) - 0.4)
        return ax

    plot_top, plot_h = 3.2, 4.4
    text(left, 2.5, "Combined score", 20, True, heading=True)
    text(left, 2.82, "higher is better  ·  whiskers ±1 se", 12, color=MUTED)
    ax = axis(0.215, 0.36, plot_top, plot_h)
    ax.set_yticks(rows, [f"{NAMES[m]}  ·  {label(groups[m]['effort'])}" for m in MODELS])
    for tick, m in zip(ax.get_yticklabels(), MODELS, strict=True):
        tick.set_fontweight(700 if m == "ergo" else 400)
    lo_v = min(
        [groups[m]["combined"]["mean"] - groups[m]["combined"]["se"] for m in MODELS]
        + [groups["ergo"]["combined_unjudged_zero"]]
    )
    hi_v = max(groups[m]["combined"]["mean"] + groups[m]["combined"]["se"] for m in MODELS)
    lo, hi = math.floor(lo_v / 5) * 5 - 2, math.ceil(hi_v) + 2
    ax.set_xlim(lo, hi)
    for y, m in zip(rows, MODELS, strict=True):
        c = groups[m]["combined"]
        ax.errorbar(
            [c["mean"]],
            [y],
            xerr=[c["se"]],
            fmt=MARKERS[m],
            color=COLORS[m],
            markersize=11,
            markeredgecolor=INK,
            markeredgewidth=0.6,
            ecolor=INK,
            elinewidth=0.8,
            capsize=3,
            zorder=3,
        )
        ax.annotate(
            f"{c['mean']:.1f}",
            (c["mean"] + c["se"], y),
            xytext=(8, 0),
            textcoords="offset points",
            va="center",
            fontsize=11,
            fontfamily="IBM Plex Mono",
            color=INK,
        )
    zero = groups["ergo"]["combined_unjudged_zero"]
    ergo_y = rows[0]
    ax.plot(
        [zero, groups["ergo"]["combined"]["mean"]],
        [ergo_y, ergo_y],
        color=COLORS["ergo"],
        lw=1,
        ls=":",
        zorder=2,
    )
    ax.plot(
        [zero],
        [ergo_y],
        marker=MARKERS["ergo"],
        markersize=10,
        markerfacecolor=PAPER,
        markeredgecolor=COLORS["ergo"],
        markeredgewidth=1.6,
        linestyle="none",
        zorder=3,
    )
    ax.annotate(
        f"{zero:.1f} with 4 unjudged runs as 0",
        (zero, ergo_y),
        xytext=(0, -16),
        textcoords="offset points",
        ha="left",
        va="center",
        fontsize=10,
        color=MUTED,
    )

    text(0.66, 2.5, "Time per task", 20, True, heading=True)
    text(0.66, 2.82, "mean minutes  ·  lower is faster", 12, color=MUTED)
    ax = axis(0.66, 0.28, plot_top, plot_h)
    ax.set_yticks(rows, [""] * len(MODELS))
    top = max(groups[m]["minutes"] for m in MODELS)
    ax.set_xlim(0, top * 1.22)
    for y, m in zip(rows, MODELS, strict=True):
        v = groups[m]["minutes"]
        ax.barh([y], [v], height=0.55, color=COLORS[m], edgecolor=INK, linewidth=0.5, zorder=2)
        ax.annotate(
            f"{v:.1f}",
            (v, y),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=11,
            fontfamily="IBM Plex Mono",
            color=INK,
        )

    others = [m for m in MODELS if m != "ergo"]
    require(
        all(groups[m]["n"] == 23 for m in MODELS)
        and [m for m in others if groups[m]["combined"]["n"] < 23] == [],
        "run or judged counts changed; reword the footnote",
    )
    text(
        left,
        8.3,
        "23 runs per row; each lab's best published column. Ergo: one column at Kiro's default "
        "(Kiro withdrew its effort levels), 19 of 23 judged.",
        11,
        color=MUTED,
    )
    text(
        left,
        8.62,
        "Judges: GPT-6.1 Sol and Grok 4.6 for Ergo; Muse Spark 1.3 with GPT-6.1 Sol (Fable 5.2, "
        "Grok 4.7) or Grok 4.6 (GPT-6.2 Astra, Gemini 4 Neon). Harnesses differ.",
        11,
        color=MUTED,
    )

    args.output.mkdir(parents=True, exist_ok=True)
    out = args.output / f"{STEM}.png"
    fig.savefig(out, facecolor=PAPER)
    fig.savefig(out.with_suffix(".svg"), facecolor=PAPER)
    plt.close(fig)
    table = args.output / f"{STEM}.csv"
    with table.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(
            [
                "model",
                "lab",
                "effort",
                "n",
                "judged",
                "combined",
                "combined_se",
                "combined_unjudged_zero",
                "code_quality",
                "passed",
                "minutes",
                "kiro_credits_per_task",
                "protocol",
            ]
        )
        for m in MODELS:
            g = groups[m]
            w.writerow(
                [
                    NAMES[m],
                    LABS.get(m, "Amazon"),
                    g["effort"],
                    g["n"],
                    g["combined"]["n"],
                    f"{g['combined']['mean']:.4f}",
                    f"{g['combined']['se']:.4f}",
                    f"{g['combined_unjudged_zero']:.4f}",
                    f"{g['code_quality']:.4f}",
                    g["passed"],
                    f"{g['minutes']:.4f}",
                    f"{g['credits']:.4f}" if "credits" in g else "",
                    g["protocol"],
                ]
            )
    save(
        out.with_suffix(".json"),
        {
            "final": True,
            "sources": sources,
            "png_sha256": digest(out.read_bytes()),
            "table": table.name,
        },
    )
    print(out)
    for m in MODELS:
        g = groups[m]
        print(
            f"  {NAMES[m]:<18} {g['effort']:<10} {g['combined']['mean']:.2f} "
            f"cq {g['code_quality']:.2f} passed {g['passed']} min {g['minutes']:.1f}"
        )


if __name__ == "__main__":
    main()
