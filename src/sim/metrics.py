"""Metrics aggregation, delay/jitter computation, and Jain's Fairness Index."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional

import numpy as np

from src.sim.models import Packet, TrafficClass


def jains_fairness_index(values: List[float]) -> float:
    """Compute Jain's Fairness Index in [1/n, 1.0]. Returns 1.0 if all zeros."""
    n = len(values)
    if n == 0:
        return 1.0
    arr = np.asarray(values, dtype=float)
    total = float(np.sum(arr))
    sq_sum = float(np.sum(arr ** 2))
    if sq_sum <= 1e-12:
        return 1.0
    return float((total ** 2) / (n * sq_sum))


@dataclass
class ClassMetricsAccumulator:
    """Tracks per-class latency, jitter, throughput, and drop counts."""

    generated: int = 0
    delivered: int = 0
    dropped: int = 0
    delivered_bytes: int = 0
    total_wait_samples: List[float] = field(default_factory=list)
    core_wait_samples: List[float] = field(default_factory=list)
    e2e_delay_samples: List[float] = field(default_factory=list)
    recent_wait_ms: Deque[float] = field(default_factory=lambda: deque(maxlen=120))
    recent_e2e_ms: Deque[float] = field(default_factory=lambda: deque(maxlen=120))
    recent_deliveries: Deque[tuple[float, int]] = field(
        default_factory=lambda: deque(maxlen=500)
    )
    jitter_sum_ms: float = 0.0
    jitter_count: int = 0
    last_e2e_ms: Optional[float] = None

    def record_delivery(self, packet: Packet, now: float, keep_full_history: bool) -> None:
        self.delivered += 1
        self.delivered_bytes += packet.size_bytes
        wait_ms = packet.total_queue_wait * 1000.0
        core_wait_ms = packet.per_hop_wait.get("R3", 0.0) * 1000.0
        e2e_ms = (packet.end_to_end_delay or 0.0) * 1000.0

        self.recent_wait_ms.append(wait_ms)
        self.recent_e2e_ms.append(e2e_ms)
        self.recent_deliveries.append((now, packet.size_bytes))

        if keep_full_history:
            self.total_wait_samples.append(wait_ms)
            self.core_wait_samples.append(core_wait_ms)
            self.e2e_delay_samples.append(e2e_ms)
        else:
            # Keep bounded rolling history up to 5000 samples in live mode
            if len(self.total_wait_samples) >= 5000:
                self.total_wait_samples.pop(0)
                self.core_wait_samples.pop(0)
                self.e2e_delay_samples.pop(0)
            self.total_wait_samples.append(wait_ms)
            self.core_wait_samples.append(core_wait_ms)
            self.e2e_delay_samples.append(e2e_ms)

        if self.last_e2e_ms is not None:
            self.jitter_sum_ms += abs(e2e_ms - self.last_e2e_ms)
            self.jitter_count += 1
        self.last_e2e_ms = e2e_ms

    def window_throughput_kbps(self, now: float, window_sec: float = 2.0) -> float:
        cutoff = now - window_sec
        while self.recent_deliveries and self.recent_deliveries[0][0] < cutoff:
            self.recent_deliveries.popleft()
        if not self.recent_deliveries:
            return 0.0
        total_bits = sum(b * 8 for _, b in self.recent_deliveries)
        span = max(0.25, min(window_sec, now))
        return total_bits / (span * 1000.0)

    def cumulative_throughput_kbps(self, elapsed_sec: float) -> float:
        if elapsed_sec <= 1e-6:
            return 0.0
        return (self.delivered_bytes * 8.0) / (elapsed_sec * 1000.0)


class MetricsCollector:
    """Collects network-wide and per-class simulation metrics."""

    def __init__(self, keep_full_history: bool = True) -> None:
        self.keep_full_history = keep_full_history
        self.classes: Dict[TrafficClass, ClassMetricsAccumulator] = {
            c: ClassMetricsAccumulator() for c in TrafficClass
        }
        self.timeline: List[dict] = []

    def record_generated(self, traffic_class: TrafficClass) -> None:
        self.classes[traffic_class].generated += 1

    def record_dropped(self, traffic_class: TrafficClass) -> None:
        self.classes[traffic_class].dropped += 1

    def record_delivered(self, packet: Packet, now: float) -> None:
        self.classes[packet.traffic_class].record_delivery(
            packet, now, keep_full_history=self.keep_full_history
        )

    def reset(self) -> None:
        self.classes = {c: ClassMetricsAccumulator() for c in TrafficClass}
        self.timeline.clear()

    def summary(
        self,
        sim_time: float,
        weights: Dict[TrafficClass, float],
        bottleneck_utilization: float,
    ) -> dict:
        per_class: Dict[str, dict] = {}
        throughputs: List[float] = []
        weighted_ratios: List[float] = []

        for c in TrafficClass:
            acc = self.classes[c]
            waits = acc.total_wait_samples
            recent_waits = list(acc.recent_wait_ms)
            e2e = acc.e2e_delay_samples
            core_waits = acc.core_wait_samples

            avg_wait = float(np.mean(waits)) if waits else 0.0
            recent_avg_wait = float(np.mean(recent_waits)) if recent_waits else 0.0
            p95_wait = float(np.percentile(waits, 95)) if waits else 0.0
            p99_wait = float(np.percentile(waits, 99)) if waits else 0.0
            avg_core_wait = float(np.mean(core_waits)) if core_waits else 0.0
            avg_e2e = float(np.mean(e2e)) if e2e else 0.0
            jitter = (
                acc.jitter_sum_ms / acc.jitter_count if acc.jitter_count > 0 else 0.0
            )
            cum_kbps = acc.cumulative_throughput_kbps(sim_time)
            live_kbps = acc.window_throughput_kbps(sim_time)
            drop_pct = (
                (acc.dropped / acc.generated) * 100.0 if acc.generated > 0 else 0.0
            )

            throughputs.append(cum_kbps)
            w = max(0.1, float(weights[c]))
            weighted_ratios.append(cum_kbps / w)

            per_class[c.value] = {
                "label": c.label,
                "color": c.color,
                "generated": acc.generated,
                "delivered": acc.delivered,
                "dropped": acc.dropped,
                "drop_rate_pct": round(drop_pct, 2),
                "avg_wait_ms": round(avg_wait, 2),
                "recent_wait_ms": round(recent_avg_wait, 2),
                "avg_core_wait_ms": round(avg_core_wait, 2),
                "p95_wait_ms": round(p95_wait, 2),
                "p99_wait_ms": round(p99_wait, 2),
                "avg_e2e_ms": round(avg_e2e, 2),
                "jitter_ms": round(jitter, 2),
                "throughput_kbps": round(cum_kbps, 2),
                "live_throughput_kbps": round(live_kbps, 2),
                "delivered_bytes": acc.delivered_bytes,
            }

        total_gen = sum(acc.generated for acc in self.classes.values())
        total_del = sum(acc.delivered for acc in self.classes.values())
        total_drop = sum(acc.dropped for acc in self.classes.values())
        all_waits = [
            w for c in TrafficClass for w in self.classes[c].total_wait_samples
        ]

        return {
            "sim_time": round(sim_time, 3),
            "total_generated": total_gen,
            "total_delivered": total_del,
            "total_dropped": total_drop,
            "overall_drop_pct": round(
                (total_drop / total_gen) * 100.0 if total_gen > 0 else 0.0, 2
            ),
            "overall_avg_wait_ms": round(
                float(np.mean(all_waits)) if all_waits else 0.0, 2
            ),
            "jains_fairness": round(jains_fairness_index(throughputs), 4),
            "weighted_fairness": round(jains_fairness_index(weighted_ratios), 4),
            "bottleneck_utilization_pct": round(
                min(100.0, bottleneck_utilization * 100.0), 1
            ),
            "classes": per_class,
        }
