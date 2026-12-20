"""Integration tests for multi-router SimPy network and comparative benchmarks."""

from __future__ import annotations

import pytest

from src.sim.experiments import compare_schedulers, run_load_sweep
from src.sim.metrics import jains_fairness_index
from src.sim.models import (
    SchedulerType,
    SimulationConfig,
    TrafficClass,
    TrafficPattern,
)
from src.sim.network import NetworkSimulation


def test_jains_fairness_index_bounds() -> None:
    assert jains_fairness_index([100.0, 100.0, 100.0]) == pytest.approx(1.0)
    assert jains_fairness_index([300.0, 0.0, 0.0]) == pytest.approx(1.0 / 3.0)
    assert jains_fairness_index([0.0, 0.0, 0.0]) == pytest.approx(1.0)


def test_network_comparison_shows_expected_scheduling_tradeoffs() -> None:
    cfg = SimulationConfig(
        arrival_rates={
            TrafficClass.HIGH: 60.0,
            TrafficClass.MEDIUM: 50.0,
            TrafficClass.LOW: 45.0,
        },
        bottleneck_bandwidth_mbps=1.0,
        seed=123,
    )
    res = compare_schedulers(cfg, duration_sec=10.0)
    fifo = res["schedulers"]["FIFO"]["metrics"]
    prio = res["schedulers"]["PRIORITY"]["metrics"]
    wfq = res["schedulers"]["WFQ"]["metrics"]

    # Priority & WFQ dramatically outperform FIFO for HIGH (VoIP) waiting time
    assert prio["classes"]["HIGH"]["avg_wait_ms"] < fifo["classes"]["HIGH"]["avg_wait_ms"]
    assert wfq["classes"]["HIGH"]["avg_wait_ms"] < fifo["classes"]["HIGH"]["avg_wait_ms"]

    # Under balanced/near-capacity load, WFQ preserves higher throughput for LOW than strict Priority if heavily loaded
    assert prio["classes"]["HIGH"]["delivered"] > 400
    assert wfq["classes"]["LOW"]["delivered"] > 200


def test_overload_priority_starves_low_while_wfq_protects_weights() -> None:
    cfg = SimulationConfig(
        arrival_rates={
            TrafficClass.HIGH: 220.0,
            TrafficClass.MEDIUM: 80.0,
            TrafficClass.LOW: 60.0,
        },
        weights={
            TrafficClass.HIGH: 5.0,
            TrafficClass.MEDIUM: 3.0,
            TrafficClass.LOW: 2.0,
        },
        bottleneck_bandwidth_mbps=1.0,
        seed=42,
    )
    res = compare_schedulers(cfg, duration_sec=8.0)
    prio = res["schedulers"]["PRIORITY"]["metrics"]
    wfq = res["schedulers"]["WFQ"]["metrics"]

    # Priority starves LOW nearly completely
    assert prio["classes"]["LOW"]["drop_rate_pct"] > 90.0
    assert prio["classes"]["LOW"]["throughput_kbps"] < 25.0

    # WFQ guarantees proportional share (~200 kbps) to LOW and achieves high weighted fairness
    assert wfq["classes"]["LOW"]["throughput_kbps"] > 150.0
    assert wfq["weighted_fairness"] > 0.98


def test_bursty_pattern_and_burst_injection() -> None:
    cfg = SimulationConfig(
        scheduler=SchedulerType.WFQ,
        traffic_pattern=TrafficPattern.BURSTY,
        seed=7,
    )
    sim = NetworkSimulation(cfg, keep_full_history=True, emit_events=True)
    injected = sim.inject_burst()
    assert injected == 32
    snap = sim.run_for(duration_sec=3.0, sample_interval=0.5)
    assert snap["metrics"]["total_delivered"] > 50
    events = sim.drain_events()
    assert len(events) > 0


def test_load_sweep_returns_all_schedulers() -> None:
    rows = run_load_sweep(load_multipliers=[0.6, 1.1], duration_sec=4.0)
    assert len(rows) == 6
    schedulers_seen = {r["scheduler"] for r in rows}
    assert schedulers_seen == {"FIFO", "PRIORITY", "WFQ"}
