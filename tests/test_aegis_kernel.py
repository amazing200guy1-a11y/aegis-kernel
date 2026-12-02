import math
import pytest
from fastapi.testclient import TestClient

from backend.kernel_bridge import CppKernelBridge
from backend.main import app, triad


@pytest.fixture(scope="module")
def kernel():
    return CppKernelBridge()


def test_cpp_merton_throughput_exceeds_10m_paths_per_sec(kernel):
    res = kernel.run_merton_mc(
        spot_price=1.0850,
        drift_annual=0.04,
        volatility_annual=0.14,
        horizon_years=4.0 / (252.0 * 24.0),
        jump_intensity=12.0,
        jump_mean=-0.002,
        jump_std=0.006,
        stop_loss_pct=0.0045,
        num_paths=10_000_000,
    )
    assert res.paths_executed == 10_000_000
    assert res.paths_per_second >= 10_000_000.0
    assert res.cvar_99_pct >= res.var_99_pct >= res.var_95_pct >= 0.0
    assert len(res.histogram_bins) == 32
    assert math.isclose(sum(res.histogram_bins), 1.0, rel_tol=1e-2)


def test_deterministic_lot_sizing_and_kelly(kernel):
    lots = kernel.compute_lot_size(
        account_balance=100_000.0,
        risk_pct=1.0,
        stop_loss_pips=50.0,
        pip_value_per_lot=10.0,
    )
    assert lots == 2.0

    kelly = kernel.compute_fractional_kelly(win_prob=0.65, reward_risk_ratio=2.0, kelly_fraction=0.25, max_risk_pct=1.0)
    assert 0.0 < kelly <= 1.0


def test_shannon_entropy_consensus_vs_conflict(kernel):
    h_aligned = kernel.compute_shannon_entropy([0.92, 0.08])
    h_conflict = kernel.compute_shannon_entropy([0.50, 0.50])
    assert h_aligned < 0.45
    assert math.isclose(h_conflict, 1.0, rel_tol=1e-3)


def test_daily_max_loss_circuit_breaker_vetoes_and_flattens(kernel):
    verdict = kernel.evaluate_trade_gate(
        account_balance=100_000.0,
        realized_daily_pnl=-2100.0,
        unrealized_daily_pnl=0.0,
        daily_max_loss_pct=2.0,
        max_risk_per_trade_pct=1.0,
        max_cvar_99_limit_pct=2.5,
        entry_price=1.0850,
        stop_loss_price=1.0800,
        take_profit_price=1.0950,
        pip_value_per_lot=10.0,
        point_size=0.0001,
        direction=1,
        agent_probs=[0.85, 0.85, 0.85],
        agent_bull_weights=[0.92, 0.92, 0.92],
        volatility_annual=0.14,
        jump_intensity=10.0,
        jump_mean=0.001,
        jump_std=0.005,
        num_paths=100_000,
    )
    assert verdict.approved is False
    assert verdict.circuit_breaker_tripped is True
    assert verdict.force_flatten_all is True


def test_end_to_end_fastapi_shocks_and_auto_banking(monkeypatch):
    monkeypatch.setattr(triad, "_client", None)
    client = TestClient(app)
    client.post("/api/account/reset")

    # 1. CPI shock should approve and open paper position with 1.5R target
    r1 = client.post("/api/shocks/replay", json={"scenario_id": "cpi_inflation_shock", "num_paths": 200000})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["verdict"]["approved"] is True
    assert d1["position"] is not None
    pos = d1["position"]

    # 2. Simulate 1.5R hit -> 50% auto-profit bank + breakeven SL shift
    r_tick = client.post("/api/account/tick", json={"position_id": pos["position_id"], "new_price": pos["tp1_auto_bank_price"]})
    assert r_tick.status_code == 200
    ticked = r_tick.json()["position"]
    assert ticked["tp1_banked"] is True
    assert ticked["stop_loss"] == ticked["entry_price"]
    assert ticked["open_lots"] < ticked["initial_lots"]

    # 3. Flash crash shock should trigger CVaR-99 circuit breaker veto
    r2 = client.post("/api/shocks/replay", json={"scenario_id": "crypto_flash_crash", "num_paths": 200000})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["verdict"]["approved"] is False
    assert d2["verdict"]["circuit_breaker_tripped"] is True

    # 4. Carry unwind conflict scenario should surface elevated Shannon Entropy
    r3 = client.post("/api/shocks/replay", json={"scenario_id": "fed_emergency_cut", "num_paths": 200000})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["verdict"]["shannon_entropy"] > 0.65

    # 5. Live evaluate endpoint
    r4 = client.post("/api/evaluate", json={"symbol": "EUR/USD", "headline": "ECB signals steady policy path", "num_paths": 200000})
    assert r4.status_code == 200
    assert r4.json()["verdict"]["monte_carlo"]["paths_executed"] == 200000


def test_quant_lab_determinism_race_candles_and_daemon(monkeypatch):
    monkeypatch.setattr(triad, "_client", None)
    with TestClient(app) as client:
        # 1. Determinism Proof (3x seeded runs, zero drift)
        det = client.get("/api/benchmark/determinism")
        assert det.status_code == 200
        det_json = det.json()
        assert det_json["deterministic"] is True
        assert det_json["max_cvar_drift"] == 0.0
        assert len(det_json["runs"]) == 3

        # 2. C++ vs Pure Python Hardware Race
        race = client.get("/api/benchmark/race")
        assert race.status_code == 200
        race_json = race.json()
        assert race_json["speedup_factor"] > 10.0

        # 3. Candlestick endpoint
        candles = client.get("/api/market/candles?symbol=EUR/USD&count=40")
        assert candles.status_code == 200
        assert len(candles.json()["candles"]) == 40

        # 4. Daemon status, force cycle & WebSocket stream
        st = client.get("/api/daemon/status")
        assert st.status_code == 200 and st.json()["enabled"] is True

        with client.websocket_connect("/ws/telemetry") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "init"
            cyc = client.post("/api/daemon/cycle")
            assert cyc.status_code == 200
            seen_types = []
            for _ in range(5):
                ws_msg = ws.receive_json()
                seen_types.append(ws_msg["type"])
                if ws_msg["type"] == "daemon_cycle":
                    break
            assert "daemon_cycle" in seen_types


def test_virtual_stealth_stop_loss_triggers_locally(monkeypatch):
    monkeypatch.setattr(triad, "_client", None)
    client = TestClient(app)
    client.post("/api/account/reset")

    r1 = client.post("/api/shocks/replay", json={"scenario_id": "cpi_inflation_shock", "num_paths": 200000})
    assert r1.status_code == 200
    pos = r1.json()["position"]
    assert pos["virtual_stop_loss"] is True
    assert pos["stop_mode"] == "STEALTH_LOCAL"

    r_sl = client.post("/api/account/tick", json={"position_id": pos["position_id"], "new_price": pos["stop_loss"]})
    assert r_sl.status_code == 200
    closed = r_sl.json()["position"]
    assert closed["status"] == "CLOSED"
    assert closed["open_lots"] == 0.0
    summary = client.get("/api/account/summary").json()
    statuses = [e["status"] for e in summary["audit_log"]]
    assert "STEALTH_SL_EXIT" in statuses
