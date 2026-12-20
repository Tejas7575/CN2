"""Export formatted Word (.docx) project report with embedded diagrams and screenshots."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent.parent
DOCS = ROOT / "docs"
DIAG = DOCS / "diagrams"
SHOTS = ROOT / "screenshots"
RESULTS = ROOT / "results"


def add_heading_styled(doc: Document, text: str, level: int) -> None:
    h = doc.add_heading(text, level=level)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0x0F, 0x2B, 0x5B)


def add_image_with_caption(
    doc: Document, img_path: Path, caption: str, width_in: float = 6.2
) -> None:
    if not img_path.exists():
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(img_path), width=Inches(width_in))
    cap = doc.add_paragraph(caption)
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in cap.runs:
        run.italic = True
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)


def build_docx() -> Path:
    doc = Document()

    title = doc.add_heading(
        "SimPy Multi-Router Packet Scheduling Simulation &\nInteractive 3D Network Visualizer",
        level=0,
    )
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    sub = doc.add_paragraph(
        "Comparative Evaluation of FIFO, Strict Priority (PQ), and Weighted Fair Queueing (WFQ)"
    )
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.runs[0].italic = True

    add_heading_styled(doc, "1. Executive Summary & Objectives", 1)
    doc.add_paragraph(
        "This project implements a complete discrete-event network simulation using SimPy "
        "paired with an interactive 3D WebGL (Three.js) visualizer over FastAPI and WebSockets. "
        "Three heterogeneous service classes—VoIP/Control (HIGH, 400 B), Video Stream (MEDIUM, 800 B), "
        "and Bulk Transfer (LOW, 1400 B)—traverse a 4-router topology (R1–R4) converging onto a "
        "1.0 Mbps bottleneck link (R3 → R4) with a 36-packet router buffer."
    )

    add_heading_styled(doc, "2. Multi-Router Topology & Queueing Architecture", 1)
    add_image_with_caption(
        doc,
        DIAG / "network_topology.png",
        "Figure 1: Multi-router SimPy network topology and scheduling architectures (FIFO, PQ, WFQ).",
    )

    add_heading_styled(doc, "3. Scheduling Algorithms Implemented", 1)
    bullets = [
        ("FIFO (First-In, First-Out): ", "Single shared 36-packet deque serving packets in strict arrival order. Vulnerable to head-of-line delay inflation and uniform tail-drops."),
        ("Strict Priority (PQ): ", "Three isolated 12-packet per-class queues serving HIGH before MEDIUM before LOW. Minimizes VoIP latency but can starve LOW under high-priority saturation."),
        ("Weighted Fair Queueing (WFQ): ", "Exact piecewise-linear Generalized Processor Sharing (GPS) virtual clock V(t) assigning finish tags F_c^k = max(F_c^(k-1), V(t)) + L_k / w_c with configurable weights (default 5:3:2). Guarantees proportional bandwidth and eliminates starvation."),
    ]
    for lead, body in bullets:
        p = doc.add_paragraph(style="List Bullet")
        r1 = p.add_run(lead)
        r1.bold = True
        p.add_run(body)

    add_heading_styled(doc, "4. Quantitative Benchmark Results", 1)
    df = pd.read_csv(RESULTS / "comparison_summary.csv")
    table = doc.add_table(rows=1, cols=8)
    table.style = "Light Grid Accent 1"
    headers = ["Scenario", "Scheduler", "Class", "Avg Wait (ms)", "P95 (ms)", "Drop (%)", "Throughput (kbps)", "Weighted J"]
    for i, h in enumerate(headers):
        table.rows[0].cells[i].text = h

    for _, row in df.iterrows():
        cells = table.add_row().cells
        cells[0].text = str(row["scenario"])
        cells[1].text = str(row["scheduler"])
        cells[2].text = str(row["traffic_class"])
        wait_str = "STARVED" if row["delivered"] == 0 and row["dropped"] > 5 else f"{row['avg_wait_ms']:.2f}"
        cells[3].text = wait_str
        cells[4].text = f"{row['p95_wait_ms']:.2f}"
        cells[5].text = f"{row['drop_rate_pct']:.1f}%"
        cells[6].text = f"{row['throughput_kbps']:.1f}"
        cells[7].text = f"{row['weighted_fairness']:.4f}"

    add_image_with_caption(
        doc,
        DIAG / "waiting_time_comparison.png",
        "Figure 2: Waiting time, P95 tail latency, and overload throughput across FIFO, Priority, and WFQ.",
    )
    add_image_with_caption(
        doc,
        DIAG / "load_sweep_analysis.png",
        "Figure 3: VoIP contention ramp (125% → 202% load) illustrating Priority starvation vs WFQ fairness = 1.000.",
    )
    add_image_with_caption(
        doc,
        DIAG / "queue_dynamics_timeline.png",
        "Figure 4: Core bottleneck router R3 per-class queue depth timeline under VoIP overload.",
    )

    add_heading_styled(doc, "5. Live Interactive 3D WebGL Dashboard Screenshots", 1)
    add_image_with_caption(doc, SHOTS / "01_live_3d_fifo.png", "Figure 5: Live 3D network running FIFO under Bulk Flood.")
    add_image_with_caption(doc, SHOTS / "02_live_3d_priority.png", "Figure 6: Live 3D network running Strict Priority (3 isolated lanes).")
    add_image_with_caption(doc, SHOTS / "03_live_3d_wfq_core.png", "Figure 7: Core Router R3 close-up running WFQ under VoIP overload.")
    add_image_with_caption(doc, SHOTS / "04_compare_modal.png", "Figure 8: Interactive 3-way comparison dashboard inside the web app.")

    out_path = DOCS / "SimPy_Scheduling_Report.docx"
    doc.save(out_path)
    return out_path


if __name__ == "__main__":
    p = build_docx()
    print(f"Exported Word report: {p}")
