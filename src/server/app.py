"""FastAPI application and real-time SimPy WebSocket telemetry streamer."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.sim.experiments import compare_schedulers
from src.sim.models import (
    SchedulerType,
    SimulationConfig,
    TrafficClass,
    TrafficPattern,
)
from src.sim.network import ROUTES, TOPOLOGY_NODES, NetworkSimulation

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class ConfigPatch(BaseModel):
    scheduler: Optional[SchedulerType] = None
    arrival_rates: Optional[Dict[str, float]] = None
    packet_sizes: Optional[Dict[str, int]] = None
    weights: Optional[Dict[str, float]] = None
    bottleneck_bandwidth_mbps: Optional[float] = Field(default=None, ge=0.2, le=20.0)
    buffer_capacity_packets: Optional[int] = Field(default=None, ge=6, le=90)
    traffic_pattern: Optional[TrafficPattern] = None
    speed_multiplier: Optional[float] = Field(default=None, ge=0.05, le=4.0)


class CompareRequest(BaseModel):
    arrival_rates: Optional[Dict[str, float]] = None
    packet_sizes: Optional[Dict[str, int]] = None
    weights: Optional[Dict[str, float]] = None
    bottleneck_bandwidth_mbps: float = Field(default=1.0, ge=0.2, le=20.0)
    buffer_capacity_packets: int = Field(default=36, ge=6, le=90)
    traffic_pattern: TrafficPattern = TrafficPattern.POISSON
    duration_sec: float = Field(default=15.0, ge=2.0, le=60.0)
    seed: int = 42


class BurstRequest(BaseModel):
    high: int = Field(default=6, ge=0, le=40)
    medium: int = Field(default=10, ge=0, le=40)
    low: int = Field(default=16, ge=0, le=50)


class LiveSimManager:
    """Manages the live SimPy environment, playback state, and WS clients."""

    def __init__(self) -> None:
        self.config = SimulationConfig()
        self.sim = NetworkSimulation(
            self.config, keep_full_history=False, emit_events=True
        )
        self.running: bool = True
        self.speed_multiplier: float = 0.2
        self.clients: Set[WebSocket] = set()
        self.chart_history: Deque[dict] = deque(maxlen=90)
        self._last_chart_sample_time: float = -1.0
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def _parse_class_map(
        self, raw: Optional[Dict[str, Any]], cast_fn: Any
    ) -> Optional[Dict[TrafficClass, Any]]:
        if not raw:
            return None
        parsed: Dict[TrafficClass, Any] = {}
        for k, v in raw.items():
            parsed[TrafficClass(k.upper())] = cast_fn(v)
        return parsed

    async def apply_patch(self, patch: ConfigPatch) -> dict:
        async with self._lock:
            if patch.speed_multiplier is not None:
                self.speed_multiplier = float(patch.speed_multiplier)
            self.sim.update_config(
                scheduler=patch.scheduler,
                arrival_rates=self._parse_class_map(patch.arrival_rates, float),
                packet_sizes=self._parse_class_map(patch.packet_sizes, int),
                weights=self._parse_class_map(patch.weights, float),
                bottleneck_bandwidth_mbps=patch.bottleneck_bandwidth_mbps,
                buffer_capacity_packets=patch.buffer_capacity_packets,
                traffic_pattern=patch.traffic_pattern,
            )
            return self.build_frame(include_events=False)

    async def reset(self, seed: Optional[int] = None) -> dict:
        async with self._lock:
            if seed is not None:
                self.config.seed = seed
            self.sim = NetworkSimulation(
                self.config, keep_full_history=False, emit_events=True
            )
            self.chart_history.clear()
            self._last_chart_sample_time = -1.0
            return self.build_frame(include_events=False)

    async def set_running(self, running: bool) -> dict:
        async with self._lock:
            self.running = running
            return self.build_frame(include_events=False)

    async def inject_burst(self, req: BurstRequest) -> dict:
        async with self._lock:
            count = self.sim.inject_burst(
                {
                    TrafficClass.HIGH: req.high,
                    TrafficClass.MEDIUM: req.medium,
                    TrafficClass.LOW: req.low,
                }
            )
            frame = self.build_frame(include_events=True)
            frame["burst_injected"] = count
            return frame

    async def apply_preset(self, preset_name: str) -> dict:
        presets: Dict[str, dict] = {
            "balanced": {
                "arrival_rates": {"HIGH": 50.0, "MEDIUM": 45.0, "LOW": 40.0},
                "bottleneck_bandwidth_mbps": 1.0,
                "buffer_capacity_packets": 36,
                "weights": {"HIGH": 5.0, "MEDIUM": 3.0, "LOW": 2.0},
                "traffic_pattern": TrafficPattern.POISSON,
            },
            "bulk_flood": {
                "arrival_rates": {"HIGH": 45.0, "MEDIUM": 40.0, "LOW": 115.0},
                "bottleneck_bandwidth_mbps": 1.0,
                "buffer_capacity_packets": 36,
                "weights": {"HIGH": 5.0, "MEDIUM": 3.0, "LOW": 2.0},
                "traffic_pattern": TrafficPattern.POISSON,
            },
            "voip_overload": {
                "arrival_rates": {"HIGH": 220.0, "MEDIUM": 80.0, "LOW": 60.0},
                "bottleneck_bandwidth_mbps": 1.0,
                "buffer_capacity_packets": 36,
                "weights": {"HIGH": 5.0, "MEDIUM": 3.0, "LOW": 2.0},
                "traffic_pattern": TrafficPattern.POISSON,
            },
            "bursty_wan": {
                "arrival_rates": {"HIGH": 55.0, "MEDIUM": 55.0, "LOW": 50.0},
                "bottleneck_bandwidth_mbps": 1.0,
                "buffer_capacity_packets": 30,
                "weights": {"HIGH": 6.0, "MEDIUM": 3.0, "LOW": 1.0},
                "traffic_pattern": TrafficPattern.BURSTY,
            },
        }
        if preset_name not in presets:
            raise HTTPException(status_code=404, detail=f"Unknown preset '{preset_name}'")
        p = presets[preset_name]
        patch = ConfigPatch(**p)
        return await self.apply_patch(patch)

    def build_frame(self, include_events: bool = True) -> dict:
        snap = self.sim.snapshot(include_events=include_events)
        snap["running"] = self.running
        snap["speed_multiplier"] = self.speed_multiplier
        if (
            self.sim.env.now - self._last_chart_sample_time >= 0.15
            or not self.chart_history
        ):
            self._last_chart_sample_time = self.sim.env.now
            cls_m = snap["metrics"]["classes"]
            r3 = snap["routers"]["R3"]
            self.chart_history.append(
                {
                    "t": round(self.sim.env.now, 2),
                    "wait": {
                        c: cls_m[c]["recent_wait_ms"] for c in ("HIGH", "MEDIUM", "LOW")
                    },
                    "depths": r3["depths"],
                    "kbps": {
                        c: cls_m[c]["live_throughput_kbps"]
                        for c in ("HIGH", "MEDIUM", "LOW")
                    },
                }
            )
        snap["chart_history"] = list(self.chart_history)
        return snap

    async def _broadcast(self, payload: dict) -> None:
        if not self.clients:
            return
        dead: List[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def _loop(self) -> None:
        tick_sec = 0.04  # 25 Hz animation & telemetry frame rate
        while True:
            await asyncio.sleep(tick_sec)
            frame: Optional[dict] = None
            async with self._lock:
                if self.running:
                    dt_sim = tick_sec * self.speed_multiplier
                    self.sim.step_to(self.sim.env.now + dt_sim)
                    frame = self.build_frame(include_events=True)
                elif self.clients:
                    frame = self.build_frame(include_events=False)
            if frame is not None and self.clients:
                await self._broadcast(frame)


manager = LiveSimManager()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await manager.start()
    try:
        yield
    finally:
        await manager.stop()


app = FastAPI(
    title="SimPy 3D Network Packet Scheduling Lab",
    description="Interactive 3D SimPy Simulation for FIFO, Priority, and WFQ Scheduling",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/topology")
async def get_topology() -> dict:
    links = [
        {
            "src": spec.src,
            "dst": spec.dst,
            "bandwidth_mbps": spec.bandwidth_mbps,
            "propagation_ms": spec.propagation_ms,
            "is_bottleneck": (spec.src, spec.dst) == ("R3", "R4"),
        }
        for spec in manager.sim.links.values()
    ]
    return {
        "nodes": TOPOLOGY_NODES,
        "links": links,
        "routes": {c.value: route for c, route in ROUTES.items()},
    }


@app.get("/api/state")
async def get_state() -> dict:
    async with manager._lock:
        return manager.build_frame(include_events=False)


@app.post("/api/control")
async def update_control(patch: ConfigPatch) -> dict:
    frame = await manager.apply_patch(patch)
    await manager._broadcast(frame)
    return frame


@app.post("/api/pause")
async def pause_sim() -> dict:
    frame = await manager.set_running(False)
    await manager._broadcast(frame)
    return frame


@app.post("/api/resume")
async def resume_sim() -> dict:
    frame = await manager.set_running(True)
    await manager._broadcast(frame)
    return frame


@app.post("/api/reset")
async def reset_sim() -> dict:
    frame = await manager.reset()
    await manager._broadcast(frame)
    return frame


@app.post("/api/burst")
async def trigger_burst(req: BurstRequest) -> dict:
    frame = await manager.inject_burst(req)
    await manager._broadcast(frame)
    return frame


@app.post("/api/preset/{preset_name}")
async def apply_preset(preset_name: str) -> dict:
    frame = await manager.apply_preset(preset_name)
    await manager._broadcast(frame)
    return frame


@app.post("/api/compare")
async def run_comparison(req: CompareRequest) -> dict:
    cfg = SimulationConfig(
        bottleneck_bandwidth_mbps=req.bottleneck_bandwidth_mbps,
        buffer_capacity_packets=req.buffer_capacity_packets,
        traffic_pattern=req.traffic_pattern,
        seed=req.seed,
    )
    if req.arrival_rates:
        for k, v in req.arrival_rates.items():
            cfg.arrival_rates[TrafficClass(k.upper())] = max(0.0, float(v))
    if req.packet_sizes:
        for k, v in req.packet_sizes.items():
            cfg.packet_sizes[TrafficClass(k.upper())] = max(64, int(v))
    if req.weights:
        for k, v in req.weights.items():
            cfg.weights[TrafficClass(k.upper())] = max(0.1, float(v))

    result = await asyncio.to_thread(
        compare_schedulers, cfg, req.duration_sec, 0.5
    )
    return result


@app.websocket("/ws/live")
async def websocket_live(ws: WebSocket) -> None:
    await ws.accept()
    manager.clients.add(ws)
    try:
        async with manager._lock:
            initial = manager.build_frame(include_events=False)
        await ws.send_json(initial)
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")
            if action == "update_config":
                patch = ConfigPatch(**(msg.get("payload") or {}))
                frame = await manager.apply_patch(patch)
                await manager._broadcast(frame)
            elif action == "pause":
                frame = await manager.set_running(False)
                await manager._broadcast(frame)
            elif action == "resume":
                frame = await manager.set_running(True)
                await manager._broadcast(frame)
            elif action == "reset":
                frame = await manager.reset()
                await manager._broadcast(frame)
            elif action == "burst":
                frame = await manager.inject_burst(BurstRequest(**(msg.get("payload") or {})))
                await manager._broadcast(frame)
    except WebSocketDisconnect:
        manager.clients.discard(ws)
    except Exception:
        manager.clients.discard(ws)


# Mount static frontend directories
app.mount("/css", StaticFiles(directory=WEB_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=WEB_DIR / "js"), name="js")
app.mount("/vendor", StaticFiles(directory=WEB_DIR / "vendor"), name="vendor")
