"""Regenerate the paper figures with python3 -m benchmarks.plot_results (Matplotlib)."""
import json
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

from benchmarks.sizing_study import RESULTS

METHODS = [
    ("raven", "Raven", "#006e67", "o"),
    ("golden", "Flashbots golden section", "#a34b1b", "s"),
    ("continuous", "Wang et al. closed form", "#526389", "^"),
]


def format_axis(ax):
    ax.set_axisbelow(True)
    ax.grid(axis="x", color="#e2e6e8", lw=.8)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0, pad=6)


def save(fig, name):
    fig.savefig(RESULTS / name, dpi=170, bbox_inches="tight", pad_inches=.25)
    plt.close(fig)


def main():
    comparison = json.loads((RESULTS / "comparison.json").read_text())
    study = json.loads((RESULTS / "sizing-reference.json").read_text())
    golden = {(s,i): p for s,i,p in study["golden"]}
    columns = comparison["sizing"]["case_columns"]
    cases = [dict(zip(columns, row)) for row in comparison["sizing"]["cases"]]
    for case in cases:
        case["golden"] = golden[case["seed"], case["index"]]
    positive = [case for case in cases if case["oracle"] > 0]
    plt.rcParams.update({"font.size": 10, "text.color": "#192d36", "axes.labelcolor": "#192d36",
                         "xtick.color": "#425761", "ytick.color": "#425761", "axes.titlepad": 12})
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [1.15, 1]})
    fig.subplots_adjust(left=.12, right=.95, bottom=.24, top=.78, wspace=.55)
    fig.suptitle("Integer trade sizing on identical V2 cycles", x=.035, ha="left", weight="bold", fontsize=18)
    left.set_title("A   Exact optimum recovered", loc="left", weight="bold", fontsize=12)
    right.set_title("B   Time to size both directions", loc="left", weight="bold", fontsize=12)
    counts = []
    for j, hop in enumerate([2, 3, 4]):
        subset = [c for c in positive if c["hops"] == hop]
        counts.append(f"{hop} hops\n(n = {len(subset)})")
        for k, (key, label, color, marker) in enumerate(METHODS):
            rate = 100 * sum(c[key] == c["oracle"] for c in subset) / len(subset)
            left.scatter(rate, 2-j+(1-k)*.15, s=48, c=color, marker=marker, label=label if j == 0 else None)
    left.set(yticks=[2,1,0], yticklabels=counts, xticks=range(0,101,25), xlim=(-3,104), ylim=(-.4,2.4),
             xlabel="Share of profitable rings (%)")
    for j, (key, label, color, marker) in enumerate(METHODS):
        seed_times = [median(us for s,_,method,us in study["timing"] if s == seed and method == key)
                      for seed in comparison["seeds"]]
        value = median(seed_times)
        right.hlines(2-j, min(seed_times), max(seed_times), color=color, lw=2)
        right.scatter(value, 2-j, color=color, marker=marker, s=55)
        right.annotate(f"{value:.2f}", (max(seed_times), 2-j), xytext=(6,0),
                       textcoords="offset points", va="center", color=color, weight="bold")
    right.set(yticks=[2,1,0], yticklabels=["Raven","Flashbots","Wang et al."], ylim=(-.4,2.4),
              xlim=(0,max(us for _,_,_,us in study["timing"])*1.15), xlabel="Microseconds per ring (lower is faster)")
    for ax in (left,right):
        format_axis(ax)
    fig.legend(*left.get_legend_handles_labels(), loc="lower center", ncol=3, frameon=False)
    save(fig, "sizing-comparison.png")

    fig, ax = plt.subplots(figsize=(8.9, 3.4))
    fig.subplots_adjust(left=.19, right=.92, bottom=.25, top=.80)
    ax.set_title("How much scan time does pruning save?", loc="left", weight="bold", fontsize=17)
    labels = []
    for i, row in enumerate(comparison["throughput"]):
        labels.append(f"{row['shape'].capitalize()}\n{row['pools']:,} pools")
        for j, (method, label, color, marker) in enumerate([
                ("raven", "Raven with pruning", "#006e67", "o"),
                ("reference", "Raven without pruning", "#586779", "s")]):
            stats = row["ms"][method]
            y = 2-i+.13-j*.26
            ax.plot([stats["median"], stats["p95"]], [y,y], color=color, lw=2)
            ax.scatter(stats["p95"], y, marker="|", s=65, color=color)
            ax.scatter(stats["median"], y, marker=marker, s=42, color=color, label=label if i==0 else None)
    ax.set_xscale("log")
    ax.set(xticks=[1,2,5,10,20,50,100,150], xlim=(1,155), ylim=(-.4,2.4),
           yticks=[2,1,0], yticklabels=labels, xlabel="Milliseconds per scan (log scale)    ·    Marker = median, line ends at 95th percentile")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_: f"{x:g}"))
    ax.minorticks_off()
    format_axis(ax)
    fig.legend(*ax.get_legend_handles_labels(), loc="lower center", ncol=2, frameon=False)
    save(fig, "scan-latency.png")


if __name__ == "__main__":
    main()
