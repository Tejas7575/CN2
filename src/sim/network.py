"""Multi-router SimPy network topology, traffic sources, and live telemetry state."""

from __future__ import annotations

import random
from collections import deque
from typing import Deque, Dict, List, Optional

import simpy

from src.sim.metrics import MetricsCollector
from src.sim.models import (
    LinkSpec,
    Packet,
    SchedulerType,
    SimulationConfig,
    TrafficClass,
    TrafficPattern,
)
from src.sim.schedulers import RouterOutputPort


# Canonical 3D / logical topology coordinates for consistent visualization & diagrams
TOPOLOGY_NODES: List[dict] = [
    {"id": "S1", "label": "S1 · VoIP Host", "kind": "source", "class": "HIGH", "pos": [-12.0, 0.0, -5.0]},
    {"id": "S2", "label": "S2 · Video Server", "kind": "source", "class": "MEDIUM", "pos": [-12.0, 0.0, 0.0]},
    {"id": "S3", "label": "S3 · Bulk Client", "kind": "source", "class": "LOW", "pos": [-12.0, 0.0, 5.0]},
    {"id": "R1", "label": "R1 · Edge Ingress A", "kind": "router", "pos": [-6.0, 0.0, -3.2]},
    {"id": "R2", "label": "R2 · Edge Ingress B", "kind": "router", "pos": [-6.0, 0.0, 3.2]},
    {"id": "R3", "label": "R3 · Core Bottleneck", "kind": "router", "is_bottleneck": True, "pos": [0.0, 0.0, 0.0]},
    {"id": "R4", "label": "R4 · Egress Router", "kind": "router", "pos": [6.5, 0.0, 0.0]},
    {"id": "D1", "label": "D1 · VoIP Sink", "kind": "sink", "class": "HIGH", "pos": [12.5, 0.0, -5.0]},
    {"id": "D2", "label": "D2 · Video Sink", "kind": "sink", "class": "MEDIUM", "pos": [12.5, 0.0, 0.0]},
    {"id": "D3", "label": "D3 · Storage Sink", "kind": "sink", "class": "LOW", "pos": [12.5, 0.0, 5.0]},
]

ROUTES: Dict[TrafficClass, List[str]] = {
    TrafficClass.HIGH: ["S1", "R1", "R3", "R4", "D1"],
    TrafficClass.MEDIUM: ["S2", "R2", "R3", "R4", "D2"],
    TrafficClass.LOW: ["S3", "R2", "R3", "R4", "D3"],
}


class NetworkSimulation:
    """Complete multi-router SimPy network simulation engine."""

    def __init__(
        self,
        config: Optional[SimulationConfig] = None,
        keep_full_history: bool = True,
        emit_events: bool = True,
    ) -> None:
        self.config = config or SimulationConfig()
        self.env = simpy.Environment()
        self.rng = random.Random(self.config.seed)
        self.emit_events = emit_events
        self.events: Deque[dict] = deque(maxlen=600)
        self.metrics = MetricsCollector(keep_full_history=keep_full_history)
        self._next_packet_id = 1

        # Link specifications
        edge_bw = self.config.edge_bandwidth_mbps
        acc_bw = self.config.access_bandwidth_mbps
        bot_bw = self.config.bottleneck_bandwidth_mbps

        self.links: Dict[tuple[str, str], LinkSpec] = {
            ("S1", "R1"): LinkSpec("S1", "R1", edge_bw, 20.0),
            ("S2", "R2"): LinkSpec("S2", "R2", edge_bw, 22.0),
            ("S3", "R2"): LinkSpec("S3", "R2", edge_bw, 20.0),
            ("R1", "R3"): LinkSpec("R1", "R3", acc_bw, 32.0),
            ("R2", "R3"): LinkSpec("R2", "R3", acc_bw, 32.0),
            ("R3", "R4"): LinkSpec("R3", "R4", bot_bw, 50.0),
            ("R4", "D1"): LinkSpec("R4", "D1", edge_bw, 20.0),
            ("R4", "D2"): LinkSpec("R4", "D2", edge_bw, 22.0),
            ("R4", "D3"): LinkSpec("R4", "D3", edge_bw, 20.0),
        }

        # Router output ports: keyed by (router_id, next_hop)
        self.ports: Dict[tuple[str, str], RouterOutputPort] = {}
        router_links = [
            ("R1", "R3"),
            ("R2", "R3"),
            ("R3", "R4"),
            ("R4", "D1"),
            ("R4", "D2"),
            ("R4", "D3"),
        ]
        for src, dst in router_links:
            spec = self.links[(src, dst)]
            self.ports[(src, dst)] = RouterOutputPort(
                env=self.env,
                router_id=src,
                next_hop=dst,
                bandwidth_mbps=spec.bandwidth_mbps,
                propagation_ms=spec.propagation_ms,
                buffer_capacity=self.config.buffer_capacity_packets,
                scheduler=self.config.scheduler,
                weights=self.config.weights,
                on_packet_transmitted=self._handle_link_arrival,
                on_packet_event=self._record_event if emit_events else None,
            )

        # Start traffic generator processes for each class
        self._burst_state: Dict[TrafficClass, bool] = {c: False for c in TrafficClass}
        for c in TrafficClass:
            self.env.process(self._traffic_generator(c))
            self.env.process(self._burst_modulator(c))

    def _record_event(self, event: dict) -> None:
        if self.emit_events:
            self.events.append(event)

    def drain_events(self) -> List[dict]:
        items = list(self.events)
        self.events.clear()
        return items

    def update_config(
        self,
        scheduler: Optional[SchedulerType] = None,
        arrival_rates: Optional[Dict[TrafficClass, float]] = None,
        packet_sizes: Optional[Dict[TrafficClass, int]] = None,
        weights: Optional[Dict[TrafficClass, float]] = None,
        bottleneck_bandwidth_mbps: Optional[float] = None,
        buffer_capacity_packets: Optional[int] = None,
        traffic_pattern: Optional[TrafficPattern] = None,
    ) -> None:
        """Apply live parameter changes to the running SimPy network."""
        if scheduler is not None:
            self.config.scheduler = scheduler
        if arrival_rates is not None:
            for c, rate in arrival_rates.items():
                self.config.arrival_rates[c] = max(0.0, float(rate))
        if packet_sizes is not None:
            for c, size in packet_sizes.items():
                self.config.packet_sizes[c] = max(64, int(size))
        if weights is not None:
            for c, w in weights.items():
                self.config.weights[c] = max(0.1, float(w))
        if bottleneck_bandwidth_mbps is not None:
            self.config.bottleneck_bandwidth_mbps = max(0.2, float(bottleneck_bandwidth_mbps))
            self.links[("R3", "R4")].bandwidth_mbps = self.config.bottleneck_bandwidth_mbps
        if buffer_capacity_packets is not None:
            self.config.buffer_capacity_packets = max(6, int(buffer_capacity_packets))
        if traffic_pattern is not None:
            self.config.traffic_pattern = traffic_pattern

        for (src, dst), port in self.ports.items():
            bw = (
                self.config.bottleneck_bandwidth_mbps
                if (src, dst) == ("R3", "R4")
                else None
            )
            port.update_parameters(
                bandwidth_mbps=bw,
                buffer_capacity=self.config.buffer_capacity_packets,
                weights=self.config.weights,
                scheduler=self.config.scheduler,
            )

    def _burst_modulator(self, traffic_class: TrafficClass):
        while True:
            if self._burst_state[traffic_class]:
                dur = self.rng.expovariate(1.0 / 0.45)
                yield self.env.timeout(dur)
                self._burst_state[traffic_class] = False
            else:
                dur = self.rng.expovariate(1.0 / 0.65)
                yield self.env.timeout(dur)
                self._burst_state[traffic_class] = True

    def _sample_packet_size(self, traffic_class: TrafficClass) -> int:
        base = self.config.packet_sizes[traffic_class]
        if traffic_class == TrafficClass.HIGH:
            # Small voice/control frames with modest jitter
            return max(64, int(self.rng.gauss(base, base * 0.1)))
        if traffic_class == TrafficClass.MEDIUM:
            return max(128, int(self.rng.gauss(base, base * 0.2)))
        return max(256, int(self.rng.gauss(base, base * 0.15)))

    def _traffic_generator(self, traffic_class: TrafficClass):
        while True:
            base_rate = self.config.arrival_rates[traffic_class]
            if base_rate <= 0.05:
                yield self.env.timeout(0.05)
                continue

            if self.config.traffic_pattern == TrafficPattern.BURSTY:
                effective_rate = (
                    base_rate * self.config.burst_multiplier
                    if self._burst_state[traffic_class]
                    else base_rate * 0.4
                )
            else:
                effective_rate = base_rate

            inter_arrival = self.rng.expovariate(max(0.05, effective_rate))
            yield self.env.timeout(inter_arrival)

            # Re-read rate after sleep in case slider was set to 0
            if self.config.arrival_rates[traffic_class] <= 0.05:
                continue

            self._spawn_packet(traffic_class)

    def _spawn_packet(self, traffic_class: TrafficClass) -> None:
        route = ROUTES[traffic_class]
        pkt_id = self._next_packet_id
        self._next_packet_id += 1
        size = self._sample_packet_size(traffic_class)
        now = self.env.now

        pkt = Packet(
            packet_id=pkt_id,
            flow_id=f"FLOW-{traffic_class.value}",
            traffic_class=traffic_class,
            size_bytes=size,
            created_at=now,
            source_node=route[0],
            dest_node=route[-1],
            route=route,
            hop_index=0,
        )
        self.metrics.record_generated(traffic_class)

        src, dst = route[0], route[1]
        link = self.links[(src, dst)]
        tx_sec = (size * 8.0) / (link.bandwidth_mbps * 1_000_000.0)
        prop_sec = link.propagation_ms / 1000.0
        total_flight = tx_sec + prop_sec

        self._record_event(
            {
                "kind": "link_flight",
                "time": now,
                "packet_id": pkt.packet_id,
                "traffic_class": traffic_class.value,
                "src": src,
                "dst": dst,
                "duration": total_flight,
                "size_bytes": size,
            }
        )
        self.env.process(self._deliver_from_source(pkt, src, dst, total_flight))

    def _deliver_from_source(
        self, pkt: Packet, src: str, dst: str, flight_sec: float
    ):
        yield self.env.timeout(flight_sec)
        self._handle_link_arrival(pkt, src, dst, self.env.now)

    def _handle_link_arrival(
        self, pkt: Packet, from_node: str, to_node: str, now: float
    ) -> None:
        pkt.hop_index += 1
        if to_node == pkt.dest_node or pkt.hop_index >= len(pkt.route) - 1:
            pkt.completed_at = now
            self.metrics.record_delivered(pkt, now)
            self._record_event(
                {
                    "kind": "deliver",
                    "time": now,
                    "packet_id": pkt.packet_id,
                    "traffic_class": pkt.traffic_class.value,
                    "sink": to_node,
                    "e2e_ms": round((pkt.end_to_end_delay or 0.0) * 1000.0, 2),
                    "wait_ms": round(pkt.total_queue_wait * 1000.0, 2),
                }
            )
            return

        next_hop = pkt.route[pkt.hop_index + 1]
        port = self.ports[(to_node, next_hop)]
        accepted = port.enqueue(pkt)
        if not accepted:
            self.metrics.record_dropped(pkt.traffic_class)

    def inject_burst(
        self, counts: Optional[Dict[TrafficClass, int]] = None
    ) -> int:
        """Immediately inject a congestion spike across traffic classes."""
        burst = counts or {
            TrafficClass.HIGH: 6,
            TrafficClass.MEDIUM: 10,
            TrafficClass.LOW: 16,
        }
        total = 0
        for c, count in burst.items():
            for _ in range(max(0, int(count))):
                self._spawn_packet(c)
                total += 1
        return total

    def step_to(self, target_sim_time: float) -> None:
        """Advance SimPy simulation up to `target_sim_time`."""
        if target_sim_time > self.env.now:
            self.env.run(until=target_sim_time)

    def run_for(self, duration_sec: float, sample_interval: float = 0.5) -> dict:
        """Run batch simulation for `duration_sec` and capture periodic timeline points."""
        t = self.env.now
        end_time = t + duration_sec
        while t < end_time - 1e-9:
            nxt = min(end_time, t + sample_interval)
            self.env.run(until=nxt)
            t = nxt
            snapshot = self.snapshot(include_events=False)
            self.metrics.timeline.append(
                {
                    "time": round(self.env.now, 2),
                    "core_depths": snapshot["routers"]["R3"]["depths"],
                    "core_total_queued": snapshot["routers"]["R3"]["total_queued"],
                    "wait_ms": {
                        c: snapshot["metrics"]["classes"][c]["recent_wait_ms"]
                        for c in ("HIGH", "MEDIUM", "LOW")
                    },
                    "throughput_kbps": {
                        c: snapshot["metrics"]["classes"][c]["live_throughput_kbps"]
                        for c in ("HIGH", "MEDIUM", "LOW")
                    },
                }
            )
        return self.snapshot(include_events=False)

    def snapshot(self, include_events: bool = True) -> dict:
        """Build complete real-time telemetry frame for WebSocket & API responses."""
        core_port = self.ports[("R3", "R4")]
        elapsed = max(1e-6, self.env.now)
        bottleneck_util = core_port.stats.busy_time / elapsed

        # Summarize R1, R2, R3 directly and aggregate R4 egress ports
        r4_ports = [self.ports[("R4", d)] for d in ("D1", "D2", "D3")]
        r4_depths = {
            c.value: sum(p.queue_depths_by_class()[c] for p in r4_ports)
            for c in TrafficClass
        }
        r4_dropped = {
            c.value: sum(p.stats.dropped_by_class[c] for p in r4_ports)
            for c in TrafficClass
        }
        r4_tx = {
            c.value: sum(p.stats.transmitted_by_class[c] for p in r4_ports)
            for c in TrafficClass
        }
        r4_active_tx = next(
            (p.snapshot()["transmitting"] for p in r4_ports if p.current_packet), None
        )
        r4_class_queues = {
            c.value: [
                item
                for p in r4_ports
                for item in p.snapshot()["class_queues"][c.value]
            ][:16]
            for c in TrafficClass
        }
        r4_fifo_packets = [
            item for p in r4_ports for item in p.snapshot()["queued_packets"]
        ][:36]

        routers = {
            "R1": self.ports[("R1", "R3")].snapshot(),
            "R2": self.ports[("R2", "R3")].snapshot(),
            "R3": core_port.snapshot(),
            "R4": {
                "router_id": "R4",
                "next_hop": "D1/D2/D3",
                "scheduler": self.config.scheduler.value,
                "bandwidth_mbps": self.config.edge_bandwidth_mbps,
                "total_queued": sum(r4_depths.values()),
                "capacity": self.config.buffer_capacity_packets * 3,
                "per_class_capacity": self.config.buffer_capacity_packets,
                "depths": r4_depths,
                "queued_packets": r4_fifo_packets,
                "class_queues": r4_class_queues,
                "transmitting": r4_active_tx,
                "virtual_time": round(sum(p.virtual_time for p in r4_ports) / 3.0, 2),
                "dropped": r4_dropped,
                "transmitted": r4_tx,
            },
        }

        metrics_summary = self.metrics.summary(
            sim_time=self.env.now,
            weights=self.config.weights,
            bottleneck_utilization=bottleneck_util,
        )

        payload = {
            "sim_time": round(self.env.now, 3),
            "config": {
                "scheduler": self.config.scheduler.value,
                "arrival_rates": {
                    c.value: self.config.arrival_rates[c] for c in TrafficClass
                },
                "packet_sizes": {
                    c.value: self.config.packet_sizes[c] for c in TrafficClass
                },
                "weights": {c.value: self.config.weights[c] for c in TrafficClass},
                "bottleneck_bandwidth_mbps": self.config.bottleneck_bandwidth_mbps,
                "buffer_capacity_packets": self.config.buffer_capacity_packets,
                "traffic_pattern": self.config.traffic_pattern.value,
                "offered_mbps": round(self.config.total_offered_mbps(), 3),
            },
            "routers": routers,
            "metrics": metrics_summary,
        }
        if include_events:
            payload["events"] = self.drain_events()
        return payload
