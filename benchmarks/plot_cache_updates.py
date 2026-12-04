"""Plot route coverage and full-ranking latency from the saved cache update study."""

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter


RESULTS = Path(__file__).resolve().parents[1] / "results"
POLICIES = (
    ("retain", "Reuse unaffected quotes", "#006961", "o"),
    ("drop", "Clear the cache", "#a74d21", "s"),
    ("fresh_pruned", "Fresh pruned scan", "#526582", "^"),
)


def route_share(row):
    return 100 * row["dirty_routes"] / row["structural_routes"]


def plot(report, output):
    rows = report["rows"]
    observed, = [row for row in rows if row["kind"] == "observed"]
    cohorts = {
        group: {row["changed_pools"]: row for row in rows if row["cohort"] == group}
        for group in ("busy", "quiet")
    }
    counts = sorted(cohorts["busy"].keys() & cohorts["quiet"].keys())
    if not counts:
        raise ValueError("The chart requires matched busy and quiet pool groups")

    fig, (coverage, timing) = plt.subplots(
        1, 2, figsize=(11.2, 5.6), gridspec_kw={"width_ratios": (0.9, 1.2)}
    )
    fig.subplots_adjust(left=0.075, right=0.975, top=0.76, bottom=0.32, wspace=0.29)
    fig.suptitle("When does it pay to reuse cached routes?", x=0.036, y=0.97,
                 ha="left", weight="bold", fontsize=18, color="#18323a")
    fig.text(0.037, 0.87, "Updates use recorded reserve changes. Each timed method returns the full ranking.",
             color="#455762", fontsize=10.5)

    coverage.set_title("Which pools changed?", loc="left", fontsize=12, weight="bold", pad=12)
    for group, label, offset, color in (
        ("busy", "Most routes per pool", -0.19, "#256860"),
        ("quiet", "Fewest nonzero routes per pool", 0.19, "#93aeb9"),
    ):
        coverage.bar([i + offset for i in range(len(counts))],
                     [route_share(cohorts[group][n]) for n in counts],
                     width=0.36, color=color, label=label, zorder=2)
    coverage.set(xticks=range(len(counts)), xticklabels=counts, ylim=(0, 105),
                 xlabel="Number of pools changed", ylabel="Share of structural routes affected")
    coverage.yaxis.set_major_formatter(PercentFormatter(xmax=100))
    coverage.legend(frameon=False, loc="upper left", bbox_to_anchor=(-0.04, -0.23), fontsize=9)

    timing.set_title("How long until a full ranking is ready?", loc="left",
                     fontsize=12, weight="bold", pad=12)
    observed_share = route_share(observed)
    timing.axvline(observed_share, color="#737b80", ls=":", lw=1.1)
    controlled = [row for row in rows if row["kind"] != "observed"]
    for key, label, color, marker in POLICIES:
        timing.scatter([route_share(row) for row in controlled],
                       [row["policies"][key]["median_ms"] for row in controlled],
                       marker=marker, color=color, s=30, alpha=0.75, linewidths=0,
                       label=label, zorder=2)
        timing.scatter(observed_share, observed["policies"][key]["median_ms"],
                       marker=marker, color=color, s=85, edgecolors="#142830", linewidths=1.2,
                       zorder=3)
    timing.set(xlim=(-4, 104), xlabel="Share of structural routes affected",
               ylabel="Median elapsed time (ms)")
    timing.set_ylim(bottom=0)
    timing.xaxis.set_major_formatter(PercentFormatter(xmax=100))
    timing.legend(frameon=False, loc="upper left", bbox_to_anchor=(-0.04, -0.23),
                  ncol=2, fontsize=9, columnspacing=0.9, handletextpad=0.4)
    for ax in (coverage, timing):
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#dfe5e5", linewidth=0.8)
        ax.tick_params(length=0, pad=6, labelcolor="#354b53")
        for side in ("top", "left", "right"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#b7c5c6")

    fig.text(0.037, 0.077,
             f"Outlined points show the observed transition. {observed['changed_pools']} changed pools "
             f"affected {observed['dirty_routes']} of {observed['structural_routes']} routes ({observed_share:.1f}%).",
             fontsize=10, color="#18323a", weight="bold")
    fig.text(0.037, 0.032,
             "Other points are controlled replays. Indexed timings include applying the update "
             "and querying a previously warmed index.",
             fontsize=9.3, color="#455762")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, facecolor="white", dpi=175)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=RESULTS / "cache-updates.json")
    parser.add_argument("--output", type=Path, default=RESULTS / "cache-updates.png")
    args = parser.parse_args()
    plot(json.loads(args.input.read_text()), args.output)


if __name__ == "__main__":
    main()
