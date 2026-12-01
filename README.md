# Aegis-Kernel

**Autonomous Multi-Agent Financial Decision Engine & C++17 Stochastic Risk Kernel**

Aegis-Kernel is a real-time, continuously running trading risk and execution workstation built specifically to solve the #1 failure mode of autonomous AI in finance: **unbounded risk and numerical hallucination**.

Instead of letting an LLM guess position sizes or fire unchecked orders, Aegis-Kernel pairs a **3-Agent LLM Deliberation Triad** (for reading breaking news and market structure) with a compiled, multi-threaded **C++17 Stochastic Risk Kernel** that stress-tests **10,000,000+ market shock paths in under 200 milliseconds** before any trade can execute.

---

## Why This Architecture Wins

| Problem With Standard AI Agents | How Aegis-Kernel Solves It |
|:---|:---|
| LLMs hallucinate numbers and lot sizes | **C++17 Deterministic Sizing:** Exact position sizing and Fractional Kelly math run strictly in compiled C++, never inside an LLM prompt. |
| Single agents fall for clickbait or hype | **3-Agent Deliberation Triad:** Macro Catalyst Analyst + Technical Structure Validator + **Adversarial Risk Auditor (Devil's Advocate)** must reach consensus. Conflict is measured via **Shannon Entropy $H(X)$**. |
| One flash crash can wipe out an account | **10M-Path Merton Jump-Diffusion Gate:** Models sudden news jumps ($dN_t$) and blocks trades whenever $\text{CVaR}_{99}$ tail risk exceeds the account safety limit. |
| Humans miss moves or fail to take profit | **Autonomous Live Daemon + 1.5R Auto-Bank:** Scans `EUR/USD`, `BTC/USD`, `XAU/USD`, `SPY` continuously via WebSocket, automatically banks 50% profit at `1.5R`, shifts Stop-Loss to breakeven, and hard-locks the account at `2.0%` daily drawdown. |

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
