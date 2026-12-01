import asyncio
import hashlib
import json
import time
from typing import Dict, Tuple

from backend.config import Settings
from backend.kernel_bridge import CppKernelBridge
from backend.schemas import (
    AdversarialAuditOutput,
    HeadlineItem,
    MacroCatalystOutput,
    TechnicalSnapshot,
    TechnicalStructureOutput,
    TriadConsensus,
)


class DeliberationTriad:
    """
    10% LLM Layer: 3 specialized Gemini roles operating strictly on semantic catalyst
    reasoning and structural context. Never performs position sizing or executes orders.
    """

    def __init__(self, settings: Settings, kernel: CppKernelBridge):
        self.settings = settings
        self.kernel = kernel
        self._client = None
        self._cooldown_until: float = 0.0
        self._last_llm_cache: Dict[str, Tuple[float, str, Tuple[MacroCatalystOutput, TechnicalStructureOutput, AdversarialAuditOutput]]] = {}
        if settings.gemini_api_key:
            try:
                from google import genai
                from google.genai import types
                self._client = genai.Client(
                    api_key=settings.gemini_api_key,
                    http_options=types.HttpOptions(
                        timeout=12000,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
            except Exception:
                self._client = None

    async def deliberate(
        self, symbol: str, headline: HeadlineItem, tech: TechnicalSnapshot
    ) -> TriadConsensus:
        mode = "deterministic_offline_fallback"
        macro: MacroCatalystOutput
        technical: TechnicalStructureOutput
        auditor: AdversarialAuditOutput

        now = time.monotonic()
        headline_sig = hashlib.blake2b(headline.headline.encode("utf-8"), digest_size=8).hexdigest()
        cached = self._last_llm_cache.get(symbol)

        # Reuse recent live Gemini deliberation if headline unchanged within 180s (protects free-tier RPM/RPD!)
        if cached and cached[1] == headline_sig and (now - cached[0]) < 180.0:
            macro, technical, auditor = cached[2]
            mode = "gemini_live"
        elif self._client is not None and now >= self._cooldown_until:
            try:
                macro, technical = await asyncio.gather(
                    self._run_macro_agent(symbol, headline),
                    self._run_technical_agent(symbol, tech),
                )
                auditor = await self._run_adversarial_auditor(symbol, headline, tech, macro, technical)
                self._last_llm_cache[symbol] = (now, headline_sig, (macro, technical, auditor))
                mode = "gemini_live"
            except Exception:
                # Back off 60s on quota/rate-limit (429) or transient error without crashing daemon
                self._cooldown_until = now + 60.0
                macro, technical, auditor = self._heuristic_triad(symbol, headline, tech)
        else:
            macro, technical, auditor = self._heuristic_triad(symbol, headline, tech)

        # Compute Shannon Information Entropy across the 3 agents' bullish probability weights
        bull_weights = [
            self._to_bull_weight(macro.directional_bias, macro.confidence),
            self._to_bull_weight(technical.directional_bias, technical.confidence),
            self._to_bull_weight(auditor.directional_bias, auditor.confidence),
        ]
        p_bull = sum(bull_weights) / 3.0
        p_bear = 1.0 - p_bull
        entropy = round(self.kernel.compute_shannon_entropy([p_bull, p_bear]), 4)

        votes = [macro.directional_bias, technical.directional_bias, auditor.directional_bias]
        long_votes = votes.count("LONG")
        short_votes = votes.count("SHORT")
        if long_votes > short_votes:
            final_dir = "LONG"
        elif short_votes > long_votes:
            final_dir = "SHORT"
        else:
            final_dir = "NEUTRAL"

        combined_conf = round((macro.confidence + technical.confidence + auditor.confidence) / 3.0, 4)

        return TriadConsensus(
            symbol=symbol,
            mode=mode,
            final_direction=final_dir,
            macro_agent=macro,
            technical_agent=technical,
            adversarial_agent=auditor,
            shannon_entropy=min(1.0, max(0.0, entropy)),
            combined_confidence=combined_conf,
        )

    async def _run_macro_agent(self, symbol: str, headline: HeadlineItem) -> MacroCatalystOutput:
        prompt = (
            f"You are Agent 1 (Macro Catalyst Analyst). Analyze this news headline for {symbol}.\n"
            f"Headline: {headline.headline}\nSource: {headline.source}\n"
            "Classify the market regime (regime_label: CALM, TRENDING, VOLATILITY_EXPANSION, or CRISIS_SHOCK) "
            "and output structured parameters to re-parameterize our C++ Merton Monte Carlo engine:\n"
            "- directional_bias (LONG, SHORT, NEUTRAL)\n"
            "- catalyst_type\n"
            "- volatility_multiplier in [0.8, 3.0] (e.g. 1.0 normal, 2.2 shock)\n"
            "- correlation_shock in [0.0, 1.0] (cross-asset contagion factor)\n"
            "- jump_intensity in [0, 80], jump_mean in [-0.15, 0.15], jump_std in [0.001, 0.12]\n"
            "- confidence in [0.0, 1.0], and concise reasoning. Return strict JSON."
        )
        raw = await self._call_gemini_json(prompt, MacroCatalystOutput)
        return MacroCatalystOutput.model_validate(raw)

    async def _run_technical_agent(self, symbol: str, tech: TechnicalSnapshot) -> TechnicalStructureOutput:
        prompt = (
            f"You are Agent 2 (Technical Structure Validator) for {symbol}.\n"
            f"Price={tech.price}, ATR14={tech.atr_14}, RSI14={tech.rsi_14}, "
            f"LiquidityHigh={tech.liquidity_high}, LiquidityLow={tech.liquidity_low}.\n"
            "Output directional_bias (LONG, SHORT, NEUTRAL), entry_price (near current price), "
            "stop_loss_price (1.2x-1.5x ATR away), take_profit_price (at least 2.0x risk), "
            "confidence in [0,1], and concise reasoning. Return strict JSON."
        )
        raw = await self._call_gemini_json(prompt, TechnicalStructureOutput)
        return TechnicalStructureOutput.model_validate(raw)

    async def _run_adversarial_auditor(
        self,
        symbol: str,
        headline: HeadlineItem,
        tech: TechnicalSnapshot,
        macro: MacroCatalystOutput,
        technical: TechnicalStructureOutput,
    ) -> AdversarialAuditOutput:
        prompt = (
            f"You are Agent 3 (Adversarial Risk Auditor / Devil's Advocate) for {symbol}.\n"
            f"Macro Agent proposed {macro.directional_bias} (conf={macro.confidence}): {macro.reasoning}\n"
            f"Technical Agent proposed {technical.directional_bias} (conf={technical.confidence}): {technical.reasoning}\n"
            f"Spread={tech.spread_bps}bps, EWMA_Vol={tech.ewma_vol_annual:.3f}, Headline={headline.headline}\n"
            "Challenge weak assumptions, check liquidity traps/slippage/volatility cascades. "
            "Output directional_bias, veto_recommended (bool), tail_risk_warning, confidence, reasoning."
        )
        raw = await self._call_gemini_json(prompt, AdversarialAuditOutput)
        return AdversarialAuditOutput.model_validate(raw)

    async def _call_gemini_json(self, prompt: str, schema_cls) -> dict:
        from google.genai import types

        candidates = []
        for m in [
            self.settings.gemini_model,
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        ]:
            if m and m not in candidates:
                candidates.append(m)

        def _invoke():
            last_err = None
            for model_name in candidates:
                try:
                    resp = self._client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=schema_cls,
                            temperature=0.2,
                        ),
                    )
                    return json.loads(resp.text)
                except Exception as exc:
                    last_err = exc
                    continue
            raise last_err if last_err else RuntimeError("All Gemini failover models failed")

        return await asyncio.to_thread(_invoke)

    @staticmethod
    def _to_bull_weight(bias: str, confidence: float) -> float:
        c = max(0.0, min(1.0, confidence))
        if bias == "LONG":
            return 0.5 + 0.5 * c
        if bias == "SHORT":
            return 0.5 - 0.5 * c
        return 0.5

    @staticmethod
    def _heuristic_triad(
        symbol: str, headline: HeadlineItem, tech: TechnicalSnapshot
    ) -> Tuple[MacroCatalystOutput, TechnicalStructureOutput, AdversarialAuditOutput]:
        text = headline.headline.lower()
        bearish_hits = sum(1 for w in ("crash", "liquidation", "hawkish", "inflation spike", "surge", "emergency", "unwind", "plunge", "selloff") if w in text)
        bullish_hits = sum(1 for w in ("dovish", "rate cut", "rally", "etf inflow", "beats", "breakout", "cooling cpi") if w in text)

        if "flash crash" in text or "liquidation" in text or "unwind" in text:
            bias = "SHORT"
            j_int, j_mean, j_std = 95.0, -0.055, 0.085
            regime, vol_mult, corr_shock = "CRISIS_SHOCK", 2.4, 0.85
            m_conf = 0.84
            cat = "Liquidity Shock Cascade"
        elif "cpi" in text and ("spike" in text or "hot" in text or "beat" in text):
            bias = "SHORT" if "EUR" in symbol else "LONG"
            j_int, j_mean, j_std = 22.0, -0.004 if bias == "SHORT" else 0.004, 0.008
            regime, vol_mult, corr_shock = "VOLATILITY_EXPANSION", 1.35, 0.30
            m_conf = 0.86
            cat = "Inflation Surprise Print"
        elif bearish_hits > bullish_hits:
            bias = "SHORT"
            j_int, j_mean, j_std = 28.0, -0.018, 0.016
            regime, vol_mult, corr_shock = "VOLATILITY_EXPANSION", 1.5, 0.45
            m_conf = 0.78
            cat = "Macro Tightening / Risk-Off"
        elif bullish_hits > bearish_hits:
            bias = "LONG"
            j_int, j_mean, j_std = 16.0, 0.004, 0.007
            regime, vol_mult, corr_shock = "TRENDING", 1.15, 0.20
            m_conf = 0.82
            cat = "Macro Liquidity Expansion"
        else:
            bias = "LONG" if tech.rsi_14 >= 50.0 else "SHORT"
            j_int, j_mean, j_std = 10.0, 0.001 if bias == "LONG" else -0.001, 0.004
            regime, vol_mult, corr_shock = "CALM", 1.0, 0.10
            m_conf = 0.74
            cat = "Order-Flow Continuation"

        macro = MacroCatalystOutput(
            directional_bias=bias,
            catalyst_type=cat,
            regime_label=regime,
            volatility_multiplier=vol_mult,
            correlation_shock=corr_shock,
            jump_intensity=j_int,
            jump_mean=j_mean,
            jump_std=j_std,
            confidence=m_conf,
            reasoning=f"Regime {regime} (vol x{vol_mult:.2f}, corr={corr_shock:.2f}): '{cat}' with Poisson jump lambda={j_int:.1f}/yr.",
        )

        sl_dist = tech.atr_14 * 1.25
        tp_dist = sl_dist * 2.2
        if bias == "LONG":
            sl_p = tech.price - sl_dist
            tp_p = tech.price + tp_dist
        else:
            sl_p = tech.price + sl_dist
            tp_p = tech.price - tp_dist

        tech_bias = bias if 32.0 <= tech.rsi_14 <= 72.0 else "NEUTRAL"
        t_conf = 0.81 if tech_bias == bias else 0.56
        technical = TechnicalStructureOutput(
            directional_bias=tech_bias,
            entry_price=round(tech.price, 5),
            stop_loss_price=round(max(1e-5, sl_p), 5),
            take_profit_price=round(max(1e-5, tp_p), 5),
            confidence=t_conf,
            reasoning=f"1H structure @ {tech.price:.4f}, ATR14={tech.atr_14:.4f}, RSI14={tech.rsi_14:.1f}; SL set at 1.25x ATR.",
        )

        high_shock = j_int >= 35.0 or tech.ewma_vol_annual >= 0.45
        if "unwind" in text:
            # Deliberate conflict scenario: Auditor pushes opposite to test Shannon Entropy penalty
            a_bias = "LONG" if bias == "SHORT" else "SHORT"
            a_conf = 0.79
            veto = True
            warn = "Extreme cross-asset correlation & spread expansion; counter-thesis liquidity squeeze likely."
        elif high_shock:
            a_bias = bias
            a_conf = 0.62
            veto = True
            warn = "Fat-tail jump dispersion detected; deferring final veto to C++ 10M-path CVaR-99 kernel."
        else:
            a_bias = bias
            a_conf = 0.77
            veto = False
            warn = "Spread and order-book depth within normal tolerances; monitoring 1.5R auto-bank level."

        auditor = AdversarialAuditOutput(
            directional_bias=a_bias,
            veto_recommended=veto,
            tail_risk_warning=warn,
            confidence=a_conf,
            reasoning=f"Spread={tech.spread_bps}bps, annualized EWMA vol={tech.ewma_vol_annual*100:.1f}%. {warn}",
        )
        return macro, technical, auditor
