/* global Chart */

class DashboardCharts {
  constructor() {
    Chart.defaults.color = "#9bb2d6";
    Chart.defaults.font.family = '"Inter", "Segoe UI", sans-serif';
    Chart.defaults.font.size = 10;

    this.waitChart = this._makeLineChart("chart-wait", "ms");
    this.queueChart = this._makeLineChart("chart-queue", "pkts");
    this.tputChart = this._makeLineChart("chart-throughput", "kbps");

    this.cmpWaitChart = null;
    this.cmpP95Chart = null;
    this.cmpTputChart = null;
  }

  _makeLineChart(canvasId, unit) {
    const ctx = document.getElementById(canvasId).getContext("2d");
    return new Chart(ctx, {
      type: "line",
      data: {
        labels: [],
        datasets: [
          {
            label: "High (VoIP)",
            data: [],
            borderColor: "#00e5ff",
            backgroundColor: "rgba(0, 229, 255, 0.14)",
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.28,
          },
          {
            label: "Medium (Video)",
            data: [],
            borderColor: "#ffb703",
            backgroundColor: "rgba(255, 183, 3, 0.14)",
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.28,
          },
          {
            label: "Low (Bulk)",
            data: [],
            borderColor: "#a855f7",
            backgroundColor: "rgba(168, 85, 247, 0.14)",
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.28,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        plugins: {
          legend: {
            display: true,
            position: "top",
            labels: { boxWidth: 10, padding: 8 },
          },
        },
        scales: {
          x: {
            grid: { color: "rgba(148, 163, 184, 0.08)" },
            ticks: { maxTicksLimit: 6 },
          },
          y: {
            beginAtZero: true,
            grid: { color: "rgba(148, 163, 184, 0.1)" },
            title: { display: false, text: unit },
          },
        },
      },
    });
  }

  updateLiveHistory(history) {
    if (!Array.isArray(history) || history.length === 0) return;
    const labels = history.map((pt) => `${pt.t.toFixed(1)}s`);

    this.waitChart.data.labels = labels;
    this.waitChart.data.datasets[0].data = history.map((pt) => pt.wait.HIGH);
    this.waitChart.data.datasets[1].data = history.map((pt) => pt.wait.MEDIUM);
    this.waitChart.data.datasets[2].data = history.map((pt) => pt.wait.LOW);
    this.waitChart.update("none");

    this.queueChart.data.labels = labels;
    this.queueChart.data.datasets[0].data = history.map((pt) => pt.depths.HIGH);
    this.queueChart.data.datasets[1].data = history.map((pt) => pt.depths.MEDIUM);
    this.queueChart.data.datasets[2].data = history.map((pt) => pt.depths.LOW);
    this.queueChart.update("none");

    this.tputChart.data.labels = labels;
    this.tputChart.data.datasets[0].data = history.map((pt) => pt.kbps.HIGH);
    this.tputChart.data.datasets[1].data = history.map((pt) => pt.kbps.MEDIUM);
    this.tputChart.data.datasets[2].data = history.map((pt) => pt.kbps.LOW);
    this.tputChart.update("none");
  }

  renderComparison(data) {
    const schedNames = ["FIFO", "PRIORITY", "WFQ"];
    const scheds = data.schedulers;

    if (this.cmpWaitChart) this.cmpWaitChart.destroy();
    if (this.cmpP95Chart) this.cmpP95Chart.destroy();
    if (this.cmpTputChart) this.cmpTputChart.destroy();

    const makeClassDatasets = (metricKey) => [
      {
        label: "High (VoIP)",
        data: schedNames.map((s) => scheds[s].metrics.classes.HIGH[metricKey]),
        backgroundColor: "rgba(0, 229, 255, 0.85)",
      },
      {
        label: "Medium (Video)",
        data: schedNames.map((s) => scheds[s].metrics.classes.MEDIUM[metricKey]),
        backgroundColor: "rgba(255, 183, 3, 0.85)",
      },
      {
        label: "Low (Bulk)",
        data: schedNames.map((s) => scheds[s].metrics.classes.LOW[metricKey]),
        backgroundColor: "rgba(168, 85, 247, 0.85)",
      },
    ];

    const barOpts = (yTitle) => ({
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "top" } },
      scales: {
        x: { grid: { color: "rgba(148,163,184,0.08)" } },
        y: {
          beginAtZero: true,
          grid: { color: "rgba(148,163,184,0.1)" },
          title: { display: true, text: yTitle },
        },
      },
    });

    this.cmpWaitChart = new Chart(document.getElementById("cmp-wait-chart"), {
      type: "bar",
      data: { labels: schedNames, datasets: makeClassDatasets("avg_wait_ms") },
      options: barOpts("Mean Wait (ms)"),
    });

    this.cmpP95Chart = new Chart(document.getElementById("cmp-p95-chart"), {
      type: "bar",
      data: { labels: schedNames, datasets: makeClassDatasets("p95_wait_ms") },
      options: barOpts("95th Percentile Wait (ms)"),
    });

    this.cmpTputChart = new Chart(document.getElementById("cmp-tput-chart"), {
      type: "bar",
      data: { labels: schedNames, datasets: makeClassDatasets("throughput_kbps") },
      options: barOpts("Delivered Throughput (kbps)"),
    });
  }
}
window.DashboardCharts = DashboardCharts;
