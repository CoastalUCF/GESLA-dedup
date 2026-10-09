"""
Figures for the documentation and presentations (PNG, 200 dpi).

  python docs/figures/make_figures.py

Reads the review decisions (review_app/data) and the pipeline outputs
(../deduplicated_auto_v2 next to the repository, or GESLA_AUTO_V2_DIR) and writes:

  fig_workflow_counts.png    stations at each step of the workflow
  fig_round_accuracy.png     share of groups the automated method got right, per review round
  fig_final_actions.png      final action of every reviewed station
  fig_output_source.png      how each group's output was produced, by review status
"""
import json
import os

import matplotlib.pyplot as plt
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(REPO, "..")))
DATA = os.path.join(REPO, "review_app", "data")
AUTO_V2 = os.environ.get("GESLA_AUTO_V2_DIR", os.path.join(GESLA_ROOT, "deduplicated_auto_v2"))

# reference palette (light mode)
SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a"]
GRID_DARK = "#8a8985"  # neutral, for groups not yet reviewed

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "font.family": "DejaVu Sans", "font.size": 11, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
})


def _finish(ax, title, path, bottom=0.0):
    ax.set_title(title, loc="left", fontsize=13, color=INK, pad=12)
    ax.figure.tight_layout(rect=(0, bottom, 1, 1))
    ax.figure.savefig(os.path.join(HERE, path), dpi=200)
    plt.close(ax.figure)
    print("wrote", path)


def _hbar(labels, values, title, path, fmt="{:,}", xlabel="", note=""):
    fig, ax = plt.subplots(figsize=(9, 0.6 * len(labels) + 1.2 + (0.5 if note else 0)))
    y = range(len(labels))[::-1]
    ax.barh(list(y), values, color=SERIES[0], height=0.6)
    for yi, v in zip(y, values):
        ax.text(v, yi, "  " + fmt.format(v), va="center", color=INK, fontsize=10)
    ax.set_yticks(list(y), labels)
    ax.set_xlim(0, max(values) * 1.15)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel(xlabel)
    bottom = 0.0
    if note:
        import textwrap
        fig.text(0.01, 0.02, textwrap.fill(note, 105), fontsize=9, color=INK2, ha="left", va="bottom")
        bottom = 0.11
    _finish(ax, title, path, bottom)


def main():
    screening = pd.read_csv(os.path.join(DATA, "screening_v2.csv"))
    review = pd.read_csv(os.path.join(DATA, "review_v2.csv"), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    rounds = json.load(open(os.path.join(DATA, "review_rounds.json"), encoding="utf-8"))
    decisions = pd.read_csv(os.path.join(AUTO_V2, "decisions_v2.csv"))
    comparison = pd.read_csv(os.path.join(AUTO_V2, "comparison_v2.csv"))

    # 1. workflow counts
    n_cand = len(screening)
    n_clean = int((screening["Quality"] == "No obvious issues").sum())
    n_rev = int(screening["Included"].sum())
    _hbar(["GESLA-4.1 station files",
           "Within 2 km of another station\n(candidate duplicates)",
           f"of which: no obvious issues\n({n_cand - n_clean:,} screened out for QC/datum flags)",
           "of which: reviewed\n(2+ clean stations left in the group)"],
          [6682, n_cand, n_clean, n_rev],
          "Stations at each step", "fig_workflow_counts.png", xlabel="stations",
          note=(f"{n_clean - n_rev:,} clean stations were left alone in their group once the others were screened out: "
                f"no duplicate left, so they were not reviewed and are kept unchanged."))

    # 2. accuracy per review round
    acc, labels = [], []
    for r in rounds:
        sub = review[(review["Round"] == str(r["round"]))]
        groups = [g for _, g in sub.groupby("Group") if (g["Action"] != "").any()]
        if not groups:
            continue
        wrong = sum(any(a and (a == "SPECIAL" or a != s) for a, s in zip(g["Action"], g["AutoAction"])) for g in groups)
        acc.append(100.0 * (len(groups) - wrong) / len(groups))
        labels.append(f"{r['label']}\n{len(groups)} groups")
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.bar(labels, acc, color=SERIES[0], width=0.55)
    for x, v in enumerate(acc):
        ax.text(x, v + 1.5, f"{v:.1f}%", ha="center", color=INK, fontsize=11)
    ax.set_ylim(0, 108)
    ax.set_ylabel("groups needing no correction (%)")
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    _finish(ax, "Automated result correct, per review round", "fig_round_accuracy.png")

    # 3. final action per reviewed station
    counts = decisions["FinalAction"].value_counts()
    order = [a for a in ("MERGE", "KEEP", "DROP", "SPECIAL") if a in counts]
    names = {"MERGE": "Merged", "KEEP": "Kept as its own record", "DROP": "Dropped", "SPECIAL": "Special"}
    _hbar([names[a] for a in order], [int(counts[a]) for a in order],
          "Final action of the 2,481 stations in the review list", "fig_final_actions.png", xlabel="stations")

    # 4. how each group's output was produced, by review status
    def source(row):
        out = row["Outcome"]
        if out.startswith("INDIVIDUAL FIX"):
            return "Individual fix"
        if "pending" in out:
            return "Pending review"
        return "Version 1 result kept" if "version 1" in out.lower() else "Version 2 result"
    comparison["Source"] = comparison.apply(source, axis=1)
    table = comparison.pivot_table(index="Status", columns="Source", values="Group", aggfunc="count", fill_value=0)
    statuses = [s for s in ("approved", "corrected", "not reviewed") if s in table.index]
    colour = {"Version 1 result kept": SERIES[1], "Version 2 result": SERIES[0], "Individual fix": SERIES[2],
              "Pending review": GRID_DARK}
    sources = [s for s in ("Version 1 result kept", "Version 2 result", "Individual fix", "Pending review") if s in table.columns]
    fig, ax = plt.subplots(figsize=(8.5, 4.4))
    width = 0.8 / len(sources)
    for k, src in enumerate(sources):
        xs = [i + (k - (len(sources) - 1) / 2) * width for i in range(len(statuses))]
        vals = [int(table.loc[s, src]) for s in statuses]
        ax.bar(xs, vals, width=width - 0.03, color=colour[src], label=src)
        for x, v in zip(xs, vals):
            if v:
                ax.text(x, v + max(table.values.max() * 0.01, 1), f"{v}", ha="center", color=INK, fontsize=9)
    ax.set_xticks(range(len(statuses)), [s.capitalize() for s in statuses])
    ax.set_ylabel("groups")
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="upper center")
    ax.set_ylim(0, table.values.max() * 1.12)
    _finish(ax, "How each group's output was produced", "fig_output_source.png")


if __name__ == "__main__":
    main()
