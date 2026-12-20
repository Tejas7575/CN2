(function () {
  const POLICY_DESCRIPTIONS = {
    FIFO: "Single shared router queue; packets transmit strictly in arrival order (head-of-line exposure).",
    PRIORITY:
      "Strict Non-Preemptive Priority: VoIP (High) always serves before Video & Bulk. Risk of Low-class starvation under heavy load.",
    WFQ: "Weighted Fair Queueing (GPS virtual clock): allocates link bandwidth proportionally to weights (w₁ : w₂ : w₃) with starvation protection.",
  };

  const ROUTER_TITLES = {
    R1: "R1 · Edge Ingress A",
    R2: "R2 · Edge Ingress B",
    R3: "R3 · Core Bottleneck",
    R4: "R4 · Egress Router",
  };

  const PACKET_SIZES = { HIGH: 400, MEDIUM: 800, LOW: 1400 };

  let ws = null;
  let selectedRouter = "R3";
  let latestFrame = null;
  let scene3d = null;
  let charts = null;
  let controlDebounce = null;

  async function init() {
    const topoRes = await fetch("/api/topology");
    const topology = await topoRes.json();

    scene3d = new window.NetworkScene3D(
      document.getElementById("three-container"),
      document.getElementById("labels-overlay"),
      (rid) => selectRouter(rid)
    );
    scene3d.buildTopology(topology);

    charts = new window.DashboardCharts();
    bindUI();
    connectWebSocket();
  }

  function connectWebSocket() {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${window.location.host}/ws/live`);

    ws.onmessage = (event) => {
      const frame = JSON.parse(event.data);
      latestFrame = frame;
      scene3d.ingestFrame(frame);
      updateDashboard(frame);
    };

    ws.onclose = () => {
      setTimeout(connectWebSocket, 1200);
    };
  }

  function sendControl(payload) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: "update_config", payload }));
    } else {
      fetch("/api/control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }
  }

  function selectRouter(rid) {
    selectedRouter = rid;
    scene3d.selectRouter(rid);
    document.querySelectorAll(".r-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.router === rid);
    });
    document.getElementById("insp-title").textContent = ROUTER_TITLES[rid] || rid;
    if (latestFrame) updateInspector(latestFrame);
  }

  function updateDashboard(frame) {
    const cfg = frame.config;
    const m = frame.metrics;
    const cls = m.classes;

    // Top telemetry strip
    const badge = document.getElementById("status-badge");
    badge.textContent = frame.running ? "● LIVE" : "❚❚ PAUSED";
    badge.className = "status-badge " + (frame.running ? "live" : "paused");
    document.getElementById("btn-play-pause").textContent = frame.running
      ? "⏸ Pause"
      : "▶ Resume";

    document.getElementById("tele-sim-time").textContent = `${frame.sim_time.toFixed(2)} s`;
    document.getElementById("tele-load").textContent = `${cfg.offered_mbps.toFixed(
      2
    )} / ${cfg.bottleneck_bandwidth_mbps.toFixed(2)} Mbps`;
    document.getElementById("tele-util").textContent = `${m.bottleneck_utilization_pct}%`;
    document.getElementById("tele-fairness").textContent = m.jains_fairness.toFixed(3);
    document.getElementById("tele-drops").textContent = `${m.total_dropped} (${m.overall_drop_pct}%)`;

    // Active scheduler state
    document.getElementById("active-policy-tag").textContent = cfg.scheduler;
    document.getElementById("sched-desc").textContent = POLICY_DESCRIPTIONS[cfg.scheduler];
    document.querySelectorAll(".sched-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.sched === cfg.scheduler);
    });
    document
      .getElementById("wfq-weights-card")
      .classList.toggle("dimmed", cfg.scheduler !== "WFQ");

    // Pattern & speed active buttons
    document.querySelectorAll(".seg-btn[data-pattern]").forEach((b) => {
      b.classList.toggle("active", b.dataset.pattern === cfg.traffic_pattern);
    });
    document.querySelectorAll(".speed-btn").forEach((b) => {
      b.classList.toggle(
        "active",
        Math.abs(parseFloat(b.dataset.speed) - frame.speed_multiplier) < 0.01
      );
    });

    // KPI Cards
    const setKpi = (key, cObj) => {
      const waitTxt =
        cObj.delivered === 0 && cObj.dropped > 5
          ? "STARVED"
          : `${cObj.avg_wait_ms.toFixed(1)} ms`;
      document.getElementById(`kpi-${key}-wait`).textContent = waitTxt;
      document.getElementById(`kpi-${key}-p95`).textContent = `${cObj.p95_wait_ms.toFixed(
        1
      )} ms`;
      document.getElementById(`kpi-${key}-kbps`).textContent = `${Math.round(
        cObj.throughput_kbps
      )} kbps`;
      document.getElementById(`kpi-${key}-drop`).textContent = `${cObj.drop_rate_pct.toFixed(
        1
      )}%`;
    };
    setKpi("high", cls.HIGH);
    setKpi("med", cls.MEDIUM);
    setKpi("low", cls.LOW);

    updateInspector(frame);
    charts.updateLiveHistory(frame.chart_history);
  }

  function updateInspector(frame) {
    const r = frame.routers?.[selectedRouter];
    if (!r) return;
    const cap = Math.max(1, r.per_class_capacity);
    const setBar = (name, val) => {
      document.getElementById(`qbar-${name}`).style.width = `${Math.min(
        100,
        (val / cap) * 100
      )}%`;
      document.getElementById(`qtxt-${name}`).textContent = `${val}/${cap}`;
    };
    setBar("high", r.depths.HIGH);
    setBar("med", r.depths.MEDIUM);
    setBar("low", r.depths.LOW);

    const dropTotal = r.dropped.HIGH + r.dropped.MEDIUM + r.dropped.LOW;
    document.getElementById("insp-total").textContent = `${r.total_queued}/${r.capacity}`;
    document.getElementById("insp-bw").textContent = `${r.bandwidth_mbps.toFixed(1)} Mbps`;
    document.getElementById("insp-vt").textContent = `${r.virtual_time.toFixed(1)}`;
    document.getElementById("insp-drops").textContent = `${dropTotal}`;
  }

  function syncSliderLabelsFromInputs() {
    const rh = parseFloat(document.getElementById("rate-high").value);
    const rm = parseFloat(document.getElementById("rate-med").value);
    const rl = parseFloat(document.getElementById("rate-low").value);
    document.getElementById("val-rate-high").textContent = `${rh} pkt/s · ${Math.round(
      (rh * PACKET_SIZES.HIGH * 8) / 1000
    )} kbps`;
    document.getElementById("val-rate-med").textContent = `${rm} pkt/s · ${Math.round(
      (rm * PACKET_SIZES.MEDIUM * 8) / 1000
    )} kbps`;
    document.getElementById("val-rate-low").textContent = `${rl} pkt/s · ${Math.round(
      (rl * PACKET_SIZES.LOW * 8) / 1000
    )} kbps`;

    const wh = parseFloat(document.getElementById("w-high").value);
    const wm = parseFloat(document.getElementById("w-med").value);
    const wl = parseFloat(document.getElementById("w-low").value);
    const wSum = wh + wm + wl;
    const pH = Math.round((wh / wSum) * 100);
    const pM = Math.round((wm / wSum) * 100);
    const pL = Math.max(0, 100 - pH - pM);

    document.getElementById("val-w-high").textContent = `${wh}`;
    document.getElementById("val-w-med").textContent = `${wm}`;
    document.getElementById("val-w-low").textContent = `${wl}`;
    document.getElementById("weight-share-summary").textContent = `${pH}% · ${pM}% · ${pL}%`;
    document.getElementById("wbar-high").style.width = `${pH}%`;
    document.getElementById("wbar-med").style.width = `${pM}%`;
    document.getElementById("wbar-low").style.width = `${pL}%`;

    document.getElementById("val-bw").textContent = `${parseFloat(
      document.getElementById("bw-slider").value
    ).toFixed(1)} Mbps`;
    document.getElementById("val-buf").textContent = `${
      document.getElementById("buf-slider").value
    } pkts`;
  }

  function applyInputsToSliders(cfg) {
    document.getElementById("rate-high").value = cfg.arrival_rates.HIGH;
    document.getElementById("rate-med").value = cfg.arrival_rates.MEDIUM;
    document.getElementById("rate-low").value = cfg.arrival_rates.LOW;
    document.getElementById("w-high").value = cfg.weights.HIGH;
    document.getElementById("w-med").value = cfg.weights.MEDIUM;
    document.getElementById("w-low").value = cfg.weights.LOW;
    document.getElementById("bw-slider").value = cfg.bottleneck_bandwidth_mbps;
    document.getElementById("buf-slider").value = cfg.buffer_capacity_packets;
    syncSliderLabelsFromInputs();
  }

  function pushAllSliderControls() {
    clearTimeout(controlDebounce);
    controlDebounce = setTimeout(() => {
      sendControl({
        arrival_rates: {
          HIGH: parseFloat(document.getElementById("rate-high").value),
          MEDIUM: parseFloat(document.getElementById("rate-med").value),
          LOW: parseFloat(document.getElementById("rate-low").value),
        },
        weights: {
          HIGH: parseFloat(document.getElementById("w-high").value),
          MEDIUM: parseFloat(document.getElementById("w-med").value),
          LOW: parseFloat(document.getElementById("w-low").value),
        },
        bottleneck_bandwidth_mbps: parseFloat(document.getElementById("bw-slider").value),
        buffer_capacity_packets: parseInt(document.getElementById("buf-slider").value, 10),
      });
    }, 60);
  }

  function bindUI() {
    syncSliderLabelsFromInputs();

    // Scheduler switcher
    document.querySelectorAll(".sched-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendControl({ scheduler: btn.dataset.sched });
      });
    });

    // Presets
    document.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        document
          .querySelectorAll(".preset-btn")
          .forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const res = await fetch(`/api/preset/${btn.dataset.preset}`, { method: "POST" });
        const frame = await res.json();
        applyInputsToSliders(frame.config);
      });
    });

    // Sliders
    ["rate-high", "rate-med", "rate-low", "w-high", "w-med", "w-low", "bw-slider", "buf-slider"].forEach(
      (id) => {
        document.getElementById(id).addEventListener("input", () => {
          syncSliderLabelsFromInputs();
          pushAllSliderControls();
        });
      }
    );

    // Pattern & Speed
    document.querySelectorAll(".seg-btn[data-pattern]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendControl({ traffic_pattern: btn.dataset.pattern });
      });
    });
    document.querySelectorAll(".speed-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        sendControl({ speed_multiplier: parseFloat(btn.dataset.speed) });
      });
    });

    // Topbar actions
    document.getElementById("btn-play-pause").addEventListener("click", () => {
      const action = latestFrame?.running ? "pause" : "resume";
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action }));
      }
    });
    document.getElementById("btn-reset").addEventListener("click", () => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action: "reset" }));
      }
    });
    document.getElementById("btn-burst").addEventListener("click", () => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ action: "burst" }));
      }
    });

    // Camera presets & router pills
    document.querySelectorAll(".cam-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".cam-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        scene3d.setCameraPreset(btn.dataset.cam);
      });
    });
    document.querySelectorAll(".r-pill").forEach((btn) => {
      btn.addEventListener("click", () => selectRouter(btn.dataset.router));
    });

    // 3-Way Comparison Modal
    const modal = document.getElementById("compare-modal");
    document.getElementById("btn-compare").addEventListener("click", openComparisonModal);
    document.getElementById("btn-close-compare").addEventListener("click", () => {
      modal.classList.add("hidden");
    });
    modal.querySelector(".modal-backdrop").addEventListener("click", () => {
      modal.classList.add("hidden");
    });
  }

  async function openComparisonModal() {
    const modal = document.getElementById("compare-modal");
    const loading = document.getElementById("compare-loading");
    const body = document.getElementById("compare-body");

    modal.classList.remove("hidden");
    loading.classList.remove("hidden");
    body.classList.add("hidden");

    const payload = {
      arrival_rates: {
        HIGH: parseFloat(document.getElementById("rate-high").value),
        MEDIUM: parseFloat(document.getElementById("rate-med").value),
        LOW: parseFloat(document.getElementById("rate-low").value),
      },
      weights: {
        HIGH: parseFloat(document.getElementById("w-high").value),
        MEDIUM: parseFloat(document.getElementById("w-med").value),
        LOW: parseFloat(document.getElementById("w-low").value),
      },
      bottleneck_bandwidth_mbps: parseFloat(document.getElementById("bw-slider").value),
      buffer_capacity_packets: parseInt(document.getElementById("buf-slider").value, 10),
      traffic_pattern: latestFrame?.config?.traffic_pattern || "POISSON",
      duration_sec: 15.0,
      seed: 42,
    };

    const res = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    loading.classList.add("hidden");
    body.classList.remove("hidden");

    document.getElementById("compare-subtitle").textContent =
      `Offered Load: ${data.config.offered_mbps} Mbps vs Bottleneck ${data.config.bottleneck_bandwidth_mbps} Mbps · WFQ Weights (${data.config.weights.HIGH}:${data.config.weights.MEDIUM}:${data.config.weights.LOW}) · 15s SimPy run`;

    charts.renderComparison(data);

    const tbody = document.getElementById("compare-table-body");
    tbody.innerHTML = "";
    for (const sched of ["FIFO", "PRIORITY", "WFQ"]) {
      const m = data.schedulers[sched].metrics;
      const c = m.classes;
      const lowWait =
        c.LOW.delivered === 0 && c.LOW.dropped > 5
          ? "STARVED"
          : `${c.LOW.avg_wait_ms.toFixed(2)} ms`;
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><strong>${sched}</strong></td>
        <td>${c.HIGH.avg_wait_ms.toFixed(2)} ms</td>
        <td>${c.MEDIUM.avg_wait_ms.toFixed(2)} ms</td>
        <td>${lowWait}</td>
        <td>${c.HIGH.drop_rate_pct.toFixed(1)}%</td>
        <td>${c.LOW.drop_rate_pct.toFixed(1)}%</td>
        <td>${Math.round(c.HIGH.throughput_kbps)} / ${Math.round(
        c.MEDIUM.throughput_kbps
      )} / ${Math.round(c.LOW.throughput_kbps)}</td>
        <td>${m.jains_fairness.toFixed(4)}</td>
        <td>${m.weighted_fairness.toFixed(4)}</td>
      `;
      tbody.appendChild(tr);
    }
  }

  window.addEventListener("DOMContentLoaded", init);
})();
