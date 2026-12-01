import math
import os
import random
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agents.triad import DeliberationTriad
from backend.autonomous_daemon import AutonomousMarketDaemon, TelemetryConnectionManager
from backend.config import get_settings
from backend.kernel_bridge import CppKernelBridge
from backend.market_data import MarketDataClient, asset_pip_specs
from backend.paper_broker import PaperBrokerEngine
from backend.schemas import (
    EvaluateSignalRequest,
    PipelineExecutionResponse,
    ShockReplayRequest,
)
from backend.shock_replayer import SHOCK_SCENARIOS


settings = get_settings()
kernel = CppKernelBridge()
market_data = MarketDataClient(settings)
triad = DeliberationTriad(settings, kernel)
broker = PaperBrokerEngine(settings)
ws_manager = TelemetryConnectionManager()


async def _execute_pipeline(
    *,
    scenario_name: str,
    symbol: str,
    headline,
    tech,
    num_paths: int,
) -> PipelineExecutionResponse:
    consensus = await triad.deliberate(symbol, headline, tech)

    direction_int = 1 if consensus.final_direction == "LONG" else (-1 if consensus.final_direction == "SHORT" else 0)
    point_sz, pip_val = asset_pip_specs(symbol)

    def _to_bull_weight(bias: str, conf: float) -> float:
        if bias == "LONG":
            return 0.5 + 0.5 * conf
        if bias == "SHORT":
            return 0.5 - 0.5 * conf
        return 0.5

    bull_weights = [
        _to_bull_weight(consensus.macro_agent.directional_bias, consensus.macro_agent.confidence),
        _to_bull_weight(consensus.technical_agent.directional_bias, consensus.technical_agent.confidence),
        _to_bull_weight(consensus.adversarial_agent.directional_bias, consensus.adversarial_agent.confidence),
    ]
    agent_probs = [
        consensus.macro_agent.confidence,
        consensus.technical_agent.confidence,
        consensus.adversarial_agent.confidence,
    ]

    entry = consensus.technical_agent.entry_price
    sl = consensus.technical_agent.stop_loss_price
    tp = consensus.technical_agent.take_profit_price

    # Re-parameterize C++ Merton SDE using structured Gemini regime shift outputs
    effective_sigma = tech.ewma_vol_annual * consensus.macro_agent.volatility_multiplier * (
        1.0 + 0.35 * consensus.macro_agent.correlation_shock
    )

    verdict = kernel.evaluate_trade_gate(
        account_balance=broker.balance,
        realized_daily_pnl=broker.realized_daily_pnl,
        unrealized_daily_pnl=broker.unrealized_daily_pnl,
        daily_max_loss_pct=settings.daily_max_loss_pct,
        max_risk_per_trade_pct=settings.max_risk_per_trade_pct,
        max_cvar_99_limit_pct=settings.max_cvar_99_limit_pct,
        entry_price=entry,
        stop_loss_price=sl,
        take_profit_price=tp,
        pip_value_per_lot=pip_val,
        point_size=point_sz,
        direction=direction_int,
        agent_probs=agent_probs,
        agent_bull_weights=bull_weights,
        volatility_annual=effective_sigma,
        jump_intensity=consensus.macro_agent.jump_intensity,
        jump_mean=consensus.macro_agent.jump_mean,
        jump_std=consensus.macro_agent.jump_std,
        num_paths=num_paths,
    )

    pos = broker.record_verdict(
        symbol=symbol,
        scenario_name=scenario_name,
        direction=consensus.final_direction,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        verdict=verdict,
    )

    if pos is not None:
        await broker.forward_to_alpaca_paper(symbol, pos.direction, pos.initial_lots)

    resp = PipelineExecutionResponse(
        scenario_name=scenario_name,
        symbol=symbol,
        headline=headline,
        technical=tech,
        triad=consensus,
        verdict=verdict,
        position=pos,
        account_summary=broker.summary(),
    )
    daemon.last_execution = resp.model_dump()
    return resp


daemon = AutonomousMarketDaemon(
    settings=settings,
    kernel=kernel,
    market_data=market_data,
    triad=triad,
    broker=broker,
    ws_manager=ws_manager,
    pipeline_runner=_execute_pipeline,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    daemon.start()
    try:
        yield
    finally:
        await daemon.stop()


app = FastAPI(
    title="Aegis-Kernel API",
    description="90% Deterministic C++17 Risk & Stochastic Math Kernel / 10% Multi-Agent LLM Triad",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend"))
if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


class TickRequest(BaseModel):
    position_id: str
    new_price: float


class DaemonToggleRequest(BaseModel):
    enabled: bool


@app.get("/")
async def serve_cockpit():
    index_path = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    return {"status": "Aegis-Kernel API running", "docs": "/docs"}


@app.websocket("/ws/telemetry")
async def telemetry_websocket(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        await websocket.send_json(
            {
                "type": "init",
                "daemon": daemon.status(),
                "account_summary": broker.summary(),
                "last_execution": daemon.last_execution,
            }
        )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)


@app.get("/api/health")
async def health():
    return {
        "status": "online",
        "kernel_loaded": True,
        "kernel_lib": os.path.basename(kernel.lib_path),
        "rust_triage_loaded": market_data.triage._rust_lib is not None,
        "gemini_configured": bool(settings.gemini_api_key),
        "finnhub_configured": bool(settings.finnhub_api_key),
        "twelve_data_configured": bool(settings.twelve_data_api_key),
        "alpaca_configured": bool(settings.alpaca_api_key and settings.alpaca_secret_key),
        "daily_max_loss_pct": settings.daily_max_loss_pct,
        "default_mc_paths": settings.default_mc_paths,
        "daemon": daemon.status(),
        "last_execution": daemon.last_execution,
    }


@app.get("/api/daemon/status")
async def daemon_status():
    return daemon.status()


@app.post("/api/daemon/toggle")
async def toggle_daemon(req: DaemonToggleRequest):
    daemon.enabled = req.enabled
    await ws_manager.broadcast({"type": "daemon_status", "daemon": daemon.status()})
    return daemon.status()


@app.post("/api/daemon/cycle")
async def force_daemon_cycle():
    return await daemon.run_single_cycle()


@app.get("/api/market/candles")
async def get_market_candles(symbol: str = "EUR/USD", count: int = 80):
    bars, source = await market_data.fetch_candles(symbol, count=max(20, min(200, count)))
    tech = await market_data.fetch_technical_snapshot(symbol, kernel_bridge=kernel)
    return {"symbol": symbol.upper(), "source": source, "candles": bars, "technical": tech.model_dump()}


@app.get("/api/benchmark")
async def run_benchmark(num_paths: int = 10_000_000):
    clamped = max(100_000, min(50_000_000, num_paths))
    res = kernel.run_merton_mc(
        spot_price=1.0850,
        drift_annual=0.04,
        volatility_annual=0.14,
        horizon_years=4.0 / (252.0 * 24.0),
        jump_intensity=12.0,
        jump_mean=-0.002,
        jump_std=0.006,
        stop_loss_pct=0.0045,
        direction=1,
        num_paths=clamped,
    )
    return res.model_dump()


@app.get("/api/benchmark/race")
async def run_cpp_vs_python_race():
    """Live hardware race: 10M paths in C++17 vs 100K paths in pure Python."""
    cpp_res = kernel.run_merton_mc(
        spot_price=1.0850,
        drift_annual=0.04,
        volatility_annual=0.14,
        horizon_years=4.0 / (252.0 * 24.0),
        jump_intensity=12.0,
        jump_mean=-0.002,
        jump_std=0.006,
        stop_loss_pct=0.0045,
        direction=1,
        num_paths=10_000_000,
    )

    py_paths = 100_000
    t_horizon = 4.0 / (252.0 * 24.0)
    vol_sqrt_t = 0.14 * math.sqrt(t_horizon)
    drift_term = (0.04 - 0.5 * 0.14 * 0.14) * t_horizon
    jump_prob = 12.0 * t_horizon
    rng = random.Random(20261201)

    t0 = time.perf_counter()
    for _ in range(py_paths):
        z = rng.gauss(0.0, 1.0)
        lr = drift_term + vol_sqrt_t * z
        if rng.random() < jump_prob:
            lr += -0.002 + 0.006 * rng.gauss(0.0, 1.0)
        _ = math.exp(lr) - 1.0
    py_elapsed_sec = max(1e-9, time.perf_counter() - t0)
    py_pps = py_paths / py_elapsed_sec

    return {
        "cpp_paths": cpp_res.paths_executed,
        "cpp_elapsed_ms": cpp_res.elapsed_ms,
        "cpp_paths_per_second": cpp_res.paths_per_second,
        "python_paths": py_paths,
        "python_elapsed_ms": round(py_elapsed_sec * 1000.0, 2),
        "python_paths_per_second": round(py_pps, 2),
        "speedup_factor": round(cpp_res.paths_per_second / max(1.0, py_pps), 1),
    }


@app.get("/api/benchmark/determinism")
async def run_determinism_proof():
    """Executes seeded 1,000,000-path Merton simulation 3x and diffs results to prove zero drift."""
    runs = []
    for run_idx in range(1, 4):
        res = kernel.run_merton_mc(
            spot_price=1.0850,
            drift_annual=0.04,
            volatility_annual=0.14,
            horizon_years=4.0 / (252.0 * 24.0),
            jump_intensity=12.0,
            jump_mean=-0.002,
            jump_std=0.006,
            stop_loss_pct=0.0045,
            direction=1,
            num_paths=1_000_000,
            seed=20261201,
        )
        runs.append(
            {
                "run": run_idx,
                "var_99_pct": res.var_99_pct,
                "cvar_99_pct": res.cvar_99_pct,
                "stop_breach_prob": res.stop_breach_prob,
                "elapsed_ms": res.elapsed_ms,
            }
        )

    max_cvar_drift = max(abs(r["cvar_99_pct"] - runs[0]["cvar_99_pct"]) for r in runs)
    max_var_drift = max(abs(r["var_99_pct"] - runs[0]["var_99_pct"]) for r in runs)
    return {
        "deterministic": max_cvar_drift == 0.0 and max_var_drift == 0.0,
        "max_cvar_drift": max_cvar_drift,
        "max_var_drift": max_var_drift,
        "runs": runs,
    }


@app.get("/api/account")
async def get_account():
    return broker.summary()


@app.post("/api/account/reset")
async def reset_account():
    broker.reset()
    await ws_manager.broadcast({"type": "account_tick", "daemon": daemon.status(), "account_summary": broker.summary()})
    return broker.summary()


@app.post("/api/account/tick")
async def tick_position(req: TickRequest):
    pos = broker.simulate_price_tick(req.position_id, req.new_price)
    if not pos:
        raise HTTPException(status_code=404, detail="Open position not found")
    await ws_manager.broadcast({"type": "account_tick", "daemon": daemon.status(), "account_summary": broker.summary()})
    return {"position": pos.model_dump(), "account_summary": broker.summary()}


@app.get("/api/shocks")
async def list_shocks():
    return {
        "scenarios": [
            {
                "scenario_id": sid,
                "name": s["name"],
                "description": s["description"],
                "symbol": s["symbol"],
                "headline": s["headline"].headline,
            }
            for sid, s in SHOCK_SCENARIOS.items()
        ]
    }


@app.post("/api/shocks/replay", response_model=PipelineExecutionResponse)
async def replay_shock(req: ShockReplayRequest):
    scenario = SHOCK_SCENARIOS.get(req.scenario_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="Unknown shock scenario")

    if req.simulate_prior_loss_pct > 0.0:
        broker.inject_simulated_prior_loss(req.simulate_prior_loss_pct)

    symbol = scenario["symbol"]
    headline = scenario["headline"]
    tech = scenario["technical"]
    num_paths = req.num_paths or settings.default_mc_paths

    res = await _execute_pipeline(
        scenario_name=scenario["name"],
        symbol=symbol,
        headline=headline,
        tech=tech,
        num_paths=num_paths,
    )
    await ws_manager.broadcast({"type": "daemon_cycle", "daemon": daemon.status(), "execution": res.model_dump()})
    return res


@app.post("/api/evaluate", response_model=PipelineExecutionResponse)
async def evaluate_live_signal(req: EvaluateSignalRequest):
    symbol = req.symbol.upper().strip()
    headline = await market_data.fetch_top_headline(symbol, override_headline=req.headline)
    tech = await market_data.fetch_technical_snapshot(symbol, kernel_bridge=kernel)
    num_paths = req.num_paths or settings.default_mc_paths
    res = await _execute_pipeline(
        scenario_name=f"Live Signal ({symbol})",
        symbol=symbol,
        headline=headline,
        tech=tech,
        num_paths=num_paths,
    )
    await ws_manager.broadcast({"type": "daemon_cycle", "daemon": daemon.status(), "execution": res.model_dump()})
    return res
