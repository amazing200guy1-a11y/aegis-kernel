import ctypes
import os
import platform
from typing import List, Optional

from backend.schemas import KernelRiskVerdict, MonteCarloTelemetry


class MertonParamsC(ctypes.Structure):
    _fields_ = [
        ("spot_price", ctypes.c_double),
        ("drift_annual", ctypes.c_double),
        ("volatility_annual", ctypes.c_double),
        ("horizon_years", ctypes.c_double),
        ("jump_intensity", ctypes.c_double),
        ("jump_mean", ctypes.c_double),
        ("jump_std", ctypes.c_double),
        ("stop_loss_pct", ctypes.c_double),
        ("direction", ctypes.c_int32),
        ("num_paths", ctypes.c_uint64),
        ("seed", ctypes.c_uint64),
    ]


class MertonResultC(ctypes.Structure):
    _fields_ = [
        ("paths_executed", ctypes.c_uint64),
        ("elapsed_ms", ctypes.c_double),
        ("paths_per_second", ctypes.c_double),
        ("expected_return_pct", ctypes.c_double),
        ("var_95_pct", ctypes.c_double),
        ("var_99_pct", ctypes.c_double),
        ("cvar_99_pct", ctypes.c_double),
        ("stop_breach_prob", ctypes.c_double),
        ("p05_price", ctypes.c_double),
        ("p50_price", ctypes.c_double),
        ("p95_price", ctypes.c_double),
        ("threads_used", ctypes.c_uint32),
        ("histogram_bins", ctypes.c_double * 32),
    ]


class TradeGateInputC(ctypes.Structure):
    _fields_ = [
        ("account_balance", ctypes.c_double),
        ("realized_daily_pnl", ctypes.c_double),
        ("unrealized_daily_pnl", ctypes.c_double),
        ("daily_max_loss_pct", ctypes.c_double),
        ("max_risk_per_trade_pct", ctypes.c_double),
        ("max_cvar_99_limit_pct", ctypes.c_double),
        ("entry_price", ctypes.c_double),
        ("stop_loss_price", ctypes.c_double),
        ("take_profit_price", ctypes.c_double),
        ("pip_value_per_lot", ctypes.c_double),
        ("point_size", ctypes.c_double),
        ("direction", ctypes.c_int32),
        ("agent_probs", ctypes.c_double * 3),
        ("agent_bull_weights", ctypes.c_double * 3),
        ("volatility_annual", ctypes.c_double),
        ("jump_intensity", ctypes.c_double),
        ("jump_mean", ctypes.c_double),
        ("jump_std", ctypes.c_double),
        ("num_paths", ctypes.c_uint64),
    ]


class TradeGateVerdictC(ctypes.Structure):
    _fields_ = [
        ("approved", ctypes.c_int32),
        ("circuit_breaker_tripped", ctypes.c_int32),
        ("force_flatten_all", ctypes.c_int32),
        ("lot_size", ctypes.c_double),
        ("kelly_fraction_pct", ctypes.c_double),
        ("shannon_entropy", ctypes.c_double),
        ("entropy_multiplier", ctypes.c_double),
        ("effective_risk_pct", ctypes.c_double),
        ("tp1_auto_bank_price", ctypes.c_double),
        ("breakeven_sl_price", ctypes.c_double),
        ("trailing_distance", ctypes.c_double),
        ("daily_drawdown_pct", ctypes.c_double),
        ("mc_result", MertonResultC),
        ("reason", ctypes.c_char * 256),
    ]


def _default_lib_path() -> str:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cpp_kernel"))
    sys_name = platform.system().lower()
    if sys_name == "windows":
        return os.path.join(root, "risk_kernel.dll")
    if sys_name == "darwin":
        return os.path.join(root, "librisk_kernel.dylib")
    return os.path.join(root, "librisk_kernel.so")


class CppKernelBridge:
    """Zero-overhead ctypes bridge to the compiled C++17 Aegis Risk Kernel."""

    def __init__(self, lib_path: Optional[str] = None):
        self.lib_path = lib_path or _default_lib_path()
        if not os.path.isfile(self.lib_path):
            raise FileNotFoundError(
                f"Compiled C++ kernel not found at {self.lib_path}. "
                "Run cpp_kernel/build.bat (Windows) or cpp_kernel/build.sh (Linux/macOS)."
            )
        self._lib = ctypes.CDLL(self.lib_path)
        self._bind_signatures()

    def _bind_signatures(self) -> None:
        self._lib.aegis_compute_ewma_vol.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int32,
            ctypes.c_double,
            ctypes.c_double,
        ]
        self._lib.aegis_compute_ewma_vol.restype = ctypes.c_double

        self._lib.aegis_compute_shannon_entropy.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int32,
        ]
        self._lib.aegis_compute_shannon_entropy.restype = ctypes.c_double

        self._lib.aegis_compute_fractional_kelly.argtypes = [
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
        ]
        self._lib.aegis_compute_fractional_kelly.restype = ctypes.c_double

        self._lib.aegis_compute_lot_size.argtypes = [
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
            ctypes.c_double,
        ]
        self._lib.aegis_compute_lot_size.restype = ctypes.c_double

        self._lib.aegis_run_merton_mc.argtypes = [
            ctypes.POINTER(MertonParamsC),
            ctypes.POINTER(MertonResultC),
        ]
        self._lib.aegis_run_merton_mc.restype = None

        self._lib.aegis_evaluate_trade_gate.argtypes = [
            ctypes.POINTER(TradeGateInputC),
            ctypes.POINTER(TradeGateVerdictC),
        ]
        self._lib.aegis_evaluate_trade_gate.restype = None

    def compute_ewma_vol(
        self, returns: List[float], lambda_decay: float = 0.94, periods_per_year: float = 252.0 * 24.0
    ) -> float:
        if len(returns) < 2:
            return 0.15
        arr = (ctypes.c_double * len(returns))(*returns)
        return float(self._lib.aegis_compute_ewma_vol(arr, len(returns), lambda_decay, periods_per_year))

    def compute_shannon_entropy(self, probs: List[float]) -> float:
        if not probs:
            return 0.0
        arr = (ctypes.c_double * len(probs))(*probs)
        return float(self._lib.aegis_compute_shannon_entropy(arr, len(probs)))

    def compute_fractional_kelly(
        self, win_prob: float, reward_risk_ratio: float, kelly_fraction: float = 0.25, max_risk_pct: float = 1.0
    ) -> float:
        return float(
            self._lib.aegis_compute_fractional_kelly(win_prob, reward_risk_ratio, kelly_fraction, max_risk_pct)
        )

    def compute_lot_size(
        self, account_balance: float, risk_pct: float, stop_loss_pips: float, pip_value_per_lot: float
    ) -> float:
        return float(
            self._lib.aegis_compute_lot_size(account_balance, risk_pct, stop_loss_pips, pip_value_per_lot)
        )

    def run_merton_mc(
        self,
        spot_price: float,
        drift_annual: float,
        volatility_annual: float,
        horizon_years: float,
        jump_intensity: float,
        jump_mean: float,
        jump_std: float,
        stop_loss_pct: float,
        direction: int = 1,
        num_paths: int = 10_000_000,
        seed: int = 20261201,
    ) -> MonteCarloTelemetry:
        params = MertonParamsC(
            spot_price=spot_price,
            drift_annual=drift_annual,
            volatility_annual=volatility_annual,
            horizon_years=horizon_years,
            jump_intensity=jump_intensity,
            jump_mean=jump_mean,
            jump_std=jump_std,
            stop_loss_pct=stop_loss_pct,
            direction=direction,
            num_paths=num_paths,
            seed=seed,
        )
        res = MertonResultC()
        self._lib.aegis_run_merton_mc(ctypes.byref(params), ctypes.byref(res))
        return self._to_mc_model(res)

    def evaluate_trade_gate(
        self,
        *,
        account_balance: float,
        realized_daily_pnl: float,
        unrealized_daily_pnl: float,
        daily_max_loss_pct: float,
        max_risk_per_trade_pct: float,
        max_cvar_99_limit_pct: float,
        entry_price: float,
        stop_loss_price: float,
        take_profit_price: float,
        pip_value_per_lot: float,
        point_size: float,
        direction: int,
        agent_probs: List[float],
        agent_bull_weights: List[float],
        volatility_annual: float,
        jump_intensity: float,
        jump_mean: float,
        jump_std: float,
        num_paths: int = 10_000_000,
    ) -> KernelRiskVerdict:
        probs_arr = (ctypes.c_double * 3)(*agent_probs[:3])
        weights_arr = (ctypes.c_double * 3)(*agent_bull_weights[:3])
        req = TradeGateInputC(
            account_balance=account_balance,
            realized_daily_pnl=realized_daily_pnl,
            unrealized_daily_pnl=unrealized_daily_pnl,
            daily_max_loss_pct=daily_max_loss_pct,
            max_risk_per_trade_pct=max_risk_per_trade_pct,
            max_cvar_99_limit_pct=max_cvar_99_limit_pct,
            entry_price=entry_price,
            stop_loss_price=stop_loss_price,
            take_profit_price=take_profit_price,
            pip_value_per_lot=pip_value_per_lot,
            point_size=point_size,
            direction=direction,
            agent_probs=probs_arr,
            agent_bull_weights=weights_arr,
            volatility_annual=volatility_annual,
            jump_intensity=jump_intensity,
            jump_mean=jump_mean,
            jump_std=jump_std,
            num_paths=num_paths,
        )
        verdict = TradeGateVerdictC()
        self._lib.aegis_evaluate_trade_gate(ctypes.byref(req), ctypes.byref(verdict))
        return KernelRiskVerdict(
            approved=bool(verdict.approved),
            circuit_breaker_tripped=bool(verdict.circuit_breaker_tripped),
            force_flatten_all=bool(verdict.force_flatten_all),
            lot_size=round(verdict.lot_size, 2),
            kelly_fraction_pct=round(verdict.kelly_fraction_pct, 4),
            shannon_entropy=round(verdict.shannon_entropy, 4),
            entropy_multiplier=round(verdict.entropy_multiplier, 2),
            effective_risk_pct=round(verdict.effective_risk_pct, 4),
            tp1_auto_bank_price=round(verdict.tp1_auto_bank_price, 6),
            breakeven_sl_price=round(verdict.breakeven_sl_price, 6),
            trailing_distance=round(verdict.trailing_distance, 6),
            daily_drawdown_pct=round(verdict.daily_drawdown_pct, 4),
            reason=verdict.reason.decode("utf-8", errors="replace"),
            monte_carlo=self._to_mc_model(verdict.mc_result),
        )

    @staticmethod
    def _to_mc_model(res: MertonResultC) -> MonteCarloTelemetry:
        return MonteCarloTelemetry(
            paths_executed=int(res.paths_executed),
            elapsed_ms=round(res.elapsed_ms, 3),
            paths_per_second=round(res.paths_per_second, 2),
            expected_return_pct=round(res.expected_return_pct, 4),
            var_95_pct=round(res.var_95_pct, 4),
            var_99_pct=round(res.var_99_pct, 4),
            cvar_99_pct=round(res.cvar_99_pct, 4),
            stop_breach_prob=round(res.stop_breach_prob, 4),
            p05_price=round(res.p05_price, 6),
            p50_price=round(res.p50_price, 6),
            p95_price=round(res.p95_price, 6),
            threads_used=int(res.threads_used),
            histogram_bins=[round(float(res.histogram_bins[i]), 6) for i in range(32)],
        )
