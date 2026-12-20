# SimPy NetSim 3D — FIFO, Priority & Weighted Fair Scheduling Simulator

An interactive 3D discrete-event network simulation platform built with **SimPy**, **FastAPI**, **WebSockets**, **Three.js**, and **Chart.js** to model, animate, and benchmark **FIFO**, **Strict Priority (PQ)**, and **Weighted Fair Queueing (WFQ)** across a multi-router WAN bottleneck topology.

---

## Features
- **Authentic SimPy Discrete-Event Core (`src/sim/`)**:
  - 4-router (`R1`–`R4`) multi-hop topology with 3 service classes: `HIGH` (VoIP / Control, 400 B), `MEDIUM` (Video Stream, 800 B), and `LOW` (Bulk Transfer, 1400 B).
  - Real `RouterOutputPort` schedulers for **FIFO**, **Strict Non-Preemptive Priority**, and **WFQ** (exact piecewise-linear GPS virtual clock $V(t)$ and finish tags $F_c^k = \max(F_c^{k-1}, V(t)) + L_k / w_c$).
  - Live hot-swapping between schedulers without losing in-flight or queued packets.
  - Poisson and 2-state Markov-Modulated Bursty traffic patterns plus on-demand congestion burst injection.
- **Interactive 3D WebGL Visualizer (`src/web/`)**:
  - Live 3D routers with floating real-time animated queue trays (single shared rack in FIFO; 3 color-coded parallel lanes in Priority & WFQ), spinning egress transmitter rings, moving packets along curved fiber links, and crimson tail-drop particle bursts.
  - Adjustable packet arrival rates ($\lambda$), WFQ weights ($w_1:w_2:w_3$), bottleneck bandwidth, buffer size, simulation speed (`0.1x`–`1.0x`), camera presets (`Overview`, `Core R3`, `Queue View`, `Top-Down`), and click-to-inspect router telemetry.
  - Real-time rolling Chart.js graphs (Queue Waiting Time, Core `R3` Queue Depth, Throughput Share) + interactive **3-Way Comparison Modal** (`Compare All 3`).
- **Analysis, Diagrams, Tests & Documentation**:
  - Automated `pytest` unit & integration test suite (`tests/`).
  - High-DPI topology diagram and comparative evaluation plots (`docs/diagrams/`), CSV benchmarks (`results/`), full technical report (`docs/REPORT.md` & `docs/SimPy_Scheduling_Report.docx`), and 25 Viva Q&As (`docs/VIVA_QUESTIONS.md`).

---

## Preview

![Network Topology](docs/diagrams/network_topology.png)

| FIFO (Shared Queue) | Strict Priority (PQ) |
| --- | --- |
| ![Live 3D FIFO](screenshots/01_live_3d_fifo.png) | ![Live 3D Priority](screenshots/02_live_3d_priority.png) |
| **WFQ (Core R3 View)** | **3-Way Comparison Modal** |
| ![Live 3D WFQ Core](screenshots/03_live_3d_wfq_core.png) | ![Compare Modal](screenshots/04_compare_modal.png) |

---

## Project Structure
```text
CN2/
├── src/
│   ├── sim/            # SimPy network, schedulers (FIFO/PQ/WFQ), metrics, experiments
│   ├── server/         # FastAPI REST + WebSocket telemetry server
│   ├── web/            # Three.js 3D scene, Chart.js live graphs, glass UI
│   └── analysis/       # Topology diagram, comparison plot & CSV generator
├── tests/              # Pytest unit, network, and API/WS integration tests
├── scripts/            # Server launcher & Playwright screenshot verification
├── docs/               # REPORT.md, SimPy_Scheduling_Report.docx, VIVA_QUESTIONS.md, and diagrams/
├── screenshots/        # Verified live 3D WebGL UI captures
├── results/            # comparison_summary.csv & load_sweep.csv
└── requirements.txt
```

---

## Quick Start

### 1. Clone, Create Virtual Environment & Install Dependencies
```powershell
git clone https://github.com/Tejas7575/CN2.git
cd CN2
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(On macOS/Linux, activate with `source .venv/bin/activate`.)*

### 2. Launch the Interactive 3D Web Application
**Windows (PowerShell):**
```powershell
.\scripts\run_app.ps1
```
**Cross-platform:**
```bash
uvicorn src.server.app:app --host 127.0.0.1 --port 8000
```
Then open **http://127.0.0.1:8000** in your browser.

### 3. Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### 4. Regenerate Topology Diagram, Benchmark Charts & CSVs
```powershell
.\.venv\Scripts\python.exe -m src.analysis.generate_artifacts
```

### 5. Export the Word Report (`.docx`)
```powershell
.\.venv\Scripts\python.exe -m src.analysis.export_docx
```
