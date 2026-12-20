"""Generate topology diagram, SimPy comparative graphs, and CSV metrics."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.sim.experiments import compare_schedulers, run_load_sweep
from src.sim.models import SimulationConfig, TrafficClass

ROOT = Path(__file__).resolve().parent.parent.parent
DIAG_DIR = ROOT / "docs" / "diagrams"
RESULTS_DIR = ROOT / "results"


def ensure_dirs() -> None:
    DIAG_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def generate_topology_diagram() -> Path:
    """Render a crisp, publication-grade network topology and queuing architecture diagram."""
    fig, ax = plt.subplots(figsize=(14, 7.8), dpi=220)
    fig.patch.set_facecolor("#091122")
    ax.set_facecolor("#091122")
    ax.set_xlim(-1.0, 15.0)
    ax.set_ylim(-1.2, 8.2)
    ax.axis("off")

    # Title banner
    ax.text(
        7.0, 7.75,
        "Multi-Router SimPy Network Topology & Packet Scheduling Architecture",
        ha="center", va="center", color="#f1f5f9", fontsize=15, fontweight="bold"
    )
    ax.text(
        7.0, 7.35,
        "3 Service Classes  •  4 Routers (R1–R4)  •  1.0 Mbps Bottleneck Link (R3 → R4)  •  Buffer = 36 Packets",
        ha="center", va="center", color="#94a3b8", fontsize=10
    )

    # Node coordinates
    coords: Dict[str, tuple[float, float]] = {
        "S1": (0.8, 5.8),
        "S2": (0.8, 3.8),
        "S3": (0.8, 1.8),
        "R1": (4.0, 5.2),
        "R2": (4.0, 2.5),
        "R3": (6.7, 3.85),
        "R4": (11.0, 3.85),
        "D1": (13.6, 5.8),
        "D2": (13.6, 3.8),
        "D3": (13.6, 1.8),
    }

    links = [
        ("S1", "R1", "10 Mbps · 20 ms", "#00e5ff", 1.8, False),
        ("S2", "R2", "10 Mbps · 22 ms", "#ffb703", 1.8, False),
        ("S3", "R2", "10 Mbps · 20 ms", "#a855f7", 1.8, False),
        ("R1", "R3", "4.0 Mbps · 32 ms", "#38bdf8", 2.4, False),
        ("R2", "R3", "4.0 Mbps · 32 ms", "#38bdf8", 2.4, False),
        ("R3", "R4", "1.0 Mbps BOTTLENECK\n50 ms propagation", "#f59e0b", 4.2, True),
        ("R4", "D1", "10 Mbps · 20 ms", "#00e5ff", 1.8, False),
        ("R4", "D2", "10 Mbps · 22 ms", "#ffb703", 1.8, False),
        ("R4", "D3", "10 Mbps · 20 ms", "#a855f7", 1.8, False),
    ]

    for src, dst, lbl, col, lw, is_bot in links:
        x1, y1 = coords[src]
        x2, y2 = coords[dst]
        ax.annotate(
            "",
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(
                arrowstyle="-|>,head_width=0.28,head_length=0.45",
                color=col,
                lw=lw,
                alpha=0.92 if is_bot else 0.72,
                shrinkA=26,
                shrinkB=26,
            ),
            zorder=2,
        )
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        dy = 0.28 if y2 >= y1 else -0.28
        if is_bot:
            dy = 0.85
        ax.text(
            mx, my + dy, lbl,
            ha="center", va="center",
            color="#fde68a" if is_bot else "#cbd5e1",
            fontsize=8.2 if not is_bot else 8.8,
            fontweight="bold" if is_bot else "normal",
            bbox=dict(
                boxstyle="round,pad=0.24",
                facecolor="#1e1b2e" if is_bot else "#0f172a",
                edgecolor="#f59e0b" if is_bot else "#334155",
                alpha=0.95,
            ),
            zorder=7,
        )

    # Draw Endpoints
    endpoint_meta = {
        "S1": ("S1\nVoIP Source", "High · 400B", "#00e5ff"),
        "S2": ("S2\nVideo Source", "Med · 800B", "#ffb703"),
        "S3": ("S3\nBulk Source", "Low · 1400B", "#a855f7"),
        "D1": ("D1\nVoIP Sink", "Class 0", "#00e5ff"),
        "D2": ("D2\nVideo Sink", "Class 1", "#ffb703"),
        "D3": ("D3\nBulk Sink", "Class 2", "#a855f7"),
    }
    for nid, (title, sub, col) in endpoint_meta.items():
        x, y = coords[nid]
        box = patches.FancyBboxPatch(
            (x - 0.72, y - 0.44), 1.44, 0.88,
            boxstyle="round,pad=0.06,rounding_size=0.12",
            facecolor="#13213c", edgecolor=col, linewidth=2.0, zorder=5
        )
        ax.add_patch(box)
        ax.text(x, y + 0.1, title, ha="center", va="center", color="#f8fafc", fontsize=8.5, fontweight="bold", zorder=6)
        ax.text(x, y - 0.27, sub, ha="center", va="center", color=col, fontsize=7.5, zorder=6)

    # Draw Routers
    router_meta = {
        "R1": ("R1", "Edge Ingress A", "#38bdf8", False),
        "R2": ("R2", "Edge Ingress B", "#38bdf8", False),
        "R3": ("R3", "CORE SCHEDULER\n(Bottleneck)", "#f59e0b", True),
        "R4": ("R4", "Egress Router", "#38bdf8", False),
    }
    for rid, (rtitle, rsub, col, is_core) in router_meta.items():
        x, y = coords[rid]
        w = 1.75 if is_core else 1.45
        h = 1.12 if is_core else 0.92
        box = patches.FancyBboxPatch(
            (x - w / 2, y - h / 2), w, h,
            boxstyle="round,pad=0.06,rounding_size=0.16",
            facecolor="#1e293b" if not is_core else "#231942",
            edgecolor=col, linewidth=2.8 if is_core else 2.0, zorder=5
        )
        ax.add_patch(box)
        ax.text(x, y + 0.16, rtitle, ha="center", va="center", color="#ffffff", fontsize=11 if is_core else 10, fontweight="bold", zorder=6)
        ax.text(x, y - 0.2, rsub, ha="center", va="center", color="#fde68a" if is_core else "#93c5fd", fontsize=7.5, fontweight="bold" if is_core else "normal", zorder=6)

    # Bottom Scheduling Disciplines Inset Box
    panel = patches.FancyBboxPatch(
        (-0.3, -0.95), 14.6, 1.85,
        boxstyle="round,pad=0.08,rounding_size=0.15",
        facecolor="#0f172a", edgecolor="#334155", linewidth=1.3, zorder=3
    )
    ax.add_patch(panel)
    disciplines = [
        (
            2.1, "#38bdf8",
            "1. FIFO (First-In First-Out)",
            "Single shared queue (36 pkts).\nArrival-order transmission.\nEqual delay across all classes;\nvulnerable to bulk head-of-line blocking."
        ),
        (
            7.0, "#00e5ff",
            "2. Strict Priority (PQ)",
            "3 isolated class queues (12 pkts each).\nAlways drains HIGH before MED before LOW.\nMinimizes VoIP wait; risks LOW starvation\nwhen high-priority traffic saturates link."
        ),
        (
            11.9, "#a855f7",
            "3. Weighted Fair Queueing (WFQ)",
            "3 queues scheduled by GPS virtual clock\nF(k) = max(F(k-1), V(t)) + L_k / w_i.\nGuarantees weighted bandwidth share (5:3:2)\nand prevents starvation under overload."
        ),
    ]
    for cx, col, head, body in disciplines:
        ax.text(cx, 0.56, head, ha="center", va="center", color=col, fontsize=9.5, fontweight="bold", zorder=4)
        ax.text(cx, -0.2, body, ha="center", va="center", color="#cbd5e1", fontsize=8.0, linespacing=1.35, zorder=4)

    out_png = DIAG_DIR / "network_topology.png"
    out_svg = DIAG_DIR / "network_topology.svg"
    fig.tight_layout()
    fig.savefig(out_png, dpi=220, facecolor=fig.get_facecolor())
    fig.savefig(out_svg, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_png


def generate_comparison_charts() -> dict:
    """Run SimPy experiments and plot comparative waiting-time, sweep, and timeline graphs."""
    plt.style.use("dark_background")

    # 1. Balanced (90%) vs VoIP Overload (189%) Comparison
    cfg_balanced = SimulationConfig(seed=42)
    res_bal = compare_schedulers(cfg_balanced, duration_sec=20.0, sample_interval=0.5)

    cfg_overload = SimulationConfig(
        arrival_rates={
            TrafficClass.HIGH: 220.0,
            TrafficClass.MEDIUM: 80.0,
            TrafficClass.LOW: 60.0,
        },
        seed=42,
    )
    res_ovr = compare_schedulers(cfg_overload, duration_sec=20.0, sample_interval=0.5)

    # Save CSV summary
    summary_rows: List[dict] = []
    for scenario_name, res in [("Balanced_90pct", res_bal), ("Overload_189pct", res_ovr)]:
        for sched in ("FIFO", "PRIORITY", "WFQ"):
            m = res["schedulers"][sched]["metrics"]
            for cls in ("HIGH", "MEDIUM", "LOW"):
                cm = m["classes"][cls]
                summary_rows.append(
                    {
                        "scenario": scenario_name,
                        "scheduler": sched,
                        "traffic_class": cls,
                        "generated": cm["generated"],
                        "delivered": cm["delivered"],
                        "dropped": cm["dropped"],
                        "drop_rate_pct": cm["drop_rate_pct"],
                        "avg_wait_ms": cm["avg_wait_ms"],
                        "p95_wait_ms": cm["p95_wait_ms"],
                        "p99_wait_ms": cm["p99_wait_ms"],
                        "jitter_ms": cm["jitter_ms"],
                        "throughput_kbps": cm["throughput_kbps"],
                        "jains_fairness": m["jains_fairness"],
                        "weighted_fairness": m["weighted_fairness"],
                    }
                )
    pd.DataFrame(summary_rows).to_csv(RESULTS_DIR / "comparison_summary.csv", index=False)

    # Plot 1: Waiting Time & P95 Comparison (2x2 figure)
    fig, axes = plt.subplots(2, 2, figsize=(13.5, 8.8), dpi=200)
    fig.patch.set_facecolor("#091122")
    scheds = ["FIFO", "PRIORITY", "WFQ"]
    classes = ["HIGH", "MEDIUM", "LOW"]
    colors = {"HIGH": "#00e5ff", "MEDIUM": "#ffb703", "LOW": "#a855f7"}
    x = np.arange(len(scheds))
    width = 0.25

    def plot_grouped(ax, res, metric_key, title, ylabel, note_starved=False):
        ax.set_facecolor("#0e182e")
        for idx, cls in enumerate(classes):
            vals = []
            for s in scheds:
                cm = res["schedulers"][s]["metrics"]["classes"][cls]
                val = cm[metric_key]
                vals.append(val)
            bars = ax.bar(x + (idx - 1) * width, vals, width, label=cls, color=colors[cls], edgecolor="#091122")
            for b_i, bar in enumerate(bars):
                s = scheds[b_i]
                cm = res["schedulers"][s]["metrics"]["classes"][cls]
                h = bar.get_height()
                if note_starved and cm["delivered"] == 0 and cm["dropped"] > 10:
                    ax.text(bar.get_x() + bar.get_width() / 2, h + 4, "STARVED", ha="center", va="bottom", color="#ef4444", fontsize=7.5, fontweight="bold")
                else:
                    ax.text(bar.get_x() + bar.get_width() / 2, h + max(1.0, h * 0.02), f"{h:.1f}", ha="center", va="bottom", color="#e2e8f0", fontsize=7.5)
        ax.set_title(title, fontsize=11, fontweight="bold", color="#f1f5f9")
        ax.set_xticks(x)
        ax.set_xticklabels(scheds, fontweight="bold")
        ax.set_ylabel(ylabel)
        ymin, ymax = ax.get_ylim()
        ax.set_ylim(0, max(ymax * 1.15, 10.0))
        ax.grid(axis="y", alpha=0.2)
        ax.legend(frameon=False, fontsize=8.5)

    plot_grouped(axes[0, 0], res_bal, "avg_wait_ms", "Balanced Load (~90%) — Mean Queue Wait", "Mean Wait (ms)")
    plot_grouped(axes[0, 1], res_bal, "p95_wait_ms", "Balanced Load (~90%) — P95 Tail Latency", "P95 Wait (ms)")
    plot_grouped(axes[1, 0], res_ovr, "avg_wait_ms", "VoIP Overload (~189%) — Mean Queue Wait", "Mean Wait (ms)", note_starved=True)
    plot_grouped(axes[1, 1], res_ovr, "throughput_kbps", "VoIP Overload (~189%) — Delivered Throughput", "Throughput (kbps)")

    fig.suptitle("SimPy Multi-Router Scheduling Performance: FIFO vs Priority vs WFQ", fontsize=14, fontweight="bold", color="#ffffff", y=0.98)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(DIAG_DIR / "waiting_time_comparison.png", dpi=200, facecolor=fig.get_facecolor())
    plt.close(fig)

    # Plot 2: Priority-vs-WFQ Contention Ramp (Sweeping HIGH VoIP rate 40 -> 260 pkt/s against Med=70, Low=60)
    from copy import deepcopy
    from src.sim.experiments import clone_config
    from src.sim.models import SchedulerType
    from src.sim.network import NetworkSimulation

    sweep_rows: List[dict] = []
    high_rates = [40, 80, 120, 160, 200, 240, 280]
    for hr in high_rates:
        swept = deepcopy(cfg_balanced)
        swept.arrival_rates = {
            TrafficClass.HIGH: float(hr),
            TrafficClass.MEDIUM: 70.0,
            TrafficClass.LOW: 60.0,
        }
        offered = swept.total_offered_mbps()
        load_pct = round((offered / swept.bottleneck_bandwidth_mbps) * 100.0, 1)
        for sched in (SchedulerType.FIFO, SchedulerType.PRIORITY, SchedulerType.WFQ):
            run_cfg = clone_config(swept, sched, seed=42)
            sim = NetworkSimulation(run_cfg, keep_full_history=True, emit_events=False)
            snap = sim.run_for(duration_sec=16.0, sample_interval=1.0)
            m = snap["metrics"]
            sweep_rows.append(
                {
                    "high_rate": hr,
                    "offered_mbps": round(offered, 3),
                    "offered_load_pct": load_pct,
                    "scheduler": sched.value,
                    "overall_avg_wait_ms": m["overall_avg_wait_ms"],
                    "jains_fairness": m["jains_fairness"],
                    "weighted_fairness": m["weighted_fairness"],
                    "overall_drop_pct": m["overall_drop_pct"],
                    "high_wait_ms": m["classes"]["HIGH"]["avg_wait_ms"],
                    "medium_wait_ms": m["classes"]["MEDIUM"]["avg_wait_ms"],
                    "low_wait_ms": m["classes"]["LOW"]["avg_wait_ms"],
                    "high_drop_pct": m["classes"]["HIGH"]["drop_rate_pct"],
                    "low_drop_pct": m["classes"]["LOW"]["drop_rate_pct"],
                    "high_kbps": m["classes"]["HIGH"]["throughput_kbps"],
                    "medium_kbps": m["classes"]["MEDIUM"]["throughput_kbps"],
                    "low_kbps": m["classes"]["LOW"]["throughput_kbps"],
                }
            )

    df_sweep = pd.DataFrame(sweep_rows)
    df_sweep.to_csv(RESULTS_DIR / "load_sweep.csv", index=False)

    fig, axes = plt.subplots(2, 2, figsize=(13.5, 8.6), dpi=200)
    fig.patch.set_facecolor("#091122")
    sched_styles = {
        "FIFO": ("#94a3b8", "--", "o"),
        "PRIORITY": ("#00e5ff", "-", "s"),
        "WFQ": ("#a855f7", "-", "^"),
    }

    sweep_panels = [
        (axes[0, 0], "high_wait_ms", "High-Priority (VoIP) Mean Wait vs VoIP Load", "Mean Wait (ms)"),
        (axes[0, 1], "low_kbps", "Low-Priority (Bulk) Throughput vs VoIP Load", "Bulk Throughput (kbps)"),
        (axes[1, 0], "low_drop_pct", "Low-Priority (Bulk) Drop Rate vs VoIP Load", "Bulk Drop Rate (%)"),
        (axes[1, 1], "weighted_fairness", "Weighted Jain's Fairness Index vs VoIP Load", "Weighted Fairness"),
    ]
    for ax, col_name, title, ylabel in sweep_panels:
        ax.set_facecolor("#0e182e")
        for s, (col, ls, mk) in sched_styles.items():
            sub = df_sweep[df_sweep["scheduler"] == s].sort_values("offered_load_pct")
            ax.plot(sub["offered_load_pct"], sub[col_name], label=s, color=col, linestyle=ls, marker=mk, linewidth=2.2, markersize=6)
        ax.axvline(100.0, color="#f59e0b", linestyle=":", linewidth=1.3, alpha=0.8, label="100% Bottleneck")
        ax.set_title(title, fontsize=11, fontweight="bold", color="#f1f5f9")
        ax.set_xlabel("Total Offered Load (% of 1.0 Mbps Bottleneck)")
        ax.set_ylabel(ylabel)
        ax.grid(alpha=0.2)
        ax.legend(frameon=False, fontsize=8.5)

    fig.suptitle("SimPy VoIP Contention Ramp (125% → 202% Offered Load, Med=70, Low=60 pkt/s)", fontsize=13.5, fontweight="bold", color="#ffffff", y=0.98)
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(DIAG_DIR / "load_sweep_analysis.png", dpi=200, facecolor=fig.get_facecolor())
    plt.close(fig)

    # Plot 3: Core R3 Queue Dynamics Timeline (Overload comparison)
    fig, axes = plt.subplots(1, 3, figsize=(14.5, 4.6), dpi=200, sharey=True)
    fig.patch.set_facecolor("#091122")
    for ax, s in zip(axes, scheds):
        ax.set_facecolor("#0e182e")
        tl = res_ovr["timelines"][s]
        t_vals = [pt["time"] for pt in tl]
        for cls in classes:
            q_vals = [pt["core_depths"][cls] for pt in tl]
            ax.plot(t_vals, q_vals, label=cls, color=colors[cls], linewidth=2.0)
        ax.set_title(f"{s} — Core Router R3 Queue Depth", fontsize=11, fontweight="bold", color="#f1f5f9")
        ax.set_xlabel("Simulation Time (s)")
        ax.grid(alpha=0.2)
        ax.legend(frameon=False, fontsize=8.5)
    axes[0].set_ylabel("Queued Packets at R3")
    fig.suptitle("Core Bottleneck (R3) Per-Class Queue Occupancy Over Time (VoIP Overload)", fontsize=13.5, fontweight="bold", color="#ffffff", y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(DIAG_DIR / "queue_dynamics_timeline.png", dpi=200, facecolor=fig.get_facecolor())
    plt.close(fig)

    return {"balanced": res_bal, "overload": res_ovr, "sweep_rows": sweep_rows}


def main() -> None:
    ensure_dirs()
    topo_path = generate_topology_diagram()
    results = generate_comparison_charts()
    print(f"Generated topology diagram: {topo_path}")
    print(f"Generated charts in: {DIAG_DIR}")
    for scen in ("balanced", "overload"):
        print(f"\n--- {scen.upper()} ---")
        for s in ("FIFO", "PRIORITY", "WFQ"):
            m = results[scen]["schedulers"][s]["metrics"]
            c = m["classes"]
            print(
                f"  {s:8s} | Wait(ms) H={c['HIGH']['avg_wait_ms']:6.2f} M={c['MEDIUM']['avg_wait_ms']:6.2f} L={c['LOW']['avg_wait_ms']:6.2f} "
                f"| Tput(kbps) H={c['HIGH']['throughput_kbps']:6.1f} M={c['MEDIUM']['throughput_kbps']:6.1f} L={c['LOW']['throughput_kbps']:6.1f} "
                f"| Drop% H={c['HIGH']['drop_rate_pct']:5.1f} L={c['LOW']['drop_rate_pct']:5.1f} | J_w={m['weighted_fairness']:.4f}"
            )


if __name__ == "__main__":
    main()
