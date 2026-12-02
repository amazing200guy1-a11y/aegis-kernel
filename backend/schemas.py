from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class HeadlineItem(BaseModel):
    headline: str
    source: str = "Finnhub"
    timestamp: str
    impact_score: float = Field(default=0.5, ge=0.0, le=1.0)
    category: str = "macro"


class TechnicalSnapshot(BaseModel):
    symbol: str
    timeframe: str = "1H"
    price: float = Field(..., gt=0.0)
    atr_14: float = Field(..., gt=0.0)
    rsi_14: float = Field(..., ge=0.0, le=100.0)
    ewma_vol_annual: float = Field(..., gt=0.0)
    liquidity_high: float = Field(..., gt=0.0)
    liquidity_low: float = Field(..., gt=0.0)
    spread_bps: float = Field(default=1.2, ge=0.0)
    returns_series: List[float] = Field(default_factory=list)


class MacroCatalystOutput(BaseModel):
    directional_bias: Literal["LONG", "SHORT", "NEUTRAL"]
    catalyst_type: str
    regime_label: Literal["CALM", "TRENDING", "VOLATILITY_EXPANSION", "CRISIS_SHOCK"] = "TRENDING"
    volatility_multiplier: float = Field(default=1.0, ge=0.5, le=3.5)
    correlation_shock: float = Field(default=0.1, ge=0.0, le=1.0)
    jump_intensity: float = Field(..., ge=0.0, le=100.0)
    jump_mean: float = Field(..., ge=-0.25, le=0.25)
    jump_std: float = Field(..., ge=0.0, le=0.25)
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str


class TechnicalStructureOutput(BaseModel):
    directional_bias: Literal["LONG", "SHORT", "NEUTRAL"]
    entry_price: float = Field(..., ge=0.00001)
    stop_loss_price: float = Field(..., ge=0.00001)
    take_profit_price: float = Field(..., ge=0.00001)
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str


class AdversarialAuditOutput(BaseModel):
    directional_bias: Literal["LONG", "SHORT", "NEUTRAL"]
    veto_recommended: bool = False
    tail_risk_warning: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str


class TriadConsensus(BaseModel):
    symbol: str
    mode: Literal["gemini_live", "deterministic_offline_fallback"]
    final_direction: Literal["LONG", "SHORT", "NEUTRAL"]
    macro_agent: MacroCatalystOutput
    technical_agent: TechnicalStructureOutput
    adversarial_agent: AdversarialAuditOutput
    shannon_entropy: float = Field(..., ge=0.0, le=1.0)
    combined_confidence: float = Field(..., ge=0.0, le=1.0)


class MonteCarloTelemetry(BaseModel):
    paths_executed: int
    elapsed_ms: float
    paths_per_second: float
    expected_return_pct: float
    var_95_pct: float
    var_99_pct: float
    cvar_99_pct: float
    stop_breach_prob: float
    p05_price: float
    p50_price: float
    p95_price: float
    threads_used: int
    histogram_bins: List[float]


class KernelRiskVerdict(BaseModel):
    approved: bool
    circuit_breaker_tripped: bool
    force_flatten_all: bool
    lot_size: float
    kelly_fraction_pct: float
    shannon_entropy: float
    entropy_multiplier: float
    effective_risk_pct: float
    tp1_auto_bank_price: float
    breakeven_sl_price: float
    trailing_distance: float
    daily_drawdown_pct: float
    reason: str
    monte_carlo: MonteCarloTelemetry


class PaperPosition(BaseModel):
    position_id: str
    symbol: str
    direction: Literal["LONG", "SHORT"]
    initial_lots: float
    open_lots: float
    entry_price: float
    current_price: float
    stop_loss: float
    virtual_stop_loss: bool = True
    stop_mode: str = "STEALTH_LOCAL"
    take_profit: float
    tp1_auto_bank_price: float
    tp1_banked: bool = False
    trailing_distance: float
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0
    status: Literal["OPEN", "CLOSED", "FLATTENED"] = "OPEN"
    opened_at: str


class AuditEvent(BaseModel):
    event_id: str
    timestamp: str
    symbol: str
    scenario_name: str
    status: Literal["APPROVED", "REJECTED", "CIRCUIT_BREAKER", "AUTO_BANKED", "FLATTENED", "STEALTH_SL_EXIT"]
    direction: str
    lot_size: float
    cvar_99_pct: float
    shannon_entropy: float
    paths_per_second: float
    reason: str


class EvaluateSignalRequest(BaseModel):
    symbol: str = "EUR/USD"
    headline: Optional[str] = None
    num_paths: Optional[int] = Field(default=None, ge=10000, le=50000000)


class ShockReplayRequest(BaseModel):
    scenario_id: Literal["fed_emergency_cut", "crypto_flash_crash", "cpi_inflation_shock"]
    num_paths: Optional[int] = Field(default=None, ge=10000, le=50000000)
    simulate_prior_loss_pct: float = Field(default=0.0, ge=0.0, le=5.0)


class PipelineExecutionResponse(BaseModel):
    scenario_name: str
    symbol: str
    headline: HeadlineItem
    technical: TechnicalSnapshot
    triad: TriadConsensus
    verdict: KernelRiskVerdict
    position: Optional[PaperPosition] = None
    account_summary: dict
