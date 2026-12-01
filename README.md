# Aegis-Kernel

**Autonomous Multi-Agent Financial Decision Engine & C++17 Stochastic Risk Kernel**

Aegis-Kernel is a real-time, continuously running trading risk and execution workstation built specifically to solve the #1 failure mode of autonomous AI in finance: **unbounded risk and numerical hallucination**.

Instead of letting an LLM guess position sizes or fire unchecked orders, Aegis-Kernel pairs a **3-Agent LLM Deliberation Triad** (for reading breaking news and market structure) with a compiled, multi-threaded **C++17 Stochastic Risk Kernel** that stress-tests **10,000,000+ market shock paths in under 200 milliseconds** before any trade can execute.

---

## Why This Architecture Wins (Not "Vibe Trading")

Judges rightly dismiss projects that bolt an LLM onto a trading script to output unstructured guesses. **Aegis-Kernel** enforces a strict, typed boundary between semantic AI reasoning and deterministic C++ risk enforcement:

| Layer | Responsibility | Key Architectural Guarantee |
|:---|:---|:---|
| **1. Typed Regime Parameterization (Gemini 3.5)** | Translates live **Finnhub** breaking news + **Twelve Data** structure into a strict Pydantic v2 `MacroCatalystOutput` schema (`regime_label`, `volatility_multiplier`, `correlation_shock`, `jump_intensity`, `jump_mean`, `jump_std`). | **No Vibe Trading:** Gemini never computes lot sizes or places raw orders—it strictly outputs quantitative regime-shift parameters that dynamically re-parameterize the C++ Merton SDE ($\sigma_{\text{eff}} = \sigma_{\text{EWMA}} \cdot m_{\text{vol}} \cdot (1 + 0.35\,\rho_{\text{shock}})$). |
| **2. Multi-Agent Consensus & Entropy Gate** | **3-Agent Deliberation Triad** (Macro Catalyst + Technical Structure + Adversarial Devil's Advocate) debates every setup. Disagreement is quantified via **Shannon Entropy $H(X)$**. | Halves position size above `0.65` bits and vetoes execution above `0.92` bits. |
| **3. Independent C++17 Execution Circuit Breakers** | Compiled C++17 engine (`aegis_evaluate_trade_gate`) runs **10,000,000 Merton Jump-Diffusion paths** in ~160ms (`54M–68M paths/sec`), checking $\text{CVaR}_{99}$, Quarter-Kelly sizing, and the `2.0%` daily drawdown cap. | **Hallucination & Latency Proof:** Circuit breakers execute purely in C++ at the execution gate—completely independent of the LLM loop—so an AI hallucination or API spike can never bypass risk limits. |
| **4. Autonomous Daemon & 1.5R Profit Bank** | Continuously scans `EUR/USD`, `BTC/USD`, `XAU/USD`, `SPY` via WebSocket (`/ws/telemetry`), automatically banks 50% profit at `1.5R`, locks Stop-Loss to breakeven, and routes equities/crypto to **Alpaca Paper**. | Runs continuously out of the box without manual clicks. |

---

## Hardware & Throughput Context

- **Measured Throughput:** **`54.67M – 68.86M paths/sec`** (`10,000,000` Merton Jump-Diffusion paths executed in **`145–183 ms`**).
- **Hardware Target:** Measured on a standard **8-thread x86_64 consumer CPU** (no GPU/TPU required), compiled with `-O3` (`std::thread` parallel workers, thread-local `xorshift64*` PRNG, zero heap allocations inside the simulation hot loop, and L1/L2 cache-resident 2,048-bin histogram aggregation).
- **Deterministic Bridge:** Typed Pydantic v2 schemas map directly to C `ctypes.Structure` (`TradeGateInputC` / `TradeGateVerdictC`) with zero drift across 3x seeded verification runs (`0.000000` variance).

---

## System Architecture

```text
  [ Finnhub Live News ] + [ Twelve Data 1H OHLCV / ATR / RSI ]
                         │
                         ▼ (Rust FNV-1a / Sub-ms Noise Triage & Rate Guard)
  ┌──────────────────────────────────────────────────────────────────────┐
  │ AUTONOMOUS DAEMON & 3-AGENT DELIBERATION TRIAD (Gemini JSON Schema)  │
  │   1. Macro Catalyst Analyst     → Extracts directional jump thesis   │
  │   2. Technical Validator        → Maps Entry, Stop-Loss & 1.5R TP    │
  │   3. Adversarial Risk Auditor   → Challenges liquidity & spread traps│
  └──────────────────────┬───────────────────────────────────────────────┘
                         │ Typed Consensus + Shannon Entropy H(X)
                         ▼
  ┌──────────────────────────────────────────────────────────────────────┐
  │ COMPILED C++17 RISK KERNEL (50M+ Paths/Sec • Zero Heap Alloc Loop)   │
  │   • 10,000,000 Merton Jump-Diffusion stress paths (std::thread)      │
  │   • CVaR-99 (Expected Shortfall) tail-risk veto                      │
  │   • Fractional Kelly (c = 0.25) & exact institutional lot sizing     │
  │   • Hard 2.0% Daily Max-Loss Circuit Breaker & force-flatten         │
  └──────────────────────┬───────────────────────────────────────────────┘
                         │
           ┌─────────────┴─────────────┐
     [ APPROVED ]               [ VETOED / LOCKED ]
           │                           │
           ▼                           ▼
   Paper Broker / Alpaca       Blocked & Logged in Audit Stream
   (Auto-Bank 50% @ 1.5R)      (Reason pushed live via WebSocket)
```

---

## Quantitative Formulas Implemented in C++17

1. **Merton Jump-Diffusion SDE** *(models sudden macro shock gaps)*:
   $$dS_t = \mu S_t dt + \sigma S_t dW_t + J_t S_t dN_t$$
2. **Conditional Value-at-Risk ($\text{CVaR}_{99}$ / Expected Shortfall)** *(average loss in the worst 1% of 10M paths)*:
   $$\text{CVaR}_{0.99} = \mathbb{E}\left[ L \;\middle|\; L \ge \text{VaR}_{0.99} \right]$$
3. **Shannon Entropy of Multi-Agent Consensus** *(scales down or blocks trades when agents disagree)*:
   $$H(X) = - \sum_{i=1}^{n} P(x_i) \log_2 P(x_i)$$
4. **Quarter-Kelly Criterion & Exact Lot Sizing**:
   $$f^* = 0.25 \times \left( \frac{p \cdot b - q}{b} \right), \qquad \text{Lot Size} = \frac{\text{Account Balance} \times \text{Effective Risk \%}}{\text{Stop Loss Pips} \times \text{Pip Value}}$$
5. **RiskMetrics EWMA Volatility**:
   $$\sigma_t^2 = 0.94\,\sigma_{t-1}^2 + 0.06\,r_{t-1}^2$$

---

## 4-Screen Workstation & Verification Tools

1. **Command & Risk Gate**: Autonomous Market Daemon (`12s` live scan loop pushed over `/ws/telemetry`), 3-Agent Triad breakdown, Merton histogram, and **1-Click Historical Market Shock Replayer** (test CPI beats, Crypto Flash Crashes, Carry Unwinds, and 2.1% Drawdown Locks instantly).
2. **Market Chart**: Interactive 1H red/green OHLCV candlestick chart (`lightweight-charts`) displaying Entry, Stop-Loss, and 1.5R Auto-Bank price levels.
3. **Positions & Ledger**: Live paper account equity curve, open positions with 1.5R 50% auto-profit banking & breakeven lock, and immutable audit trail.
4. **Quant Math Lab**:
   - **C++17 vs Pure Python Hardware Race** — measures live paths/sec speedup directly on your CPU.
   - **Determinism Proof (3x Seeded Run)** — runs 1,000,000 paths 3 times consecutively and verifies `0.000000` floating-point drift.

---

## Quick Start (Zero-Setup Verification)

Works **out of the box** without paid API keys (uses real compiled C++17 + Historical Shock Replayer + built-in Paper Broker), and seamlessly switches to live **Gemini**, **Finnhub**, **Twelve Data**, and **Alpaca Paper** when keys are added to `.env`.

### Windows
```powershell
.\cpp_kernel\build.bat
pip install -r requirements.txt
python -m pytest -v tests/
python -m uvicorn backend.main:app --port 8000
```

### Linux / macOS
```bash
./cpp_kernel/build.sh
pip install -r requirements.txt
pytest -v tests/
uvicorn backend.main:app --port 8000
```

### Docker
```bash
docker compose up --build
```
Open **`http://127.0.0.1:8000`** in your browser.
