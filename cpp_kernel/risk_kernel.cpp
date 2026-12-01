#define AEGIS_BUILD_DLL
#include "risk_kernel.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <thread>
#include <vector>

namespace {

constexpr double kPi = 3.14159265358979323846;
constexpr int kHistBins = 2048;
// Histogram maps portfolio/position return r in [-0.50, +0.50]
constexpr double kHistMinRet = -0.50;
constexpr double kHistMaxRet = 0.50;
constexpr double kHistSpan = kHistMaxRet - kHistMinRet;

inline uint64_t xorshift64star(uint64_t& state) noexcept {
    state ^= state >> 12;
    state ^= state << 25;
    state ^= state >> 27;
    return state * 0x2545F4914F6CDD1DULL;
}

// Fast uniform double in (0, 1) without division overhead
inline double fast_uniform(uint64_t& state) noexcept {
    // Take top 53 bits for IEEE-754 mantissa
    const uint64_t r = xorshift64star(state);
    return (static_cast<double>(r >> 11) + 0.5) * (1.0 / 9007199254740992.0);
}

// Fast rational normal approximation (Abramowitz & Stegun / Marsaglia-free, branchless)
// Combined with Irwin-Hall 6-uniform sum for extreme speed + zero trig latency inside 10M loop:
// Sum of 6 uniforms in [0,1] has mean 3.0, variance 6/12 = 0.5 -> (sum - 3.0) * sqrt(2) ~ N(0,1)
inline double fast_normal_z(uint64_t& state) noexcept {
    double s = 0.0;
    s += fast_uniform(state);
    s += fast_uniform(state);
    s += fast_uniform(state);
    s += fast_uniform(state);
    s += fast_uniform(state);
    s += fast_uniform(state);
    return (s - 3.0) * 1.4142135623730951;
}

inline void safe_copy_reason(char* dst, size_t dst_size, const char* msg) {
    if (!dst || dst_size == 0) return;
    std::snprintf(dst, dst_size, "%s", msg ? msg : "");
}

} // namespace

extern "C" {

AEGIS_API double aegis_compute_ewma_vol(
    const double* returns,
    int32_t length,
    double lambda_decay,
    double periods_per_year
) {
    if (!returns || length < 2) return 0.15;
    const double lam = std::clamp(lambda_decay, 0.50, 0.995);
    double var = returns[0] * returns[0];
    for (int32_t i = 1; i < length; ++i) {
        const double r = returns[i];
        var = lam * var + (1.0 - lam) * (r * r);
    }
    const double ann_factor = std::max(1.0, periods_per_year);
    return std::sqrt(std::max(1e-12, var) * ann_factor);
}

AEGIS_API double aegis_compute_shannon_entropy(
    const double* probs,
    int32_t length
) {
    if (!probs || length <= 0) return 0.0;
    double sum = 0.0;
    for (int32_t i = 0; i < length; ++i) {
        if (probs[i] > 0.0) sum += probs[i];
    }
    if (sum <= 1e-12) return 1.0;

    double entropy = 0.0;
    for (int32_t i = 0; i < length; ++i) {
        const double p = probs[i] / sum;
        if (p > 1e-12) {
            entropy -= p * std::log2(p);
        }
    }
    return entropy;
}

AEGIS_API double aegis_compute_fractional_kelly(
    double win_prob,
    double reward_risk_ratio,
    double kelly_fraction,
    double max_risk_pct
) {
    const double p = std::clamp(win_prob, 0.01, 0.99);
    const double q = 1.0 - p;
    const double b = std::max(0.1, reward_risk_ratio);
    const double raw_kelly = (p * b - q) / b;
    if (raw_kelly <= 0.0) return 0.0;
    const double frac = std::clamp(kelly_fraction, 0.05, 1.0) * raw_kelly * 100.0;
    return std::min(max_risk_pct, frac);
}

AEGIS_API double aegis_compute_lot_size(
    double account_balance,
    double risk_pct,
    double stop_loss_pips,
    double pip_value_per_lot
) {
    if (account_balance <= 0.0 || risk_pct <= 0.0 || stop_loss_pips <= 0.0 || pip_value_per_lot <= 0.0) {
        return 0.0;
    }
    const double risk_dollars = account_balance * (risk_pct / 100.0);
    const double raw_lots = risk_dollars / (stop_loss_pips * pip_value_per_lot);
    // Standard institutional micro-lot step 0.01
    return std::floor(raw_lots * 100.0) / 100.0;
}

AEGIS_API void aegis_run_merton_mc(
    const MertonParams* params,
    MertonResult* out_result
) {
    if (!params || !out_result) return;
    std::memset(out_result, 0, sizeof(MertonResult));

    const uint64_t total_paths = params->num_paths > 0 ? params->num_paths : 10000000ULL;
    const double s0 = std::max(1e-6, params->spot_price);
    const double sigma = std::clamp(params->volatility_annual, 0.001, 5.0);
    const double T = std::max(1e-6, params->horizon_years);
    const double mu = params->drift_annual;
    const double lam = std::max(0.0, params->jump_intensity);
    const double j_mean = params->jump_mean;
    const double j_std = std::max(0.0, params->jump_std);
    const double sl_pct = std::max(1e-5, params->stop_loss_pct);

    // Merton jump-diffusion compensator k = E[e^J - 1]
    const double jump_comp = std::exp(j_mean + 0.5 * j_std * j_std) - 1.0;
    const double drift_term = (mu - 0.5 * sigma * sigma - lam * jump_comp) * T;
    const double vol_sqrt_t = sigma * std::sqrt(T);
    const double jump_prob = std::clamp(lam * T, 0.0, 0.99);

    unsigned int hw_threads = std::thread::hardware_concurrency();
    if (hw_threads == 0) hw_threads = 4;
    if (total_paths < 50000ULL) hw_threads = 1;
    out_result->threads_used = static_cast<uint32_t>(hw_threads);

    struct ThreadAgg {
        std::array<uint64_t, kHistBins> counts{};
        std::array<double, kHistBins> ret_sums{};
        double sum_ret = 0.0;
        uint64_t stop_breaches = 0;
    };

    std::vector<ThreadAgg> aggs(hw_threads);
    std::vector<std::thread> workers;
    workers.reserve(hw_threads);

    const uint64_t base_seed = params->seed != 0 ? params->seed : 0x9E3779B97F4A7C15ULL;
    const uint64_t chunk = total_paths / hw_threads;
    const uint64_t rem = total_paths % hw_threads;

    const auto t_start = std::chrono::high_resolution_clock::now();

    for (unsigned int tid = 0; tid < hw_threads; ++tid) {
        const uint64_t my_paths = chunk + (tid < rem ? 1ULL : 0ULL);
        workers.emplace_back([&, tid, my_paths]() {
            ThreadAgg& agg = aggs[tid];
            uint64_t rng = base_seed ^ (static_cast<uint64_t>(tid + 1) * 0xBF58476D1CE4E5B9ULL);
            if (rng == 0) rng = 0x123456789ABCDEFULL;

            const double inv_span = static_cast<double>(kHistBins - 1) / kHistSpan;
            const int32_t dir = params->direction >= 0 ? 1 : -1;
            double local_sum_ret = 0.0;
            uint64_t local_breaches = 0;

            for (uint64_t i = 0; i < my_paths; ++i) {
                const double z = fast_normal_z(rng);
                double log_ret = drift_term + vol_sqrt_t * z;

                // Single-step Poisson jump check (Bernoulli/Poisson rare event for dt = T)
                if (jump_prob > 0.0 && fast_uniform(rng) < jump_prob) {
                    const double zj = fast_normal_z(rng);
                    log_ret += (j_mean + j_std * zj);
                }

                // Asset return and directional position return
                const double asset_ret = std::exp(log_ret) - 1.0;
                const double ret = (dir >= 0) ? asset_ret : -asset_ret;
                local_sum_ret += ret;

                if (ret <= -sl_pct) {
                    ++local_breaches;
                }

                int bin = static_cast<int>((ret - kHistMinRet) * inv_span);
                if (bin < 0) bin = 0;
                else if (bin >= kHistBins) bin = kHistBins - 1;

                agg.counts[bin] += 1ULL;
                agg.ret_sums[bin] += ret;
            }

            agg.sum_ret = local_sum_ret;
            agg.stop_breaches = local_breaches;
        });
    }

    for (auto& w : workers) {
        w.join();
    }

    const auto t_end = std::chrono::high_resolution_clock::now();
    const double elapsed_sec = std::chrono::duration<double>(t_end - t_start).count();

    std::array<uint64_t, kHistBins> global_counts{};
    std::array<double, kHistBins> global_ret_sums{};
    double total_ret_sum = 0.0;
    uint64_t total_breaches = 0;

    for (unsigned int tid = 0; tid < hw_threads; ++tid) {
        total_ret_sum += aggs[tid].sum_ret;
        total_breaches += aggs[tid].stop_breaches;
        for (int b = 0; b < kHistBins; ++b) {
            global_counts[b] += aggs[tid].counts[b];
            global_ret_sums[b] += aggs[tid].ret_sums[b];
        }
    }

    out_result->paths_executed = total_paths;
    out_result->elapsed_ms = elapsed_sec * 1000.0;
    out_result->paths_per_second = elapsed_sec > 1e-9 ? (static_cast<double>(total_paths) / elapsed_sec) : 0.0;
    out_result->expected_return_pct = (total_ret_sum / static_cast<double>(total_paths)) * 100.0;
    out_result->stop_breach_prob = static_cast<double>(total_breaches) / static_cast<double>(total_paths);

    // Extract percentiles (1%, 5%, 50%, 95%) & CVaR-99 directly from merged histogram
    const uint64_t target_p01 = std::max<uint64_t>(1ULL, total_paths / 100ULL);
    const uint64_t target_p05 = std::max<uint64_t>(1ULL, total_paths / 20ULL);
    const uint64_t target_p50 = total_paths / 2ULL;
    const uint64_t target_p95 = (total_paths * 95ULL) / 100ULL;

    uint64_t cum = 0;
    double ret_p01 = kHistMinRet;
    double ret_p05 = kHistMinRet;
    double ret_p50 = 0.0;
    double ret_p95 = kHistMaxRet;
    bool got_01 = false, got_05 = false, got_50 = false, got_95 = false;

    double worst_1pct_sum = 0.0;
    uint64_t worst_1pct_count = 0;
    const double bin_width = kHistSpan / static_cast<double>(kHistBins - 1);

    for (int b = 0; b < kHistBins; ++b) {
        const uint64_t cnt = global_counts[b];
        if (cnt == 0) continue;

        const double bin_ret = kHistMinRet + static_cast<double>(b) * bin_width;
        const double avg_bin_ret = global_ret_sums[b] / static_cast<double>(cnt);

        if (worst_1pct_count < target_p01) {
            const uint64_t take = std::min(cnt, target_p01 - worst_1pct_count);
            worst_1pct_sum += avg_bin_ret * static_cast<double>(take);
            worst_1pct_count += take;
        }

        cum += cnt;
        if (!got_01 && cum >= target_p01) { ret_p01 = avg_bin_ret; got_01 = true; }
        if (!got_05 && cum >= target_p05) { ret_p05 = avg_bin_ret; got_05 = true; }
        if (!got_50 && cum >= target_p50) { ret_p50 = avg_bin_ret; got_50 = true; }
        if (!got_95 && cum >= target_p95) { ret_p95 = avg_bin_ret; got_95 = true; }
        (void)bin_ret;
    }

    const double cvar_99_ret = worst_1pct_count > 0 ? (worst_1pct_sum / static_cast<double>(worst_1pct_count)) : ret_p01;

    out_result->var_95_pct = std::max(0.0, -ret_p05 * 100.0);
    out_result->var_99_pct = std::max(0.0, -ret_p01 * 100.0);
    out_result->cvar_99_pct = std::max(0.0, -cvar_99_ret * 100.0);
    out_result->p05_price = s0 * (1.0 + ret_p05);
    out_result->p50_price = s0 * (1.0 + ret_p50);
    out_result->p95_price = s0 * (1.0 + ret_p95);

    // Downsample 2048 bins into 32 display buckets centered around distribution
    const int stride = kHistBins / 32;
    for (int i = 0; i < 32; ++i) {
        uint64_t bucket_cnt = 0;
        for (int j = 0; j < stride; ++j) {
            bucket_cnt += global_counts[i * stride + j];
        }
        out_result->histogram_bins[i] = static_cast<double>(bucket_cnt) / static_cast<double>(total_paths);
    }
}

AEGIS_API void aegis_evaluate_trade_gate(
    const TradeGateInput* in_req,
    TradeGateVerdict* out_verdict
) {
    if (!in_req || !out_verdict) return;
    std::memset(out_verdict, 0, sizeof(TradeGateVerdict));

    const double balance = std::max(1.0, in_req->account_balance);
    const double net_daily_pnl = in_req->realized_daily_pnl + in_req->unrealized_daily_pnl;
    const double daily_dd_pct = net_daily_pnl < 0.0 ? (-net_daily_pnl / balance) * 100.0 : 0.0;
    out_verdict->daily_drawdown_pct = daily_dd_pct;

    // 1. Hard Daily Max-Loss Circuit Breaker
    if (daily_dd_pct >= in_req->daily_max_loss_pct) {
        out_verdict->approved = 0;
        out_verdict->circuit_breaker_tripped = 1;
        out_verdict->force_flatten_all = 1;
        safe_copy_reason(
            out_verdict->reason,
            sizeof(out_verdict->reason),
            "CIRCUIT BREAKER TRIPPED: Daily realized + unrealized drawdown reached max loss limit. All new trades rejected & positions force-flattened."
        );
        return;
    }

    // 1b. Require directional consensus (0 = NEUTRAL -> no trade)
    if (in_req->direction == 0) {
        out_verdict->approved = 0;
        safe_copy_reason(
            out_verdict->reason,
            sizeof(out_verdict->reason),
            "REJECTED (NEUTRAL CONSENSUS): 3-Agent Triad returned NEUTRAL / vetoed direction; no order placed."
        );
        return;
    }

    // 2. Validate stop-loss geometry & R:R
    const double sl_dist = std::abs(in_req->entry_price - in_req->stop_loss_price);
    const double tp_dist = std::abs(in_req->take_profit_price - in_req->entry_price);
    if (in_req->entry_price <= 0.0 || sl_dist <= 1e-8) {
        out_verdict->approved = 0;
        safe_copy_reason(out_verdict->reason, sizeof(out_verdict->reason), "REJECTED: Invalid entry or zero stop-loss distance.");
        return;
    }

    const double rr_ratio = tp_dist / sl_dist;
    const double sl_pct = sl_dist / in_req->entry_price;

    // 3. Shannon Entropy across the 3-Agent Triad
    // Evaluate bullish/bearish probability distribution across agents
    double p_bull = 0.0;
    double p_bear = 0.0;
    for (int i = 0; i < 3; ++i) {
        const double w = std::clamp(in_req->agent_bull_weights[i], 0.0, 1.0);
        p_bull += w;
        p_bear += (1.0 - w);
    }
    double consensus_dist[2] = { p_bull / 3.0, p_bear / 3.0 };
    const double entropy = aegis_compute_shannon_entropy(consensus_dist, 2);
    out_verdict->shannon_entropy = entropy;

    // Entropy in [0.0, 1.0] bits for binary direction consensus.
    // H > 0.92 indicates near 50/50 split conflict -> reject.
    // H > 0.65 indicates moderate conflict -> scale size down by 50%.
    double entropy_mult = 1.0;
    if (entropy > 0.92) {
        out_verdict->approved = 0;
        out_verdict->entropy_multiplier = 0.0;
        safe_copy_reason(
            out_verdict->reason,
            sizeof(out_verdict->reason),
            "REJECTED (ENTROPY VETO): High Shannon Entropy across 3-Agent Triad exceeds conflict threshold."
        );
        return;
    } else if (entropy > 0.65) {
        entropy_mult = 0.50;
    }
    out_verdict->entropy_multiplier = entropy_mult;

    // 4. Average triad confidence -> Fractional Kelly (c = 0.25)
    const double avg_conf = std::clamp(
        (in_req->agent_probs[0] + in_req->agent_probs[1] + in_req->agent_probs[2]) / 3.0,
        0.01,
        0.99
    );
    const double kelly_pct = aegis_compute_fractional_kelly(avg_conf, rr_ratio, 0.25, in_req->max_risk_per_trade_pct);
    out_verdict->kelly_fraction_pct = kelly_pct;

    const double effective_risk_pct = std::min(in_req->max_risk_per_trade_pct, kelly_pct) * entropy_mult;
    out_verdict->effective_risk_pct = effective_risk_pct;

    if (effective_risk_pct <= 0.05) {
        out_verdict->approved = 0;
        safe_copy_reason(
            out_verdict->reason,
            sizeof(out_verdict->reason),
            "REJECTED (KELLY <= 0): Negative or negligible mathematical expectancy from Fractional Kelly criterion."
        );
        return;
    }

    // 5. Execute 10,000,000+ path Merton Jump-Diffusion Monte Carlo Stress Test
    MertonParams mc_in{};
    mc_in.spot_price = in_req->entry_price;
    mc_in.drift_annual = (in_req->direction >= 0 ? 0.05 : -0.05);
    mc_in.volatility_annual = std::max(0.02, in_req->volatility_annual);
    mc_in.horizon_years = 4.0 / (252.0 * 24.0); // 4H structural horizon
    mc_in.jump_intensity = std::max(0.0, in_req->jump_intensity);
    mc_in.jump_mean = in_req->jump_mean;
    mc_in.jump_std = std::max(0.0, in_req->jump_std);
    mc_in.stop_loss_pct = sl_pct;
    mc_in.direction = in_req->direction >= 0 ? 1 : -1;
    mc_in.num_paths = in_req->num_paths > 0 ? in_req->num_paths : 10000000ULL;
    mc_in.seed = 0xAE615C0DEULL;

    aegis_run_merton_mc(&mc_in, &out_verdict->mc_result);

    // Scale asset-level CVaR_99 to account-equity tail impact via leverage ratio
    // Account Equity Loss Ratio = effective_risk_pct * (cvar_99_pct / sl_pct_100)
    const double sl_pct_100 = std::max(0.01, sl_pct * 100.0);
    const double account_cvar_99_pct = effective_risk_pct * (out_verdict->mc_result.cvar_99_pct / sl_pct_100);

    // Check tail-risk breach: expected shortfall exceeds account CVaR tolerance OR entire remaining daily budget OR extreme stop-out probability
    const double remaining_daily_budget = std::max(0.0, in_req->daily_max_loss_pct - daily_dd_pct);
    if (account_cvar_99_pct > in_req->max_cvar_99_limit_pct ||
        account_cvar_99_pct > remaining_daily_budget ||
        out_verdict->mc_result.stop_breach_prob > 0.42) {
        out_verdict->approved = 0;
        out_verdict->circuit_breaker_tripped = 1;
        std::snprintf(
            out_verdict->reason,
            sizeof(out_verdict->reason),
            "CIRCUIT BREAKER VETO: 10M-path Merton CVaR-99 tail risk (%.2f%%, breach prob %.1f%%) exceeds safety limit (%.2f%%).",
            account_cvar_99_pct,
            out_verdict->mc_result.stop_breach_prob * 100.0,
            in_req->max_cvar_99_limit_pct
        );
        return;
    }

    // 6. Deterministic Lot Size & 1.5R Auto-Profit Banking Levels
    const double point_sz = in_req->point_size > 0.0 ? in_req->point_size : 0.0001;
    const double stop_pips = sl_dist / point_sz;
    const double lots = aegis_compute_lot_size(balance, effective_risk_pct, stop_pips, in_req->pip_value_per_lot);

    if (lots < 0.01) {
        out_verdict->approved = 0;
        safe_copy_reason(
            out_verdict->reason,
            sizeof(out_verdict->reason),
            "REJECTED: Deterministic lot size < 0.01 minimum institutional lot after risk clamping."
        );
        return;
    }

    out_verdict->approved = 1;
    out_verdict->lot_size = lots;
    out_verdict->breakeven_sl_price = in_req->entry_price;
    out_verdict->trailing_distance = sl_dist * 0.75;
    out_verdict->tp1_auto_bank_price = in_req->direction >= 0
        ? (in_req->entry_price + 1.5 * sl_dist)
        : (in_req->entry_price - 1.5 * sl_dist);

    std::snprintf(
        out_verdict->reason,
        sizeof(out_verdict->reason),
        "APPROVED: %llu Merton paths @ %.1fM/sec | CVaR99=%.2f%% | Entropy=%.3f | Lots=%.2f | 1.5R Bank=%.5f",
        static_cast<unsigned long long>(out_verdict->mc_result.paths_executed),
        out_verdict->mc_result.paths_per_second / 1e6,
        account_cvar_99_pct,
        entropy,
        lots,
        out_verdict->tp1_auto_bank_price
    );
}

}
