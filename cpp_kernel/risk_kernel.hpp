#ifndef AEGIS_RISK_KERNEL_HPP
#define AEGIS_RISK_KERNEL_HPP

#include <cstdint>

#if defined(AEGIS_STATIC)
  #define AEGIS_API
#elif defined(_WIN32)
  #ifdef AEGIS_BUILD_DLL
    #define AEGIS_API __declspec(dllexport)
  #else
    #define AEGIS_API __declspec(dllimport)
  #endif
#else
  #define AEGIS_API __attribute__((visibility("default")))
#endif

extern "C" {

    struct MertonParams {
        double spot_price;           // Current asset price S_0
        double drift_annual;         // Expected annual drift mu
        double volatility_annual;    // Annualized EWMA volatility sigma
        double horizon_years;        // Time horizon T in years (e.g. 4h / 252*24)
        double jump_intensity;       // Poisson jump rate lambda (jumps/year)
        double jump_mean;            // Mean log-jump size mu_J
        double jump_std;             // Std dev of log-jump sigma_J
        double stop_loss_pct;        // Stop-loss distance as fraction of entry
        int32_t direction;           // +1 LONG, -1 SHORT
        uint64_t num_paths;          // Simulation count (default 10,000,000)
        uint64_t seed;               // Base PRNG seed
    };

    struct MertonResult {
        uint64_t paths_executed;
        double elapsed_ms;
        double paths_per_second;
        double expected_return_pct;
        double var_95_pct;           // 95% Value-at-Risk (% loss)
        double var_99_pct;           // 99% Value-at-Risk (% loss)
        double cvar_99_pct;          // 99% Conditional VaR / Expected Shortfall (% loss)
        double stop_breach_prob;     // Probability of hitting stop-loss under jump-diffusion
        double p05_price;
        double p50_price;
        double p95_price;
        uint32_t threads_used;
        double histogram_bins[32];   // Normalized loss/return density for UI fan chart
    };

    struct TradeGateInput {
        double account_balance;
        double realized_daily_pnl;
        double unrealized_daily_pnl;
        double daily_max_loss_pct;      // e.g. 2.0 (%)
        double max_risk_per_trade_pct;  // e.g. 1.0 (%)
        double max_cvar_99_limit_pct;   // e.g. 2.5 (%) account equity tail limit
        double entry_price;
        double stop_loss_price;
        double take_profit_price;
        double pip_value_per_lot;       // Dollar value per unit move per 1.0 lot
        double point_size;              // e.g. 0.0001 for FX, 1.0 for Indices/Crypto
        int32_t direction;              // +1 LONG, -1 SHORT
        double agent_probs[3];          // Directional confidence [Macro, Tech, Auditor]
        double agent_bull_weights[3];   // Normalized consensus weights for entropy
        double volatility_annual;       // EWMA annualized sigma
        double jump_intensity;          // Catalyst jump intensity
        double jump_mean;               // Signed jump bias
        double jump_std;                // Jump dispersion
        uint64_t num_paths;             // Default 10,000,000
    };

    struct TradeGateVerdict {
        int32_t approved;               // 1 = APPROVED, 0 = REJECTED
        int32_t circuit_breaker_tripped;// 1 = Daily max loss breached, 0 = OK
        int32_t force_flatten_all;      // 1 = Force close existing positions
        double lot_size;                // Deterministic final lot size
        double kelly_fraction_pct;      // Fractional Kelly suggested risk %
        double shannon_entropy;         // H(X) disagreement across 3 agents
        double entropy_multiplier;      // Risk scaling factor [0.0, 1.0]
        double effective_risk_pct;      // Final risk % after Kelly & entropy clamping
        double tp1_auto_bank_price;     // 1.5R 50% auto-profit bank target
        double breakeven_sl_price;      // Entry price for SL lock at 1.5R
        double trailing_distance;       // Trailing stop distance
        double daily_drawdown_pct;      // Current realized + unrealized daily loss %
        MertonResult mc_result;         // Full 10M-path Monte Carlo telemetry
        char reason[256];               // Deterministic audit explanation
    };

    AEGIS_API double aegis_compute_ewma_vol(
        const double* returns,
        int32_t length,
        double lambda_decay,
        double periods_per_year
    );

    AEGIS_API double aegis_compute_shannon_entropy(
        const double* probs,
        int32_t length
    );

    AEGIS_API double aegis_compute_fractional_kelly(
        double win_prob,
        double reward_risk_ratio,
        double kelly_fraction,
        double max_risk_pct
    );

    AEGIS_API double aegis_compute_lot_size(
        double account_balance,
        double risk_pct,
        double stop_loss_pips,
        double pip_value_per_lot
    );

    AEGIS_API void aegis_run_merton_mc(
        const MertonParams* params,
        MertonResult* out_result
    );

    AEGIS_API void aegis_evaluate_trade_gate(
        const TradeGateInput* in_req,
        TradeGateVerdict* out_verdict
    );

}

#endif // AEGIS_RISK_KERNEL_HPP
