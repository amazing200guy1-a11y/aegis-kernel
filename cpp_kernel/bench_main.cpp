#include "risk_kernel.hpp"
#include <iostream>
#include <iomanip>

int main() {
    std::cout << "=================================================================\n";
    std::cout << "  AEGIS-KERNEL: C++17 MERTON JUMP-DIFFUSION & RISK BENCHMARK\n";
    std::cout << "=================================================================\n";

    MertonParams params{};
    params.spot_price = 1.0850;
    params.drift_annual = 0.04;
    params.volatility_annual = 0.14;
    params.horizon_years = 4.0 / (252.0 * 24.0);
    params.jump_intensity = 12.0; // ~12 macro jumps/year
    params.jump_mean = -0.002;
    params.jump_std = 0.006;
    params.stop_loss_pct = 0.0045;
    params.direction = 1;
    params.num_paths = 10000000ULL;
    params.seed = 20261201ULL;

    MertonResult res{};
    aegis_run_merton_mc(&params, &res);

    std::cout << std::fixed << std::setprecision(2);
    std::cout << "  Paths Executed    : " << res.paths_executed << "\n";
    std::cout << "  Hardware Threads  : " << res.threads_used << "\n";
    std::cout << "  Elapsed Time      : " << res.elapsed_ms << " ms\n";
    std::cout << "  Throughput        : " << (res.paths_per_second / 1e6) << " Million paths/sec\n";
    std::cout << "  VaR (95%)         : " << res.var_95_pct << "%\n";
    std::cout << "  VaR (99%)         : " << res.var_99_pct << "%\n";
    std::cout << "  CVaR (99% ES)     : " << res.cvar_99_pct << "%\n";
    std::cout << "  Stop Breach Prob  : " << (res.stop_breach_prob * 100.0) << "%\n";
    std::cout << "=================================================================\n";
    return 0;
}
