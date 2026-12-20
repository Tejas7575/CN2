"""Comparative SimPy benchmark runner across FIFO, Priority, and WFQ schedulers."""

from __future__ import annotations

from copy import deepcopy
from typing import Dict, List, Optional

from src.sim.models import SchedulerType, SimulationConfig, TrafficClass
from src.sim.network import NetworkSimulation


def clone_config(
    base: SimulationConfig, scheduler: SchedulerType, seed: Optional[int] = None
) -> SimulationConfig:
    """Create an independent copy of `base` pinned to a scheduler and optional seed."""
    cfg = deepcopy(base)
    cfg.scheduler = scheduler
    if seed is not None:
        cfg.seed = seed
    return cfg


def compare_schedulers(
    base_config: Optional[SimulationConfig] = None,
    duration_sec: float = 20.0,
    sample_interval: float = 0.5,
) -> dict:
    """Run identical traffic parameters across FIFO, PRIORITY, and WFQ."""
    cfg = base_config or SimulationConfig()
    results: Dict[str, dict] = {}
    timelines: Dict[str, List[dict]] = {}

    for sched in (SchedulerType.FIFO, SchedulerType.PRIORITY, SchedulerType.WFQ):
        run_cfg = clone_config(cfg, sched, seed=cfg.seed)
        sim = NetworkSimulation(run_cfg, keep_full_history=True, emit_events=False)
        final_snap = sim.run_for(duration_sec=duration_sec, sample_interval=sample_interval)
        results[sched.value] = {
            "metrics": final_snap["metrics"],
            "core_router": {
                "dropped": final_snap["routers"]["R3"]["dropped"],
                "transmitted": final_snap["routers"]["R3"]["transmitted"],
                "final_depths": final_snap["routers"]["R3"]["depths"],
            },
            "wait_samples_ms": {
                c.value: [round(x, 3) for x in sim.metrics.classes[c].total_wait_samples]
                for c in TrafficClass
            },
        }
        timelines[sched.value] = sim.metrics.timeline

    return {
        "duration_sec": duration_sec,
        "config": {
            "arrival_rates": {c.value: cfg.arrival_rates[c] for c in TrafficClass},
            "packet_sizes": {c.value: cfg.packet_sizes[c] for c in TrafficClass},
            "weights": {c.value: cfg.weights[c] for c in TrafficClass},
            "bottleneck_bandwidth_mbps": cfg.bottleneck_bandwidth_mbps,
            "buffer_capacity_packets": cfg.buffer_capacity_packets,
            "traffic_pattern": cfg.traffic_pattern.value,
            "offered_mbps": round(cfg.total_offered_mbps(), 3),
            "seed": cfg.seed,
        },
        "schedulers": results,
        "timelines": timelines,
    }


def run_load_sweep(
    base_config: Optional[SimulationConfig] = None,
    load_multipliers: Optional[List[float]] = None,
    duration_sec: float = 18.0,
) -> List[dict]:
    """Sweep offered load across multiple congestion levels for all three schedulers."""
    cfg = base_config or SimulationConfig()
    multipliers = load_multipliers or [0.5, 0.75, 0.9, 1.05, 1.2, 1.4]
    rows: List[dict] = []

    for mult in multipliers:
        swept = deepcopy(cfg)
        for c in TrafficClass:
            swept.arrival_rates[c] = round(cfg.arrival_rates[c] * mult, 2)
        offered = swept.total_offered_mbps()
        load_pct = round((offered / max(0.1, swept.bottleneck_bandwidth_mbps)) * 100.0, 1)

        for sched in (SchedulerType.FIFO, SchedulerType.PRIORITY, SchedulerType.WFQ):
            run_cfg = clone_config(swept, sched, seed=cfg.seed)
            sim = NetworkSimulation(run_cfg, keep_full_history=True, emit_events=False)
            snap = sim.run_for(duration_sec=duration_sec, sample_interval=1.0)
            m = snap["metrics"]
            rows.append(
                {
                    "multiplier": mult,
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
                    "high_p95_ms": m["classes"]["HIGH"]["p95_wait_ms"],
                    "low_p95_ms": m["classes"]["LOW"]["p95_wait_ms"],
                    "high_drop_pct": m["classes"]["HIGH"]["drop_rate_pct"],
                    "medium_drop_pct": m["classes"]["MEDIUM"]["drop_rate_pct"],
                    "low_drop_pct": m["classes"]["LOW"]["drop_rate_pct"],
                    "high_kbps": m["classes"]["HIGH"]["throughput_kbps"],
                    "medium_kbps": m["classes"]["MEDIUM"]["throughput_kbps"],
                    "low_kbps": m["classes"]["LOW"]["throughput_kbps"],
                }
            )
    return rows
