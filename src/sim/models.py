"""Domain models and configuration structures for the SimPy network simulator."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class SchedulerType(str, Enum):
    """Supported packet scheduling algorithms."""

    FIFO = "FIFO"
    PRIORITY = "PRIORITY"
    WFQ = "WFQ"


class TrafficClass(str, Enum):
    """Traffic service classes ordered from highest to lowest urgency."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

    @property
    def priority_rank(self) -> int:
        return {
            TrafficClass.HIGH: 0,
            TrafficClass.MEDIUM: 1,
            TrafficClass.LOW: 2,
        }[self]

    @property
    def label(self) -> str:
        return {
            TrafficClass.HIGH: "VoIP / Control",
            TrafficClass.MEDIUM: "Video Stream",
            TrafficClass.LOW: "Bulk Transfer",
        }[self]

    @property
    def color(self) -> str:
        return {
            TrafficClass.HIGH: "#00e5ff",
            TrafficClass.MEDIUM: "#ffb703",
            TrafficClass.LOW: "#a855f7",
        }[self]


class TrafficPattern(str, Enum):
    """Packet inter-arrival distribution patterns."""

    POISSON = "POISSON"
    BURSTY = "BURSTY"


@dataclass
class LinkSpec:
    """Directed network link characteristics."""

    src: str
    dst: str
    bandwidth_mbps: float
    propagation_ms: float

    @property
    def link_id(self) -> str:
        return f"{self.src}->{self.dst}"


@dataclass
class Packet:
    """Represents a single network packet traversing the multi-router topology."""

    packet_id: int
    flow_id: str
    traffic_class: TrafficClass
    size_bytes: int
    created_at: float
    source_node: str
    dest_node: str
    route: List[str]
    hop_index: int = 0
    enqueued_at: float = 0.0
    virtual_finish: float = 0.0
    completed_at: Optional[float] = None
    dropped: bool = False
    dropped_at_router: Optional[str] = None
    per_hop_wait: Dict[str, float] = field(default_factory=dict)
    per_hop_tx: Dict[str, float] = field(default_factory=dict)

    @property
    def priority(self) -> int:
        return self.traffic_class.priority_rank

    @property
    def total_queue_wait(self) -> float:
        return sum(self.per_hop_wait.values())

    @property
    def end_to_end_delay(self) -> Optional[float]:
        if self.completed_at is None:
            return None
        return self.completed_at - self.created_at


@dataclass
class SimulationConfig:
    """Full parameter set controlling a SimPy scheduling simulation run."""

    scheduler: SchedulerType = SchedulerType.FIFO
    arrival_rates: Dict[TrafficClass, float] = field(
        default_factory=lambda: {
            TrafficClass.HIGH: 50.0,
            TrafficClass.MEDIUM: 45.0,
            TrafficClass.LOW: 40.0,
        }
    )
    packet_sizes: Dict[TrafficClass, int] = field(
        default_factory=lambda: {
            TrafficClass.HIGH: 400,
            TrafficClass.MEDIUM: 800,
            TrafficClass.LOW: 1400,
        }
    )
    weights: Dict[TrafficClass, float] = field(
        default_factory=lambda: {
            TrafficClass.HIGH: 5.0,
            TrafficClass.MEDIUM: 3.0,
            TrafficClass.LOW: 2.0,
        }
    )
    bottleneck_bandwidth_mbps: float = 1.0
    access_bandwidth_mbps: float = 4.0
    edge_bandwidth_mbps: float = 10.0
    buffer_capacity_packets: int = 36
    traffic_pattern: TrafficPattern = TrafficPattern.POISSON
    burst_multiplier: float = 2.2
    seed: int = 42

    def normalized_weights(self) -> Dict[TrafficClass, float]:
        total = sum(max(0.1, float(self.weights[c])) for c in TrafficClass)
        return {c: max(0.1, float(self.weights[c])) / total for c in TrafficClass}

    def total_offered_mbps(self) -> float:
        bits_per_sec = sum(
            max(0.0, self.arrival_rates[c]) * self.packet_sizes[c] * 8.0
            for c in TrafficClass
        )
        return bits_per_sec / 1_000_000.0
