"""Plot the recorded comparison between Rust and the former Python reserve reader."""
import json
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS = Path(__file__).resolve().parents[1] / "results"


def main():
    data = json.loads((RESULTS / "capture-comparison.json").read_text())
    fig, ax = plt.subplots(figsize=(7.1, 3.2))
    fig.subplots_adjust(left=.18, right=.94, top=.70, bottom=.22)
    fig.text(.05,.92,"Time to refresh 300 pool reserves",fontsize=17,weight="bold",color="#193640")
    fig.text(.05,.81,f"Ethereum block {data['block']:,}  ·  six runs per reader  ·  lower is faster",fontsize=10,color="#405761")
    maximum = max(r["seconds"] for name in ("rust","python") for r in data[name])
    for y, (name,color) in enumerate([("python","#a34b1b"),("rust","#006e67")]):
        values = sorted(r["seconds"] for r in data[name])
        middle = median(values)
        ax.hlines(y,min(values),max(values),color=color,alpha=.4)
        offsets = [-.07,.07,-.07,.07,-.07,.07]
        ax.scatter(values,[y+o for o in offsets],color=color,s=20,alpha=.6)
        ax.scatter(middle,y,color=color,s=58,marker="D")
        ax.annotate(f"{middle:.2f} s",(max(values),y),xytext=(7,0),textcoords="offset points",va="center",color=color)
    ax.set(yticks=[0,1],yticklabels=["Python","Rust"],ylim=(-.5,1.5),xlim=(0,maximum*1.22),xlabel="Elapsed seconds   ·   Diamond shows the median")
    ax.grid(axis="x",alpha=.22)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0,pad=6)
    fig.savefig(RESULTS / "capture-latency.png",dpi=170,bbox_inches="tight",pad_inches=.25)
    plt.close(fig)


if __name__ == "__main__":
    main()
