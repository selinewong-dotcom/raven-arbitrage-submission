"""Plot the measured time-to-value checkpoints in a saved research benchmark."""
import argparse
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from statistics import median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle


RESULTS = Path(__file__).resolve().parents[1] / "results"
BUDGETS = (1, 5, 10, 50)
ORDERS = {"traversal": "Traversal order", "marginal": "Marginal rate", "bound": "Profit upper bound"}
PANELS = (("mainnet-26553595", "Ethereum block 26,553,595", "wei"),
          ("dense-190", "Dense synthetic graph", "base units"))


def measurements(rows):
    shares = defaultdict(list)
    references = {}
    for row in rows:
        reference = row["searches"]["reference"]["accuracy"]["reference_best_verified_profit"]
        references[row["seed"]] = reference
        if reference is None or reference <= 0:
            continue
        for order in ORDERS:
            for trace in row["time_to_value"].get(order, []):
                for reading in trace["deadlines"]:
                    profit = reading.get("best_profit")
                    if profit is None or reading["budget_ms"] not in BUDGETS:
                        continue
                    if not 0 <= profit <= reference:
                        raise ValueError(f"Profit outside the reference range for {row['workload']}/{order}")
                    shares[order, reading["budget_ms"]].append(Fraction(profit, reference))
    return shares, references


def share_label(share):
    if share == 0 or share == 1:
        return f"{int(100 * share)}%"
    value = float(100 * share)
    if value < 0.1:
        return "<0.1%"
    if value > 99.9:
        return ">99.9%"
    return f"{value:.1f}%"


def reference_label(references, unit):
    if not references:
        return "No reference measurement"
    values = [f"{v:,}" if v is not None else "missing" for _, v in sorted(references.items())]
    if len(set(values)) == 1:
        return f"Reference best: {values[0]} {unit}"
    pairs = ", ".join(f"{s}: {v}" for s, v in zip(sorted(references), values))
    return f"Reference best by seed ({unit}): {pairs}"


def plot(report, output):
    fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.05))
    fig.subplots_adjust(left=.165, right=.985, bottom=.31, top=.655, wspace=.25)
    ink = "#193640"
    cmap = LinearSegmentedColormap.from_list("profit_share", ("#edf4f3", "#57b4a4", "#00564e"))
    fig.suptitle("How much profit had the search found by each deadline?", x=.025, y=.97,
                 ha="left", fontsize=17, fontweight="bold", color=ink)
    fig.text(.026, .865, "Median share of the completed reference search’s best verified gross profit"
             "   |   Cycles of 2 to 4 swaps", color=ink, fontsize=10.5)

    for ax, (workload, title, unit) in zip(axes, PANELS):
        rows = [r for r in report["rows"] if r["workload"] == workload and r["max_hops"] == 4]
        shares, references = measurements(rows)
        pools = f"   ·   {rows[0]['pools']} pools" if rows else ""
        ax.set_title(title + pools, loc="left", color=ink, fontweight="bold", fontsize=11.5, pad=10)
        sample_counts = {len(v) for v in shares.values() if v}
        for y, order in enumerate(ORDERS):
            for x, ms in enumerate(BUDGETS):
                values = shares.get((order, ms), [])
                share = median(values) if values else None
                fill = cmap(float(share)) if values else "#ececec"
                ax.add_patch(Rectangle((x - .5, y - .5), 1, 1, facecolor=fill,
                                       edgecolor="white", linewidth=2))
                label = share_label(share) if values else "n/a"
                if values and len(sample_counts) > 1:
                    label += f"\n(n={len(values)})"
                ax.text(x, y, label, ha="center", va="center", fontsize=10.5,
                        color="white" if values and share >= .70 else ink)
        ax.set(xticks=range(len(BUDGETS)), xticklabels=[f"{t} ms" for t in BUDGETS],
               yticks=range(len(ORDERS)), xlim=(-.5, len(BUDGETS) - .5),
               ylim=(len(ORDERS) - .5, -.5))
        ax.set_yticklabels(list(ORDERS.values()) if ax is axes[0] else [""] * len(ORDERS))
        ax.tick_params(length=0, pad=5, labelsize=10, colors=ink)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.text(0, -.27, reference_label(references, unit), transform=ax.transAxes, fontsize=9,
                color=ink)
        if len(sample_counts) == 1:
            ax.text(0, -.43, f"{sample_counts.pop()} timed traces per reported cell",
                    transform=ax.transAxes, fontsize=9, color=ink)
    fig.text(.026, .045, "Each trace is normalized to its own workload and seed. "
             "Zero means no positive quote by that deadline. An unavailable share is marked n/a.",
             color=ink, fontsize=9)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=200, facecolor="white")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=RESULTS / "research-cycles.json")
    parser.add_argument("--output", type=Path, default=RESULTS / "research-time-to-value.png")
    args = parser.parse_args()
    plot(json.loads(args.input.read_text()), args.output)


if __name__ == "__main__":
    main()
