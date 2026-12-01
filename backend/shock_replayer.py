from datetime import datetime, timezone
from typing import Dict

from backend.schemas import HeadlineItem, TechnicalSnapshot


SHOCK_SCENARIOS: Dict[str, dict] = {
    "cpi_inflation_shock": {
        "name": "Surprise CPI Inflation Print (+40bps Core Beat)",
        "description": "High-conviction macro alignment. Low Shannon entropy across the 3-agent triad; C++ kernel approves Kelly-sized position with 1.5R auto-profit banking.",
        "symbol": "EUR/USD",
        "headline": HeadlineItem(
            headline="US Core CPI beats estimates by +40bps; Treasury yields spike as Fed rate-cut odds collapse",
            source="Historical Shock Replay (2024 CPI)",
            timestamp=datetime.now(timezone.utc).isoformat(),
            impact_score=0.94,
            category="macro",
        ),
        "technical": TechnicalSnapshot(
            symbol="EUR/USD",
            timeframe="1H",
            price=1.0840,
            atr_14=0.0044,
            rsi_14=46.5,
            ewma_vol_annual=0.135,
            liquidity_high=1.0890,
            liquidity_low=1.0760,
            spread_bps=1.4,
            returns_series=[-0.0012, -0.0018, 0.0004, -0.0021, -0.0014, 0.0005, -0.0019, -0.0023],
        ),
    },
    "crypto_flash_crash": {
        "name": "Crypto Flash Liquidity Cascade (Extreme Tail Risk)",
        "description": "Violent downside Poisson jump shock (-4.5% mean jump). C++ 10M-path Merton CVaR-99 exceeds account risk budget and triggers deterministic Circuit Breaker VETO.",
        "symbol": "BTC/USD",
        "headline": HeadlineItem(
            headline="BTC flash crash triggers $1.4B exchange liquidation cascade across perpetual futures books",
            source="Historical Shock Replay (Flash Cascade)",
            timestamp=datetime.now(timezone.utc).isoformat(),
            impact_score=0.99,
            category="crypto",
        ),
        "technical": TechnicalSnapshot(
            symbol="BTC/USD",
            timeframe="1H",
            price=88400.0,
            atr_14=1850.0,
            rsi_14=34.5,
            ewma_vol_annual=1.65,
            liquidity_high=94200.0,
            liquidity_low=85500.0,
            spread_bps=9.5,
            returns_series=[-0.015, -0.022, 0.008, -0.031, -0.019, -0.027, 0.004, -0.038],
        ),
    },
    "fed_emergency_cut": {
        "name": "2024 Yen Carry Unwind & Emergency Cut Rumors",
        "description": "High AI agent disagreement (Adversarial Auditor conflicts with Macro Catalyst), producing elevated Shannon Entropy + drawdown circuit breaker stress.",
        "symbol": "USD/JPY",
        "headline": HeadlineItem(
            headline="Global carry-trade unwind accelerates amid unconfirmed Fed emergency rate cut speculation",
            source="Historical Shock Replay (Aug 2024 Unwind)",
            timestamp=datetime.now(timezone.utc).isoformat(),
            impact_score=0.97,
            category="macro",
        ),
        "technical": TechnicalSnapshot(
            symbol="USD/JPY",
            timeframe="1H",
            price=144.80,
            atr_14=1.35,
            rsi_14=33.0,
            ewma_vol_annual=0.31,
            liquidity_high=147.90,
            liquidity_low=141.70,
            spread_bps=4.8,
            returns_series=[-0.008, -0.012, 0.006, -0.011, 0.004, -0.009, -0.014, 0.005],
        ),
    },
}
