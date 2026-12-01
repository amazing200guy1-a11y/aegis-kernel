import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agents.triad import DeliberationTriad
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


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


@app.get("/")
async def serve_cockpit():
    index_path = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    return {"status": "Aegis-Kernel API running", "docs": "/docs"}


@app.get("/api/health")
async def health():
    return {
        "status": "online",
        "kernel_loaded": True,
        "kernel_lib": os.path.basename(kernel.lib_path),
        "gemini_configured": bool(settings.gemini_api_key),
        "finnhub_configured": bool(settings.finnhub_api_key),
        "twelve_data_configured": bool(settings.twelve_data_api_key),
        "alpaca_configured": bool(settings.alpaca_api_key and settings.alpaca_secret_key),
        "daily_max_loss_pct": settings.daily_max_loss_pct,
        "default_mc_paths": settings.default_mc_paths,
    }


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
        num_paths=clamped,
    )
    return res.model_dump()


@app.get("/api/account")
async def get_account():
    return broker.summary()


@app.post("/api/account/reset")
async def reset_account():
    broker.reset()
    return broker.summary()


@app.post("/api/account/tick")
async def tick_position(req: TickRequest):
    pos = broker.simulate_price_tick(req.position_id, req.new_price)
    if not pos:
        raise HTTPException(status_code=404, detail="Open position not found")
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

    return await _execute_pipeline(
        scenario_name=scenario["name"],
        symbol=symbol,
        headline=headline,
        tech=tech,
        num_paths=num_paths,
    )


@app.post("/api/evaluate", response_model=PipelineExecutionResponse)
async def evaluate_live_signal(req: EvaluateSignalRequest):
    symbol = req.symbol.upper().strip()
    headline = await market_data.fetch_top_headline(symbol, override_headline=req.headline)
    tech = await market_data.fetch_technical_snapshot(symbol, kernel_bridge=kernel)
    num_paths = req.num_paths or settings.default_mc_paths
    return await _execute_pipeline(
        scenario_name=f"Live Signal ({symbol})",
        symbol=symbol,
        headline=headline,
        tech=tech,
        num_paths=num_paths,
    )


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
        volatility_annual=tech.ewma_vol_annual,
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

    return PipelineExecutionResponse(
        scenario_name=scenario_name,
        symbol=symbol,
        headline=headline,
        technical=tech,
        triad=consensus,
        verdict=verdict,
        position=pos,
        account_summary=broker.summary(),
    )
