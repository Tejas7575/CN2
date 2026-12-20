"""API and WebSocket integration tests for FastAPI simulation server."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.server.app import app


def test_http_endpoints_and_compare() -> None:
    with TestClient(app) as client:
        r_index = client.get("/")
        assert r_index.status_code == 200
        assert "SimPy NetSim" in r_index.text

        r_topo = client.get("/api/topology")
        assert r_topo.status_code == 200
        topo = r_topo.json()
        assert len(topo["nodes"]) == 10
        assert len(topo["links"]) == 9

        r_ctrl = client.post(
            "/api/control",
            json={
                "scheduler": "WFQ",
                "weights": {"HIGH": 6, "MEDIUM": 3, "LOW": 1},
                "bottleneck_bandwidth_mbps": 1.2,
            },
        )
        assert r_ctrl.status_code == 200
        ctrl_data = r_ctrl.json()
        assert ctrl_data["config"]["scheduler"] == "WFQ"
        assert ctrl_data["config"]["bottleneck_bandwidth_mbps"] == 1.2

        r_preset = client.post("/api/preset/bulk_flood")
        assert r_preset.status_code == 200
        assert r_preset.json()["config"]["arrival_rates"]["LOW"] == 115.0

        r_burst = client.post("/api/burst", json={"high": 4, "medium": 4, "low": 4})
        assert r_burst.status_code == 200
        assert r_burst.json()["burst_injected"] == 12

        r_pause = client.post("/api/pause")
        assert r_pause.status_code == 200
        assert r_pause.json()["running"] is False

        r_resume = client.post("/api/resume")
        assert r_resume.status_code == 200
        assert r_resume.json()["running"] is True

        r_reset = client.post("/api/reset")
        assert r_reset.status_code == 200
        assert r_reset.json()["sim_time"] == 0.0

        r_cmp = client.post("/api/compare", json={"duration_sec": 4.0})
        assert r_cmp.status_code == 200
        cmp_data = r_cmp.json()
        assert set(cmp_data["schedulers"].keys()) == {"FIFO", "PRIORITY", "WFQ"}


def test_websocket_live_stream_and_commands() -> None:
    with TestClient(app) as client:
        with client.websocket_connect("/ws/live") as ws:
            initial = ws.receive_json()
            assert "sim_time" in initial
            assert "routers" in initial
            assert "R3" in initial["routers"]

            ws.send_json(
                {
                    "action": "update_config",
                    "payload": {"scheduler": "PRIORITY"},
                }
            )
            updated = ws.receive_json()
            assert updated["config"]["scheduler"] == "PRIORITY"
