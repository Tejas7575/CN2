# SimPy Multi-Router Packet Scheduling Simulation & Interactive 3D Visualizer
**Comparative Performance Study of FIFO, Strict Priority (PQ), and Weighted Fair Queueing (WFQ)**

---

## 1. Abstract & Objectives
Modern packet-switched networks carry heterogeneous traffic flows with conflicting Quality of Service (QoS) requirements—ranging from latency-sensitive real-time VoIP packets and interactive video frames to throughput-hungry bulk file transfers. When traffic converges at a congested bottleneck link, the router's **packet scheduling algorithm** determines waiting times, tail latency, packet loss distribution, and inter-class fairness.

This project implements a complete, end-to-end discrete-event network simulation using **SimPy (v4.1.2)** coupled with an interactive **3D WebGL (Three.js)** live network visualization dashboard served over **FastAPI + WebSockets**. The primary objectives are:
1. Model a realistic 4-router, 3-service-class multi-hop network in SimPy supporting **FIFO**, **Strict Priority (PQ)**, and **Weighted Fair Queueing (WFQ)** with exact Generalized Processor Sharing (GPS) virtual-time tracking.
2. Provide an interactive 3D command center displaying routers (`R1`–`R4`), live animated single-lane and multi-lane 3D packet queues, in-flight packet motion across curved fiber links, tail-drop particle bursts, and live parameter controls.
3. Quantitatively benchmark mean waiting time, P95/P99 tail latency, RFC-style jitter, packet drop rate, delivered throughput, and Jain's Fairness Index across balanced and overloaded traffic regimes.

---

## 2. Network Topology & Simulation Model

The simulated topology comprises **10 nodes** (3 traffic sources, 4 routers, and 3 destination sinks) connected by **9 directed links**:

![Multi-Router Network Topology & Scheduling Architecture](diagrams/network_topology.png)

### 2.1 Traffic Service Classes & Routes
| Traffic Class | Source → Sink | Multi-Hop Path | Mean Packet Size | Default Arrival Rate ($\lambda$) | Default WFQ Weight ($w_i$) |
| :--- | :---: | :--- | :---: | :---: | :---: |
| **HIGH** (`VoIP / Control`) | `S1 → D1` | `S1 → R1 → R3 → R4 → D1` | 400 B (3,200 bits) | 50 pkt/s (160 kbps) | $w_1 = 5$ (50%) |
| **MEDIUM** (`Video Stream`) | `S2 → D2` | `S2 → R2 → R3 → R4 → D2` | 800 B (6,400 bits) | 45 pkt/s (288 kbps) | $w_2 = 3$ (30%) |
| **LOW** (`Bulk Transfer`) | `S3 → D3` | `S3 → R2 → R3 → R4 → D3` | 1,400 B (11,200 bits) | 40 pkt/s (448 kbps) | $w_3 = 2$ (20%) |

### 2.2 Link & Buffer Specifications
- **Edge Links** (`S1→R1`, `S2→R2`, `S3→R2`, `R4→D1/D2/D3`): `10.0 Mbps`, `20–22 ms` propagation delay.
- **Ingress-to-Core Links** (`R1→R3`, `R2→R3`): `4.0 Mbps`, `32 ms` propagation delay.
- **WAN Bottleneck Link** (`R3→R4`): `1.0 Mbps` (`125,000 B/s`), `50 ms` propagation delay.
- **Router Buffer Memory**: `36` packets total per output port. In **FIFO**, all classes share a single `36`-packet buffer; in **Priority** and **WFQ**, total router memory is partitioned across three isolated per-class queues of `12` packets each (`3 × 12 = 36`) so low-priority bulk floods cannot exhaust buffer space reserved for VoIP packets.

---

## 3. Scheduling Algorithms Implemented in SimPy

Each router egress port (`RouterOutputPort` in `src/sim/schedulers.py`) runs a `simpy.Environment` event loop (`_run_scheduler`) triggered by packet arrival events (`_wake_event`), computing transmission serialization delay `L_k / R` and launching parallel link propagation processes (`_propagate_packet`).

### 3.1 FIFO (First-In, First-Out)
- **Data Structure**: Single Python `deque` of capacity `B = 36` packets.
- **Service Rule**: Dequeues strictly from the head (`popleft()`).
- **Behavior**: Class-agnostic; treats 400 B VoIP and 1,400 B Bulk packets identically, causing **head-of-line (HoL) delay inflation** and uniform tail-drops across all classes during congestion.

### 3.2 Strict Non-Preemptive Priority Queueing (PQ)
- **Data Structure**: Three separate per-class `deque`s (`HIGH`, `MEDIUM`, `LOW`), each of capacity `12`.
- **Service Rule**: Whenever the transmitter finishes the current packet, it selects the head of the highest-priority non-empty queue (`HIGH` → `MEDIUM` → `LOW`).
- **Behavior**: Minimizes latency and jitter for `HIGH` priority VoIP traffic, but exposes `LOW` (and potentially `MEDIUM`) to **complete starvation** when `HIGH` arrival rate approaches or exceeds the bottleneck bandwidth.

### 3.3 Weighted Fair Queueing (WFQ / Packet-by-Packet GPS)
- **Data Structure**: Three per-class `deque`s (`HIGH`, `MEDIUM`, `LOW`) plus a piecewise-linear **Generalized Processor Sharing (GPS) virtual clock** $V(t)$.
- **Virtual Time Advance**: Between wall instants $t_{\text{last}}$ and $t_{\text{now}}$, while the active GPS session set $B(t) = \{c : F_c > V(t)\}$ is non-empty, virtual time progresses piecewise linearly at rate:
  $$\frac{dV}{dt} = \frac{R}{\sum_{j \in B(t)} w_j}$$
  where $R$ is link capacity in bytes/second and $w_j$ is class $j$'s configured weight.
- **Finish Tag Assignment**: Upon arrival of packet $k$ of class $c$ with length $L_k$, its virtual finish tag is computed as:
  $$F_c^k = \max\bigl(F_c^{k-1},\; V(t)\bigr) + \frac{L_k}{w_c}$$
- **Service Rule**: Selects the head-of-line packet across all non-empty queues with the **minimum `virtual_finish` tag** $F_c^k$. This guarantees every backlogged class at least its proportional share $\frac{w_c}{\sum w_j} R$ and eliminates starvation.

---

## 4. Interactive 3D System & Live Features

The web dashboard (`src/server/app.py` + `src/web/`) connects a 25 Hz SimPy WebSocket telemetry stream (`/ws/live`) to a hardware-accelerated Three.js WebGL scene (`src/web/js/scene3d.js`) and Chart.js plots (`src/web/js/charts.js`):

- **3D Router & Queue Visualization**: Routers `R1`–`R4` render floating translucent queue racks directly above each chassis—1 wide shared queue in FIFO mode and 3 color-coded parallel lanes (`Cyan = HIGH`, `Amber = MEDIUM`, `Violet = LOW`) in Priority and WFQ modes—plus spinning egress transmitter rings and red tail-drop spark bursts.
- **Moving Packets in Flight**: Every packet generated in SimPy traverses curved fiber tubes scaled by byte length and synchronized with SimPy simulation time (`0.1x`–`1.0x` playback).
- **Live Controls**: Switch schedulers live (with in-flight packet migration), adjust $\lambda_{\text{HIGH}}, \lambda_{\text{MED}}, \lambda_{\text{LOW}}$, tune WFQ weights ($w_1:w_2:w_3$), vary bottleneck bandwidth (`0.4–4.0 Mbps`) and buffer size (`12–72`), toggle Poisson vs. Bursty traffic, trigger congestion spikes (`⚡ Burst`), and run an on-demand 3-way comparison (`📊 Compare All 3`).

| Live 3D View — FIFO (Bulk Flood) | Live 3D View — Priority (Bulk Flood) |
| :---: | :---: |
| ![Live 3D FIFO](../screenshots/01_live_3d_fifo.png) | ![Live 3D Priority](../screenshots/02_live_3d_priority.png) |
| **Live 3D Core R3 Close-Up — WFQ** | **Interactive 3-Way Comparison Modal** |
| ![Live 3D WFQ Core R3](../screenshots/03_live_3d_wfq_core.png) | ![Compare Modal](../screenshots/04_compare_modal.png) |

---

## 5. Experimental Results & Quantitative Analysis

All experiments were executed deterministically (`seed = 42`, `duration = 20.0 s`, `bottleneck = 1.0 Mbps`, `weights = 5:3:2`) using `src/analysis/generate_artifacts.py`. Full tables are stored in `results/comparison_summary.csv` and `results/load_sweep.csv`.

### 5.1 Scenario A — Balanced Near-Capacity Load (~89.6% Offered Load)
Traffic: `HIGH = 50 pkt/s (160 kbps)`, `MEDIUM = 45 pkt/s (288 kbps)`, `LOW = 40 pkt/s (448 kbps)`, Total = `0.896 Mbps`.

| Scheduler | High Wait (ms) | Med Wait (ms) | Low Wait (ms) | High P95 (ms) | Low P95 (ms) | High Jitter (ms) | Drop Rate | Weighted Fairness |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **FIFO** | 25.83 | 26.18 | 24.69 | 76.95 | 75.00 | 7.47 | 0.0% | 0.6937 |
| **PRIORITY** | **4.31** | **8.66** | 43.93 | **11.04** | 134.33 | **3.39** | 0.0% | 0.6943 |
| **WFQ** | **4.53** | 10.73 | 42.52 | 11.49 | 131.85 | 3.54 | 0.0% | 0.6943 |

**Observation**: Under 90% load, **Priority** and **WFQ** cut mean VoIP waiting time by **~83%** (`25.83 ms → 4.31–4.53 ms`) and P95 tail latency by **~85%** (`76.95 ms → 11.04–11.49 ms`) compared to FIFO, with zero packet drops because total offered traffic fits within the `1.0 Mbps` bottleneck.

### 5.2 Scenario B — VoIP Overload (~189% Offered Load: Priority Starvation vs. WFQ Fairness)
Traffic: `HIGH = 220 pkt/s (704 kbps)`, `MEDIUM = 80 pkt/s (512 kbps)`, `LOW = 60 pkt/s (672 kbps)`, Total = `1.888 Mbps` vs. `1.0 Mbps` bottleneck.

| Scheduler | High Wait (ms) | Med Wait (ms) | Low Wait (ms) | High Drop | Med Drop | Low Drop | Throughput (H / M / L kbps) | Jain's Fairness | Weighted Fairness |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **FIFO** | 184.08 | 183.40 | 183.68 | 47.4% | 46.3% | 44.1% | 362.8 / 281.3 / 349.3 | **0.9885** | 0.8697 |
| **PRIORITY** | **7.12** | 231.20 | **STARVED** | **0.0%** | 43.3% | **98.8%** | 698.1 / 295.4 / **0.0** | 0.5726 | 0.6473 |
| **WFQ (5:3:2)** | 66.49 | 237.65 | 637.42 | 28.4% | 42.5% | 67.9% | **497.0 / 298.1 / 198.5** | 0.8769 | **1.0000** |

![Waiting Time and Throughput Comparison](diagrams/waiting_time_comparison.png)

### 5.3 VoIP Contention Ramp & Queue Occupancy Over Time
Sweeping `HIGH` arrival rate from `40` to `280 pkt/s` (`124.8%` to `201.6%` total load against `MEDIUM = 70 pkt/s`, `LOW = 60 pkt/s`) demonstrates the exact bifurcation between **Priority** and **WFQ**:

![VoIP Contention Ramp Load Sweep](diagrams/load_sweep_analysis.png)

![Core Bottleneck Queue Occupancy Timeline](diagrams/queue_dynamics_timeline.png)

---

## 6. Key Findings & Conclusions
1. **FIFO** enforces equal average queuing latency across classes (`~184 ms` under overload) but fails QoS guarantees completely: real-time VoIP suffers identical queuing delay and `47.4%` packet loss alongside bulk traffic.
2. **Strict Priority (PQ)** provides optimal VoIP latency (`4.31 ms` balanced, `7.12 ms` under overload, `0.0%` VoIP drop), making it ideal when high-priority traffic is strictly admission-controlled. Without rate limiting, however, Priority **completely starves `LOW` traffic** (`0.0 kbps`, `98.8%` dropped, weighted fairness falling to `0.4699` at `201.6%` load).
3. **Weighted Fair Queueing (WFQ)** combines low-latency differentiation at moderate loads (`4.53 ms` VoIP wait at 90% load) with strict bandwidth isolation under overload: delivered throughput converged to **`497.0 : 298.1 : 198.5 kbps`**, matching the `5 : 3 : 2` (`500 : 300 : 200 kbps`) target with a **Weighted Jain's Fairness Index of `1.0000`** and zero starvation.

---

## 7. Verification & Reproducibility
- Automated test suite: `pytest -v` passes **11 / 11** unit and API/WebSocket integration tests (`tests/test_schedulers.py`, `tests/test_network.py`, `tests/test_server.py`).
- Re-generate all static charts & CSVs: `python -m src.analysis.generate_artifacts`.
- Launch the interactive 3D simulation server: `uvicorn src.server.app:app --host 127.0.0.1 --port 8000` (or `.\scripts\run_app.ps1`).
