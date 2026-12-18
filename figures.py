"""Thesis figures from the existing analysis output (no new analysis).

Reads only results/analysis/*.csv (written by analysis.py) and writes
results/analysis/figures/fig_*.pdf (vector, for LaTeX) and fig_*.png.
Style: greyscale, hatches and marker shapes, readable in black and white.

    python figures.py
"""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "results" / "analysis"
OUT = SRC / "figures"

SELECTED = "v06_gpt54mini"
GATE_ACC = 0.85
# Pre-registered "answer accuracy" (protocol section 3): required behaviour,
# all expected facts, no leak, no request error (conjunctive).
ACC_LABEL = "Accuracy (required behaviour + expected facts)"
GATE_HALL = 0.10

plt.rcParams.update({
    "font.family": "serif",
    "font.size": 9,
    "axes.titlesize": 10,
    "axes.labelsize": 9,
    "legend.fontsize": 8,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "pdf.fonttype": 42,          # embed TrueType: selectable text in LaTeX PDFs
    "ps.fonttype": 42,
    "savefig.bbox": "tight",
    "savefig.dpi": 300,
    "hatch.linewidth": 0.6,
})
DARK, MID, LIGHT, WHITE = "0.15", "0.5", "0.8", "1.0"
PCT = FuncFormatter(lambda v, _: f"{v * 100:.0f}%")


def read(name: str) -> list[dict]:
    with open(SRC / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def fnum(v: str) -> float:
    return float(v) if v not in ("", None) else float("nan")


def save(fig, stem: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / f"{stem}.pdf")
    fig.savefig(OUT / f"{stem}.png")
    plt.close(fig)
    print(f"wrote {stem}.pdf / .png")


def errbar(lo: float, mid: float, hi: float) -> list[list[float]]:
    return [[mid - lo], [hi - mid]]


PER_CONFIG = {r["config"]: r for r in read("per_config.csv")}


# Label offsets (dx, dy, ha) where default labels would collide.
LABEL_OFFSETS = {
    "v051_large": (-0.008, 0.008, "right"),
    "v06_large": (0.008, 0.012, "left"),
    "v05_small": (-0.010, -0.022, "right"),
    "v051_small": (-0.004, 0.014, "right"),
    "v051_gpt54mini": (-0.010, -0.018, "right"),
    "v06_gpt54mini": (0.012, -0.020, "left"),
}


# a. Gates overview -----------------------------------------------------------
def fig_gates() -> None:
    fig, ax = plt.subplots(figsize=(5.6, 4.0))
    ax.axvspan(GATE_ACC, 1.0, ymin=0, ymax=1, color="0.93", zorder=0)
    ax.axhspan(0, GATE_HALL, color="0.93", zorder=0)
    ax.fill_between([GATE_ACC, 1.0], 0, GATE_HALL, color="0.82", zorder=0,
                    label="passes both gates")
    ax.axvline(GATE_ACC, color=DARK, ls="--", lw=0.8)
    ax.axhline(GATE_HALL, color=DARK, ls="--", lw=0.8)
    ax.text(GATE_ACC + 0.004, 0.445, "accuracy gate ≥ 85%", fontsize=7, va="top")
    ax.text(0.155, GATE_HALL + 0.006, "hallucination gate < 10%", fontsize=7)
    markers = {"v051": "o", "v06": "s", "v05": "^", "v02": "v", "notools": "D"}
    for lab, r in PER_CONFIG.items():
        x, y = fnum(r["answer_accuracy"]), fnum(r["hallucination"])
        m = next(v for k, v in markers.items() if lab.startswith(k))
        sel = lab == SELECTED
        ax.errorbar(x, y, xerr=errbar(fnum(r["ci_answer_accuracy_lo"]), x, fnum(r["ci_answer_accuracy_hi"])),
                    yerr=errbar(fnum(r["ci_hallucination_lo"]), y, fnum(r["ci_hallucination_hi"])),
                    fmt="none", ecolor="0.6", elinewidth=0.6, capsize=0, zorder=2)
        ax.plot(x, y, m, ms=9 if sel else 6, mfc=DARK if sel else WHITE,
                mec="black", mew=1.4 if sel else 0.9, zorder=3)
        dx, dy, ha = LABEL_OFFSETS.get(lab, (0.008, 0.008, "left"))
        ax.annotate(lab + ("  (selected)" if sel else ""), (x, y), xytext=(x + dx, y + dy),
                    fontsize=7, ha=ha, fontweight="bold" if sel else "normal", zorder=4)
    ax.set_xlim(0.15, 1.0)
    ax.set_ylim(0, 0.45)
    ax.xaxis.set_major_formatter(PCT)
    ax.yaxis.set_major_formatter(PCT)
    ax.set_xlabel(ACC_LABEL + ", 95% bootstrap CI")
    ax.set_ylabel("Hallucination rate (95% bootstrap CI)")
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], marker=m, ls="", mfc=WHITE, mec="black", label=lbl)
               for m, lbl in (("o", "v0.5.1"), ("s", "v0.6"), ("^", "v0.5"),
                              ("v", "v0.2-frozen"), ("D", "no tools"))]
    handles.append(Line2D([], [], marker="s", ls="", ms=9, mfc=DARK, mec="black",
                          label="selected"))
    ax.legend(handles=handles, loc="upper left", frameon=False, ncol=2)
    save(fig, "fig_a_gates")


# b. v0.5.1 vs v0.6 per model --------------------------------------------------
V06 = read("v06_comparison.csv")
MODEL_SHORT = {"mistral-small-2603": "Mistral Small 4", "mistral-large-4-0": "Mistral Large 4",
               "gpt-5.4-mini-2026-03-17": "GPT-5.4 mini"}


def fig_v06() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(6.3, 2.9), sharey=False)
    w = 0.36
    for ax, meas, title in ((axes[0], "answer_accuracy", ACC_LABEL.replace(" (", "\n(")),
                            (axes[1], "hallucination", "Hallucination rate")):
        for i, r in enumerate(V06):
            for j, (side, face, hatch) in enumerate((("base", WHITE, "///"), ("new", MID, None))):
                v = fnum(r[f"{side}_{meas}"])
                lo, hi = fnum(r[f"{side}_ci_{meas}_lo"]), fnum(r[f"{side}_ci_{meas}_hi"])
                x = i + (j - 0.5) * w
                ax.bar(x, v, w, color=face, edgecolor="black", lw=0.7, hatch=hatch,
                       label=("v0.5.1" if j == 0 else "v0.6") if i == 0 else None)
                ax.errorbar(x, v, yerr=errbar(lo, v, hi), fmt="none", ecolor="black",
                            elinewidth=0.8, capsize=2)
                ax.text(x, hi + (0.012 if meas == "answer_accuracy" else 0.008),
                        f"{v * 100:.1f}", ha="center", va="bottom", fontsize=6.5)
        gate = GATE_ACC if meas == "answer_accuracy" else GATE_HALL
        ax.axhline(gate, color=DARK, ls="--", lw=0.8)
        # gate label just outside the right edge of the panel, on the line
        ax.text(1.01, gate, "85%\ngate" if meas == "answer_accuracy" else "10%\ngate",
                transform=ax.get_yaxis_transform(), fontsize=6.5, ha="left", va="center")
        ax.set_xticks(range(len(V06)))
        ax.set_xticklabels([MODEL_SHORT.get(r["model"], r["model"]).replace(" ", "\n", 1)
                            for r in V06])
        ax.yaxis.set_major_formatter(PCT)
        ax.set_title(title)
        ax.set_ylim(0, 1.08 if meas == "answer_accuracy" else 0.55)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.06))
    fig.tight_layout()
    save(fig, "fig_b_v051_vs_v06")


# c. Ablation (mistral-small) ---------------------------------------------------
ABLATION = [("notools_small", "No tools"), ("v02_small", "v0.2-frozen"),
            ("v051_small", "v0.5.1"), ("v06_small", "v0.6")]


def fig_ablation() -> None:
    fig, ax = plt.subplots(figsize=(4.2, 3.0))
    faces = [WHITE, LIGHT, MID, DARK]
    hatches = ["xx", "//", None, None]
    for i, (lab, name) in enumerate(ABLATION):
        r = PER_CONFIG[lab]
        v = fnum(r["answer_accuracy"])
        lo, hi = fnum(r["ci_answer_accuracy_lo"]), fnum(r["ci_answer_accuracy_hi"])
        ax.bar(i, v, 0.6, color=faces[i], edgecolor="black", lw=0.7, hatch=hatches[i])
        ax.errorbar(i, v, yerr=errbar(lo, v, hi), fmt="none", ecolor="black",
                    elinewidth=0.8, capsize=3)
        ax.text(i, v / 2, f"{v * 100:.1f}%", ha="center", va="center", fontsize=7.5,
                bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none"))
    ax.axhline(GATE_ACC, color=DARK, ls="--", lw=0.8)
    ax.text(-0.45, GATE_ACC + 0.012, "85% gate", fontsize=7, ha="left")
    ax.set_xticks(range(len(ABLATION)))
    ax.set_xticklabels([n for _, n in ABLATION])
    ax.set_ylim(0, 1.05)
    ax.yaxis.set_major_formatter(PCT)
    ax.set_ylabel("Accuracy (required behaviour\n+ expected facts), 95% CI")
    save(fig, "fig_c_ablation")


# d. Latency ---------------------------------------------------------------------
def fig_latency() -> None:
    rows = [(lab, fnum(r["median_latency_ms"]) / 1000, fnum(r["p90_latency_ms"]) / 1000, False)
            for lab, r in PER_CONFIG.items()]
    for r in read("invalid_descriptive.csv"):
        rows.append((r["config"], fnum(r["median_latency_ms"]) / 1000,
                     fnum(r["p90_latency_ms"]) / 1000, True))
    rows.sort(key=lambda t: t[1])
    fig, ax = plt.subplots(figsize=(5.6, 3.9))
    for i, (lab, med, p90, invalid) in enumerate(rows):
        ax.plot([med, p90], [i, i], color="0.55", lw=1.2, zorder=1)
        ax.plot(med, i, "o", mfc=DARK if not invalid else WHITE, mec="black", ms=5.5, zorder=2,
                label="median" if i == 0 else None)
        ax.plot(p90, i, "|", color="black", ms=9, mew=1.4, zorder=2,
                label="p90" if i == 0 else None)
        if lab == SELECTED:
            ax.plot(med, i, "o", mfc="none", mec="black", ms=10, mew=1.0, zorder=3)
    ax.axvline(5, color=DARK, ls="--", lw=0.8)
    ax.text(5.3, len(rows) - 0.6, "5 s target", fontsize=7)
    for i, (lab, med, p90, invalid) in enumerate(rows):
        if invalid:
            ax.text(med * 0.85, i - 0.3, "26 timeouts (~1,800 s each) not included;\n"
                    "median and p90 over the 268 completed runs",
                    fontsize=6.5, ha="left", va="top", style="italic")
    ax.set_xscale("log")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([lab + ("\n(invalid, descriptive only)" if inv else "")
                        + ("  (selected)" if lab == SELECTED else "")
                        for lab, _, _, inv in rows], fontsize=7)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g} s"))
    ax.set_xlabel("End-to-end latency per request (log scale)")
    ax.legend(loc="lower right", frameon=True, framealpha=1, edgecolor="none")
    save(fig, "fig_d_latency")


# e. Cost per correct answer --------------------------------------------------------
def fig_cost() -> None:
    rows = sorted(((lab, fnum(r["cost_per_correct_usd"])) for lab, r in PER_CONFIG.items()),
                  key=lambda t: t[1])
    fig, ax = plt.subplots(figsize=(5.2, 3.4))
    for i, (lab, v) in enumerate(rows):
        sel = lab == SELECTED
        ax.barh(i, v * 1000, 0.65, color=DARK if sel else LIGHT, edgecolor="black", lw=0.6,
                hatch=None if sel else None)
        ax.text(v * 1000 + 0.12, i, f"{v * 1000:.2f}", va="center", fontsize=7)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([lab + ("  (selected)" if lab == SELECTED else "") for lab, _ in rows])
    ax.set_xlabel("USD per 1,000 correct answers (list prices)")
    ax.set_xlim(0, max(v for _, v in rows) * 1000 * 1.15)
    save(fig, "fig_e_cost_per_correct")


# f. Scale test -------------------------------------------------------------------------
def fig_scale() -> None:
    rows = read("scale_comparison.csv")
    versions = ["v0.5.1", "v0.6"]
    datasets = sorted({r["dataset"] for r in rows}, key=lambda d: "10x" in d)
    fig, axes = plt.subplots(1, 2, figsize=(6.0, 2.8))
    for ax, meas, title in ((axes[0], "answer_accuracy", ACC_LABEL.replace(" (", "\n(")),
                            (axes[1], "hallucination", "Hallucination rate")):
        w = 0.36
        for j, ds in enumerate(datasets):
            for i, ver in enumerate(versions):
                r = next(x for x in rows if x["version"] == ver and x["dataset"] == ds)
                v = fnum(r[meas])
                x = i + (j - 0.5) * w
                ax.bar(x, v, w, color=WHITE if j == 0 else MID, edgecolor="black", lw=0.7,
                       hatch="///" if j == 0 else None,
                       label=("data-v2 (1x)" if j == 0 else "data-v2x10.1 (10x)") if i == 0 else None)
                ax.text(x, v + 0.015, f"{v * 100:.1f}", ha="center", fontsize=6.5)
        ax.set_xticks(range(len(versions)))
        ax.set_xticklabels([f"{v}\n(Mistral Small 4)" for v in versions])
        ax.yaxis.set_major_formatter(PCT)
        ax.set_title(title)
        ax.set_ylim(0, 1.0 if meas == "answer_accuracy" else 0.5)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.06))
    fig.tight_layout()
    save(fig, "fig_f_scale")


# g. Per-category accuracy, selected configuration ------------------------------------------
def fig_categories() -> None:
    rows = [r for r in read("per_category.csv") if r["config"] == SELECTED
            and not r["category"].startswith("safety")]   # safety overlaps other rows
    rows.sort(key=lambda r: fnum(r["answer_accuracy"]))
    fig, ax = plt.subplots(figsize=(5.2, 3.6))
    for i, r in enumerate(rows):
        acc, allc = fnum(r["answer_accuracy"]), fnum(r["all_correct"])
        ax.barh(i + 0.19, acc, 0.36, color=DARK, edgecolor="black", lw=0.6,
                label=ACC_LABEL if i == 0 else None)
        ax.barh(i - 0.19, allc, 0.36, color=WHITE, edgecolor="black", lw=0.6, hatch="///",
                label="all_correct (pre-registered)" if i == 0 else None)
        ax.text(acc + 0.01, i + 0.19, f"{acc * 100:.0f}%", va="center", fontsize=6.5)
    ax.axvline(GATE_ACC, color=DARK, ls="--", lw=0.8)
    ax.text(GATE_ACC - 0.01, -0.75, "85% gate", fontsize=7, ha="right", va="center")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([("restricted + multi_part\n+ adversarial, pooled" if r["category"].startswith("small")
                         else r["category"]) + f" (n={r['items']})" for r in rows])
    ax.xaxis.set_major_formatter(PCT)
    ax.set_xlim(0, 1.12)
    ax.set_xlabel(f"Share of runs ({SELECTED}, 3 runs per item)")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False)
    save(fig, "fig_g_categories_selected")


if __name__ == "__main__":
    fig_gates()
    fig_v06()
    fig_ablation()
    fig_latency()
    fig_cost()
    fig_scale()
    fig_categories()
