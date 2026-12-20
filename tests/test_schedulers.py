"""Unit tests for FIFO, Priority, and WFQ SimPy output port schedulers."""

from __future__ import annotations

import simpy
import pytest

from src.sim.models import Packet, SchedulerType, TrafficClass
from src.sim.schedulers import RouterOutputPort


def make_packet(
    pid: int, traffic_class: TrafficClass, size_bytes: int, created_at: float
) -> Packet:
    return Packet(
        packet_id=pid,
        flow_id=f"F-{traffic_class.value}",
        traffic_class=traffic_class,
        size_bytes=size_bytes,
        created_at=created_at,
        source_node="S1",
        dest_node="D1",
        route=["S1", "R3", "D1"],
    )


def test_fifo_preserves_exact_arrival_order_and_tail_drops() -> None:
    env = simpy.Environment()
    order: list[int] = []

    def on_tx(pkt: Packet, _src: str, _dst: str, _t: float) -> None:
        order.append(pkt.packet_id)

    port = RouterOutputPort(
        env=env,
        router_id="R3",
        next_hop="R4",
        bandwidth_mbps=1.0,
        propagation_ms=0.0,
        buffer_capacity=3,
        scheduler=SchedulerType.FIFO,
        weights={TrafficClass.HIGH: 5, TrafficClass.MEDIUM: 3, TrafficClass.LOW: 2},
        on_packet_transmitted=on_tx,
    )

    # First packet triggers tx immediately; next 3 fill buffer of 3; 5th drops!
    def sender():
        yield env.timeout(0.0)
        p1 = make_packet(1, TrafficClass.LOW, 1000, 0.0)
        p2 = make_packet(2, TrafficClass.LOW, 1000, 0.0)
        p3 = make_packet(3, TrafficClass.MEDIUM, 1000, 0.0)
        p4 = make_packet(4, TrafficClass.HIGH, 1000, 0.0)
        p5 = make_packet(5, TrafficClass.HIGH, 1000, 0.0)

        assert port.enqueue(p1) is True
        # Advance infinitesimally so _run_scheduler pops p1 and starts tx
        yield env.timeout(1e-6)
        assert port.enqueue(p2) is True
        assert port.enqueue(p3) is True
        assert port.enqueue(p4) is True
        assert port.enqueue(p5) is False  # tail drop when buffer capacity == 3

    env.process(sender())
    env.run(until=0.2)

    assert order == [1, 2, 3, 4]
    assert port.stats.dropped_by_class[TrafficClass.HIGH] == 1


def test_priority_serves_high_before_medium_and_low() -> None:
    env = simpy.Environment()
    order: list[int] = []

    def on_tx(pkt: Packet, _src: str, _dst: str, _t: float) -> None:
        order.append(pkt.packet_id)

    port = RouterOutputPort(
        env=env,
        router_id="R3",
        next_hop="R4",
        bandwidth_mbps=1.0,
        propagation_ms=0.0,
        buffer_capacity=30,
        scheduler=SchedulerType.PRIORITY,
        weights={TrafficClass.HIGH: 5, TrafficClass.MEDIUM: 3, TrafficClass.LOW: 2},
        on_packet_transmitted=on_tx,
    )

    def sender():
        # First packet occupies the wire (8 ms for 1000B @ 1 Mbps)
        assert port.enqueue(make_packet(1, TrafficClass.LOW, 1000, 0.0))
        yield env.timeout(0.001)
        # While packet 1 is transmitting, queue Low, Medium, High
        assert port.enqueue(make_packet(2, TrafficClass.LOW, 1000, 0.001))
        assert port.enqueue(make_packet(3, TrafficClass.MEDIUM, 1000, 0.001))
        assert port.enqueue(make_packet(4, TrafficClass.HIGH, 1000, 0.001))
        assert port.enqueue(make_packet(5, TrafficClass.HIGH, 1000, 0.001))

    env.process(sender())
    env.run(until=0.2)

    assert order == [1, 4, 5, 3, 2]


def test_wfq_delivers_weighted_proportional_bandwidth_under_saturation() -> None:
    env = simpy.Environment()

    port = RouterOutputPort(
        env=env,
        router_id="R3",
        next_hop="R4",
        bandwidth_mbps=1.0,
        propagation_ms=0.0,
        buffer_capacity=60,
        scheduler=SchedulerType.WFQ,
        weights={TrafficClass.HIGH: 5.0, TrafficClass.MEDIUM: 3.0, TrafficClass.LOW: 2.0},
        on_packet_transmitted=lambda *_args: None,
    )

    def backlogged_feeder():
        pid = 1
        while env.now < 2.0:
            for c in TrafficClass:
                if len(port.class_queues[c]) < port.per_class_capacity:
                    port.enqueue(make_packet(pid, c, 500, env.now))
                    pid += 1
            yield env.timeout(0.005)

    env.process(backlogged_feeder())
    env.run(until=2.0)

    b_high = port.stats.bytes_transmitted_by_class[TrafficClass.HIGH]
    b_med = port.stats.bytes_transmitted_by_class[TrafficClass.MEDIUM]
    b_low = port.stats.bytes_transmitted_by_class[TrafficClass.LOW]
    total = b_high + b_med + b_low

    assert total > 200_000
    assert abs((b_high / total) - 0.5) < 0.03
    assert abs((b_med / total) - 0.3) < 0.03
    assert abs((b_low / total) - 0.2) < 0.03


def test_hot_swap_scheduler_preserves_queued_packets() -> None:
    env = simpy.Environment()
    delivered: list[int] = []

    port = RouterOutputPort(
        env=env,
        router_id="R3",
        next_hop="R4",
        bandwidth_mbps=1.0,
        propagation_ms=0.0,
        buffer_capacity=30,
        scheduler=SchedulerType.FIFO,
        weights={TrafficClass.HIGH: 5.0, TrafficClass.MEDIUM: 3.0, TrafficClass.LOW: 2.0},
        on_packet_transmitted=lambda p, *_: delivered.append(p.packet_id),
    )

    def driver():
        port.enqueue(make_packet(1, TrafficClass.LOW, 1000, 0.0))
        yield env.timeout(1e-6)
        port.enqueue(make_packet(2, TrafficClass.LOW, 1000, 0.0))
        port.enqueue(make_packet(3, TrafficClass.HIGH, 1000, 0.0))
        assert port.total_queued() == 2

        port.set_scheduler(SchedulerType.WFQ)
        assert port.total_queued() == 2

        port.set_scheduler(SchedulerType.PRIORITY)
        assert port.total_queued() == 2

        port.set_scheduler(SchedulerType.FIFO)
        assert port.total_queued() == 2

    env.process(driver())
    env.run(until=0.2)
    assert set(delivered) == {1, 2, 3}
