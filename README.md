# Aegis-Kernel

> **90% Deterministic C++17 Quantitative Risk & Stochastic Math Kernel / 10% Multi-Agent LLM Catalyst Triad**

**Aegis-Kernel** solves the single biggest failure mode of autonomous financial AI agents: **numerical hallucination and unbounded tail risk**. Instead of letting an LLM calculate position sizes, predict drawdown limits, or execute raw orders, Aegis-Kernel isolates the LLM strictly to semantic catalyst reasoning while a compiled, zero-allocation **C++17 Risk Kernel** holds absolute mathematical veto power at **10,000,000+ Monte Carlo paths per second**.

---

## System Architecture

```text
  [ Finnhub News ] + [ Twelve Data OHLCV/ATR/RSI ]
                         │
                         ▼ (Sub-ms Noise Filter & Token-Bucket Guard)
  ┌─────────────────────────────────────────────────────────────────────┐
  │ 10% LLM LAYER: 3-AGENT DELIBERATION TRIAD (Gemini Structured JSON)  │
  │   1. Macro Catalyst Analyst     → Extracts directional jump bias     │
  │   2. Technical Validator        → Maps 1H ATR/RSI & liquidity zones │
  │   3. Adversarial Risk Auditor   → Devil's advocate tail-risk check  │
  └──────────────────────┬──────────────────────────────────────────────┘
                         │ Structured Pydantic v2 Consensus
                         ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ 90% DETERMINISTIC C++17 KERNEL (Zero-Allocation Multi-Threaded CPU) │
  │   • 10,000,000+ Merton Jump-Diffusion paths/sec (std::chrono)       │
  │   • Shannon Entropy H(X) conflict scaling across Triad agents       │
  │   • Fractional Kelly (c = 0.25) + Exact Institutional Lot Sizing    │
  │   • CVaR-99 (Expected Shortfall) Tail-Risk Veto                     │
  │   • Hard 2.0% Daily Max-Loss Circuit Breaker + 1.5R Auto-Bank       │
  └──────────────────────┬──────────────────────────────────────────────┘
                         │
           ┌─────────────┴─────────────┐
     [ APPROVED ]               [ VETOED / LOCKED ]
           │                           │
           ▼                           ▼
   Paper Broker / Alpaca       Blocked & Logged in Audit Stream
```

---

## Mathematical Specification

### 1. Merton Jump-Diffusion SDE (10M+ Paths/Sec C++ Kernel)
Breaking macro catalysts trigger discontinuous price jumps beyond continuous Brownian motion:
$$dS_t = \mu S_t dt + \sigma S_t dW_t + J_t S_t dN_t$$
where $W_t$ is standard Brownian motion, $N_t$ is a Poisson jump process with intensity $\lambda$, and $J_t$ is the log-normal jump shock parameterized by Agent 1.

### 2. Conditional Value-at-Risk ($\text{CVaR}_{99}$ / Expected Shortfall)
Evaluated across all 10,000,000 simulated paths using a lock-free, L1/L2-cache-resident histogram (zero heap allocations inside the hot loop):
$$\text{CVaR}_{0.99} = \mathbb{E}\left[ L \;\middle|\; L \ge \text{VaR}_{0.99} \right]$$

### 3. Shannon Entropy of Multi-Agent Consensus
Measures epistemic conflict across the 3-agent triad:
$$H(X) = - \sum_{i=1}^{n} P(x_i) \log_2 P(x_i)$$
High entropy ($H > 0.65$ bits) halves exposure; extreme conflict ($H > 0.92$ bits) automatically vetoes execution.

### 4. Fractional Kelly Criterion & Exact Lot Sizing
$$f^* = c \times \left( \frac{p \cdot b - q}{b} \right), \quad c = 0.25$$
$$\text{Lot Size} = \frac{\text{Account Balance} \times \text{Effective Risk \%}}{\text{Stop Loss Pips} \times \text{Pip Value}}$$

### 5. RiskMetrics EWMA Volatility
$$\sigma_t^2 = \lambda \sigma_{t-1}^2 + (1 - \lambda) r_{t-1}^2, \quad \lambda = 0.94$$

---

### 4-Screen Sculpted Titanium Workstation
1. **Command & Risk Gate**: Autonomous Market Daemon (`12s` live universe scan loop over WebSocket `/ws/telemetry`), 3-Agent Deliberation Triad, Shannon Entropy gauge, Merton distribution histogram, and 1-Click Historical Market Shock Replayer.
2. **Market Chart**: Interactive 1H OHLCV candlestick chart (`lightweight-charts`) with Entry, Stop-Loss, and 1.5R Auto-Bank price levels drawn directly on the chart.
3. **Positions & Ledger**: Live paper account equity trajectory, 1.5R 50% auto-profit banking, breakeven SL shift, and immutable Risk Gate Audit Trail.
4. **Quant Math Lab**: Live **C++17 vs Pure Python Hardware Speed Race** and **3x Seeded Determinism Proof** verifying zero floating-point drift across 1,000,000-path simulations.

---

## Quick Start (1-Command Verification)

### Linux / macOS
```bash
./cpp_kernel/build.sh
pip install -r requirements.txt
pytest -v
uvicorn backend.main:app --reload
```

### Windows
```powershell
.\cpp_kernel\build.bat
pip install -r requirements.txt
python -m pytest -v
python -m uvicorn backend.main:app --reload
```

### Docker
```bash
docker compose up --build
```
Open `http://127.0.0.1:8000` to access the live **Dark Titanium Telemetry Cockpit** and click any **1-Click Historical Market Shock Replayer** button.
