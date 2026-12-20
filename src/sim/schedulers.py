"""Discrete-event SimPy router output port schedulers: FIFO, Priority, and WFQ."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, List, Optional

import simpy

from src.sim.models import Packet, SchedulerType, TrafficClass


@dataclass
class PortStats:
    """Cumulative statistics tracked per router output port."""

    enqueued_by_class: Dict[TrafficClass, int] = field(
        default_factory=lambda: {c: 0 for c in TrafficClass}
    )
    transmitted_by_class: Dict[TrafficClass, int] = field(
        default_factory=lambda: {c: 0 for c in TrafficClass}
    )
    dropped_by_class: Dict[TrafficClass, int] = field(
        default_factory=lambda: {c: 0 for c in TrafficClass}
    )
    bytes_transmitted_by_class: Dict[TrafficClass, int] = field(
        default_factory=lambda: {c: 0 for c in TrafficClass}
    )
    wait_sum_by_class: Dict[TrafficClass, float] = field(
        default_factory=lambda: {c: 0.0 for c in TrafficClass}
    )
    busy_time: float = 0.0


class RouterOutputPort:
    """SimPy-driven router egress scheduler supporting FIFO, Priority, and WFQ."""

    def __init__(
        self,
        env: simpy.Environment,
        router_id: str,
        next_hop: str,
        bandwidth_mbps: float,
        propagation_ms: float,
        buffer_capacity: int,
        scheduler: SchedulerType,
        weights: Dict[TrafficClass, float],
        on_packet_transmitted: Callable[[Packet, str, str, float], None],
        on_packet_event: Optional[Callable[[dict], None]] = None,
    ) -> None:
        self.env = env
        self.router_id = router_id
        self.next_hop = next_hop
        self.bandwidth_mbps = max(0.1, bandwidth_mbps)
        self.propagation_sec = max(0.0, propagation_ms) / 1000.0
        self.buffer_capacity = max(3, buffer_capacity)
        self.scheduler = scheduler
        self.weights = {c: max(0.1, float(weights[c])) for c in TrafficClass}
        self.on_packet_transmitted = on_packet_transmitted
        self.on_packet_event = on_packet_event

        # Queue storage
        self.fifo_queue: Deque[Packet] = deque()
        self.class_queues: Dict[TrafficClass, Deque[Packet]] = {
            c: deque() for c in TrafficClass
        }

        # Exact GPS virtual-time state for WFQ
        self.virtual_time: float = 0.0
        self.last_vt_wall_time: float = 0.0
        self.gps_finish: Dict[TrafficClass, float] = {c: 0.0 for c in TrafficClass}

        # Active transmission state (for live visualization)
        self.current_packet: Optional[Packet] = None
        self.tx_started_at: float = 0.0
        self.tx_ends_at: float = 0.0

        self.stats = PortStats()
        self._wake_event: simpy.Event = self.env.event()
        self._process = self.env.process(self._run_scheduler())

    @property
    def rate_bytes_per_sec(self) -> float:
        return (self.bandwidth_mbps * 1_000_000.0) / 8.0

    @property
    def per_class_capacity(self) -> int:
        return max(3, self.buffer_capacity // 3)

    def total_queued(self) -> int:
        if self.scheduler == SchedulerType.FIFO:
            return len(self.fifo_queue)
        return sum(len(q) for q in self.class_queues.values())

    def queue_depths_by_class(self) -> Dict[TrafficClass, int]:
        if self.scheduler == SchedulerType.FIFO:
            counts = {c: 0 for c in TrafficClass}
            for pkt in self.fifo_queue:
                counts[pkt.traffic_class] += 1
            return counts
        return {c: len(self.class_queues[c]) for c in TrafficClass}

    def update_parameters(
        self,
        bandwidth_mbps: Optional[float] = None,
        buffer_capacity: Optional[int] = None,
        weights: Optional[Dict[TrafficClass, float]] = None,
        scheduler: Optional[SchedulerType] = None,
    ) -> None:
        if bandwidth_mbps is not None:
            self.bandwidth_mbps = max(0.1, float(bandwidth_mbps))
        if buffer_capacity is not None:
            self.buffer_capacity = max(3, int(buffer_capacity))
        if weights is not None:
            self.weights = {c: max(0.1, float(weights[c])) for c in TrafficClass}
        if scheduler is not None and scheduler != self.scheduler:
            self.set_scheduler(scheduler)

    def set_scheduler(self, new_scheduler: SchedulerType) -> None:
        """Hot-swap the scheduling discipline while preserving queued packets."""
        if new_scheduler == self.scheduler:
            return

        now = self.env.now
        self._advance_virtual_time(now)

        if self.scheduler == SchedulerType.FIFO:
            # Move from single FIFO deque into separate per-class deques
            for q in self.class_queues.values():
                q.clear()
            while self.fifo_queue:
                pkt = self.fifo_queue.popleft()
                c = pkt.traffic_class
                self._assign_wfq_tag(pkt)
                self.class_queues[c].append(pkt)
        elif new_scheduler == SchedulerType.FIFO:
            # Merge per-class queues into arrival-ordered FIFO deque
            merged: List[Packet] = []
            for q in self.class_queues.values():
                merged.extend(q)
                q.clear()
            merged.sort(key=lambda p: (p.enqueued_at, p.packet_id))
            self.fifo_queue = deque(merged)
        elif new_scheduler == SchedulerType.WFQ:
            # Ensure existing per-class queued packets carry valid monotonic finish tags
            for c in TrafficClass:
                self.gps_finish[c] = max(self.gps_finish[c], self.virtual_time)
                for pkt in self.class_queues[c]:
                    self._assign_wfq_tag(pkt)

        self.scheduler = new_scheduler

    def _advance_virtual_time(self, now: float) -> None:
        """Advance exact piecewise-linear GPS virtual time up to simulation time `now`."""
        remaining_dt = now - self.last_vt_wall_time
        if remaining_dt <= 1e-12:
            self.last_vt_wall_time = now
            return

        rate = self.rate_bytes_per_sec
        while remaining_dt > 1e-12:
            active = [
                c for c in TrafficClass if self.gps_finish[c] > self.virtual_time + 1e-12
            ]
            if not active:
                break
            w_sum = sum(self.weights[c] for c in active)
            next_finish = min(self.gps_finish[c] for c in active)
            dv_possible = (rate * remaining_dt) / w_sum
            dv_needed = next_finish - self.virtual_time
            if dv_possible >= dv_needed:
                self.virtual_time = next_finish
                dt_used = (dv_needed * w_sum) / rate
                remaining_dt -= dt_used
            else:
                self.virtual_time += dv_possible
                remaining_dt = 0.0

        self.last_vt_wall_time = now

    def _assign_wfq_tag(self, packet: Packet) -> None:
        c = packet.traffic_class
        start_v = max(self.gps_finish[c], self.virtual_time)
        finish_v = start_v + (packet.size_bytes / self.weights[c])
        self.gps_finish[c] = finish_v
        packet.virtual_finish = finish_v

    def enqueue(self, packet: Packet) -> bool:
        """Attempt to enqueue an arriving packet. Returns False if tail-dropped."""
        now = self.env.now
        self._advance_virtual_time(now)
        c = packet.traffic_class

        if self.scheduler == SchedulerType.FIFO:
            if len(self.fifo_queue) >= self.buffer_capacity:
                self._record_drop(packet)
                return False
            packet.enqueued_at = now
            self.fifo_queue.append(packet)
        else:
            if len(self.class_queues[c]) >= self.per_class_capacity:
                self._record_drop(packet)
                return False
            packet.enqueued_at = now
            self._assign_wfq_tag(packet)
            self.class_queues[c].append(packet)

        self.stats.enqueued_by_class[c] += 1
        if self.on_packet_event:
            self.on_packet_event(
                {
                    "kind": "enqueue",
                    "time": now,
                    "packet_id": packet.packet_id,
                    "traffic_class": c.value,
                    "router": self.router_id,
                    "next_hop": self.next_hop,
                }
            )

        if not self._wake_event.triggered:
            self._wake_event.succeed()
        return True

    def _record_drop(self, packet: Packet) -> None:
        packet.dropped = True
        packet.dropped_at_router = self.router_id
        self.stats.dropped_by_class[packet.traffic_class] += 1
        if self.on_packet_event:
            self.on_packet_event(
                {
                    "kind": "drop",
                    "time": self.env.now,
                    "packet_id": packet.packet_id,
                    "traffic_class": packet.traffic_class.value,
                    "router": self.router_id,
                    "next_hop": self.next_hop,
                }
            )

    def _dequeue_next(self) -> Optional[Packet]:
        if self.scheduler == SchedulerType.FIFO:
            return self.fifo_queue.popleft() if self.fifo_queue else None

        if self.scheduler == SchedulerType.PRIORITY:
            for c in (TrafficClass.HIGH, TrafficClass.MEDIUM, TrafficClass.LOW):
                if self.class_queues[c]:
                    return self.class_queues[c].popleft()
            return None

        # WFQ: select head packet with minimum virtual finish time
        best_class: Optional[TrafficClass] = None
        best_key: Optional[tuple] = None
        for c in (TrafficClass.HIGH, TrafficClass.MEDIUM, TrafficClass.LOW):
            q = self.class_queues[c]
            if q:
                head = q[0]
                key = (head.virtual_finish, c.priority_rank, head.packet_id)
                if best_key is None or key < best_key:
                    best_key = key
                    best_class = c

        if best_class is not None:
            return self.class_queues[best_class].popleft()
        return None

    def _run_scheduler(self):
        while True:
            if self.total_queued() == 0:
                self._wake_event = self.env.event()
                yield self._wake_event

            pkt = self._dequeue_next()
            if pkt is None:
                continue

            now = self.env.now
            self._advance_virtual_time(now)

            queue_wait = max(0.0, now - pkt.enqueued_at)
            tx_duration = pkt.size_bytes / self.rate_bytes_per_sec

            pkt.per_hop_wait[self.router_id] = queue_wait
            pkt.per_hop_tx[self.router_id] = tx_duration

            self.current_packet = pkt
            self.tx_started_at = now
            self.tx_ends_at = now + tx_duration

            if self.on_packet_event:
                self.on_packet_event(
                    {
                        "kind": "tx_start",
                        "time": now,
                        "packet_id": pkt.packet_id,
                        "traffic_class": pkt.traffic_class.value,
                        "router": self.router_id,
                        "next_hop": self.next_hop,
                        "tx_duration": tx_duration,
                        "propagation_sec": self.propagation_sec,
                        "queue_wait": queue_wait,
                    }
                )

            yield self.env.timeout(tx_duration)

            self.current_packet = None
            c = pkt.traffic_class
            self.stats.busy_time += tx_duration
            self.stats.transmitted_by_class[c] += 1
            self.stats.bytes_transmitted_by_class[c] += pkt.size_bytes
            self.stats.wait_sum_by_class[c] += queue_wait

            # Launch link propagation in parallel so next packet can serialize immediately
            self.env.process(self._propagate_packet(pkt))

    def _propagate_packet(self, pkt: Packet):
        if self.propagation_sec > 0:
            yield self.env.timeout(self.propagation_sec)
        self.on_packet_transmitted(pkt, self.router_id, self.next_hop, self.env.now)

    def snapshot(self) -> dict:
        """Return lightweight serializable port status for UI telemetry."""
        depths = self.queue_depths_by_class()
        queued_items: List[dict] = []
        if self.scheduler == SchedulerType.FIFO:
            for p in list(self.fifo_queue)[:36]:
                queued_items.append(
                    {
                        "id": p.packet_id,
                        "cls": p.traffic_class.value,
                        "size": p.size_bytes,
                    }
                )
        else:
            for c in TrafficClass:
                for p in list(self.class_queues[c])[:16]:
                    queued_items.append(
                        {
                            "id": p.packet_id,
                            "cls": p.traffic_class.value,
                            "size": p.size_bytes,
                        }
                    )

        class_queues_snapshot = {
            c.value: [
                {
                    "id": p.packet_id,
                    "cls": p.traffic_class.value,
                    "size": p.size_bytes,
                    "vf": round(p.virtual_finish, 1),
                }
                for p in list(self.class_queues[c])[:16]
            ]
            for c in TrafficClass
        }

        return {
            "router_id": self.router_id,
            "next_hop": self.next_hop,
            "scheduler": self.scheduler.value,
            "bandwidth_mbps": self.bandwidth_mbps,
            "total_queued": self.total_queued(),
            "capacity": (
                self.buffer_capacity
                if self.scheduler == SchedulerType.FIFO
                else self.per_class_capacity * 3
            ),
            "per_class_capacity": (
                self.buffer_capacity
                if self.scheduler == SchedulerType.FIFO
                else self.per_class_capacity
            ),
            "depths": {c.value: depths[c] for c in TrafficClass},
            "queued_packets": queued_items,
            "class_queues": class_queues_snapshot,
            "transmitting": (
                {
                    "id": self.current_packet.packet_id,
                    "cls": self.current_packet.traffic_class.value,
                    "progress": (
                        min(
                            1.0,
                            max(
                                0.0,
                                (self.env.now - self.tx_started_at)
                                / max(1e-9, self.tx_ends_at - self.tx_started_at),
                            ),
                        )
                        if self.tx_ends_at > self.tx_started_at
                        else 1.0
                    ),
                }
                if self.current_packet
                else None
            ),
            "virtual_time": round(self.virtual_time, 2),
            "dropped": {
                c.value: self.stats.dropped_by_class[c] for c in TrafficClass
            },
            "transmitted": {
                c.value: self.stats.transmitted_by_class[c] for c in TrafficClass
            },
        }
