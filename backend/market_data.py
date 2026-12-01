import asyncio
import ctypes
import hashlib
import math
import os
import platform
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import httpx

from backend.config import Settings
from backend.schemas import HeadlineItem, TechnicalSnapshot


class RustTriageScoreC(ctypes.Structure):
    _fields_ = [
        ("accepted", ctypes.c_int32),
        ("impact_score", ctypes.c_double),
        ("fnv1a_hash", ctypes.c_uint64),
    ]


def _load_rust_triage():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "rust_triage", "target", "release"))
    sys_name = platform.system().lower()
    lib_name = "aegis_triage.dll" if sys_name == "windows" else ("libaegis_triage.dylib" if sys_name == "darwin" else "libaegis_triage.so")
    full_path = os.path.join(root, lib_name)
    if not os.path.isfile(full_path):
        return None
    try:
        lib = ctypes.CDLL(full_path)
        lib.aegis_rust_score_headline.argtypes = [ctypes.c_char_p]
        lib.aegis_rust_score_headline.restype = RustTriageScoreC
        return lib
    except Exception:
        return None


NOISE_KEYWORDS = (
    "sponsor",
    "sponsored",
    "subscribe",
    "podcast",
    "motley fool",
    "top 10 stocks",
    "click here",
    "webinar",
    "giveaway",
    "price prediction 2030",
)

HIGH_IMPACT_KEYWORDS = (
    "fed",
    "fomc",
    "cpi",
    "inflation",
    "rate cut",
    "rate hike",
    "powell",
    "ecb",
    "nonfarm",
    "payroll",
    "emergency",
    "flash crash",
    "liquidation",
    "yield",
    "gdp",
    "treasury",
    "tariffs",
    "central bank",
)


class TokenBucketRateLimiter:
    """Thread/async-safe token bucket to guard free-tier API quotas."""

    def __init__(self, rate_per_sec: float, capacity: float):
        self.rate = rate_per_sec
        self.capacity = capacity
        self.tokens = capacity
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> bool:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
            self.last_refill = now
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return True
            return False


class FastNewsTriage:
    """Sub-millisecond headline deduplication & noise filter (uses Rust cdylib when compiled)."""

    def __init__(self):
        self._seen_hashes: set[str] = set()
        self._rust_lib = _load_rust_triage()

    def filter_and_score(self, raw_items: List[dict]) -> List[HeadlineItem]:
        accepted: List[HeadlineItem] = []
        for item in raw_items:
            text = (item.get("headline") or "").strip()
            if len(text) < 12:
                continue

            if self._rust_lib is not None:
                res = self._rust_lib.aegis_rust_score_headline(text.encode("utf-8"))
                if res.accepted == 0:
                    continue
                norm_hash = f"{res.fnv1a_hash:016x}"
                impact = round(float(res.impact_score), 2)
            else:
                lower = text.lower()
                if any(noise in lower for noise in NOISE_KEYWORDS):
                    continue
                norm_hash = hashlib.blake2b(lower.encode("utf-8"), digest_size=8).hexdigest()
                hits = sum(1 for kw in HIGH_IMPACT_KEYWORDS if kw in lower)
                impact = min(1.0, 0.35 + hits * 0.22)

            if norm_hash in self._seen_hashes:
                continue
            self._seen_hashes.add(norm_hash)
            if len(self._seen_hashes) > 2048:
                self._seen_hashes.clear()

            ts = item.get("datetime")
            if isinstance(ts, (int, float)):
                ts_str = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            else:
                ts_str = str(ts or datetime.now(timezone.utc).isoformat())

            accepted.append(
                HeadlineItem(
                    headline=text,
                    source=str(item.get("source") or "Finnhub"),
                    timestamp=ts_str,
                    impact_score=round(impact, 2),
                    category=str(item.get("category") or "macro"),
                )
            )
        accepted.sort(key=lambda x: x.impact_score, reverse=True)
        return accepted


DEFAULT_SNAPSHOTS: Dict[str, dict] = {
    "EUR/USD": {
        "price": 1.0842,
        "atr_14": 0.0042,
        "rsi_14": 54.6,
        "ewma_vol_annual": 0.118,
        "liquidity_high": 1.0895,
        "liquidity_low": 1.0788,
        "spread_bps": 1.1,
        "returns_series": [0.0004, -0.0006, 0.0009, -0.0002, 0.0007, -0.0011, 0.0005, 0.0008],
    },
    "BTC/USD": {
        "price": 94250.0,
        "atr_14": 1480.0,
        "rsi_14": 61.2,
        "ewma_vol_annual": 0.54,
        "liquidity_high": 96100.0,
        "liquidity_low": 91800.0,
        "spread_bps": 2.4,
        "returns_series": [0.004, -0.006, 0.009, -0.003, 0.012, -0.008, 0.005, 0.007],
    },
    "XAU/USD": {
        "price": 2648.5,
        "atr_14": 24.0,
        "rsi_14": 58.3,
        "ewma_vol_annual": 0.175,
        "liquidity_high": 2672.0,
        "liquidity_low": 2621.0,
        "spread_bps": 1.6,
        "returns_series": [0.0012, -0.0018, 0.0021, -0.0009, 0.0015, 0.0007, -0.0011, 0.0019],
    },
    "SPY": {
        "price": 598.40,
        "atr_14": 4.85,
        "rsi_14": 57.1,
        "ewma_vol_annual": 0.162,
        "liquidity_high": 603.20,
        "liquidity_low": 592.10,
        "spread_bps": 0.8,
        "returns_series": [0.0011, -0.0014, 0.0019, 0.0008, -0.0007, 0.0015, -0.0005, 0.0012],
    },
}


class MarketDataClient:
    """Rate-limited Finnhub + Twelve Data client with TTL caching & offline resilience."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.triage = FastNewsTriage()
        self.finnhub_limiter = TokenBucketRateLimiter(rate_per_sec=0.8, capacity=10.0)
        self.twelve_limiter = TokenBucketRateLimiter(rate_per_sec=0.1, capacity=6.0)
        self._headline_cache: Dict[str, Tuple[float, HeadlineItem]] = {}
        self._tech_cache: Dict[str, Tuple[float, TechnicalSnapshot]] = {}
        self._candles_cache: Dict[str, Tuple[float, List[dict]]] = {}

    async def fetch_top_headline(self, symbol: str, override_headline: Optional[str] = None) -> HeadlineItem:
        if override_headline:
            items = self.triage.filter_and_score(
                [{"headline": override_headline, "source": "Operator/Feed", "category": "catalyst"}]
            )
            if items:
                return items[0]
            return HeadlineItem(
                headline=override_headline,
                source="Operator/Feed",
                timestamp=datetime.now(timezone.utc).isoformat(),
                impact_score=0.65,
                category="catalyst",
            )

        sym = symbol.upper()
        now = time.monotonic()
        cached = self._headline_cache.get(sym)
        if cached and (now - cached[0]) < 60.0:
            return cached[1]

        if self.settings.finnhub_api_key and await self.finnhub_limiter.acquire():
            category = "crypto" if "BTC" in sym else "forex"
            url = "https://finnhub.io/api/v1/news"
            params = {"category": category, "token": self.settings.finnhub_api_key}
            try:
                async with httpx.AsyncClient(timeout=4.5) as client:
                    resp = await client.get(url, params=params)
                    if resp.status_code == 200:
                        filtered = self.triage.filter_and_score(resp.json()[:20])
                        if filtered:
                            self._headline_cache[sym] = (now, filtered[0])
                            return filtered[0]
            except Exception:
                pass

        item = HeadlineItem(
            headline=f"{symbol} institutional order-flow consolidates ahead of scheduled macro liquidity release",
            source="Aegis Cached Feed",
            timestamp=datetime.now(timezone.utc).isoformat(),
            impact_score=0.58,
            category="macro",
        )
        self._headline_cache[sym] = (now, item)
        return item

    async def fetch_technical_snapshot(self, symbol: str, kernel_bridge=None) -> TechnicalSnapshot:
        sym = symbol.upper()
        now = time.monotonic()
        cached = self._tech_cache.get(sym)
        if cached and (now - cached[0]) < 120.0:
            return cached[1]
        if self.settings.twelve_data_api_key and await self.twelve_limiter.acquire():
            url = "https://api.twelvedata.com/time_series"
            params = {
                "symbol": sym,
                "interval": "1h",
                "outputsize": 30,
                "apikey": self.settings.twelve_data_api_key,
            }
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(url, params=params)
                    data = resp.json()
                    values = data.get("values") or []
                    if len(values) >= 15:
                        closes = [float(v["close"]) for v in reversed(values)]
                        highs = [float(v["high"]) for v in reversed(values)]
                        lows = [float(v["low"]) for v in reversed(values)]
                        price = closes[-1]
                        trs = [
                            max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
                            for i in range(1, len(closes))
                        ]
                        atr_14 = sum(trs[-14:]) / 14.0
                        returns = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
                        rsi_14 = self._compute_rsi(closes, 14)
                        ewma_vol = (
                            kernel_bridge.compute_ewma_vol(returns, 0.94, 252.0 * 24.0)
                            if kernel_bridge
                            else 0.15
                        )
                        snap = TechnicalSnapshot(
                            symbol=sym,
                            timeframe="1H",
                            price=price,
                            atr_14=max(1e-6, atr_14),
                            rsi_14=rsi_14,
                            ewma_vol_annual=max(0.03, ewma_vol),
                            liquidity_high=max(highs[-15:]),
                            liquidity_low=min(lows[-15:]),
                            spread_bps=1.2,
                            returns_series=returns[-16:],
                        )
                        self._tech_cache[sym] = (now, snap)
                        return snap
            except Exception:
                pass

        base = DEFAULT_SNAPSHOTS.get(sym, DEFAULT_SNAPSHOTS["EUR/USD"])
        returns = base["returns_series"]
        ewma_vol = (
            kernel_bridge.compute_ewma_vol(returns, 0.94, 252.0 * 24.0)
            if kernel_bridge
            else base["ewma_vol_annual"]
        )
        snap = TechnicalSnapshot(
            symbol=sym,
            timeframe="1H",
            price=base["price"],
            atr_14=base["atr_14"],
            rsi_14=base["rsi_14"],
            ewma_vol_annual=max(0.05, ewma_vol),
            liquidity_high=base["liquidity_high"],
            liquidity_low=base["liquidity_low"],
            spread_bps=base["spread_bps"],
            returns_series=returns,
        )
        self._tech_cache[sym] = (now, snap)
        return snap

    @staticmethod
    def _compute_rsi(closes: List[float], period: int = 14) -> float:
        if len(closes) <= period:
            return 50.0
        gains, losses = [], []
        for i in range(1, len(closes)):
            diff = closes[i] - closes[i - 1]
            gains.append(max(0.0, diff))
            losses.append(max(0.0, -diff))
        avg_gain = sum(gains[-period:]) / period
        avg_loss = sum(losses[-period:]) / period
        if avg_loss == 0:
            return 85.0
        rs = avg_gain / avg_loss
        return round(100.0 - (100.0 / (1.0 + rs)), 2)

    async def fetch_candles(self, symbol: str, count: int = 80) -> Tuple[List[dict], str]:
        """Returns (OHLCV bars, data_source) with 120s TTL cache for free-tier safety."""
        sym = symbol.upper()
        now = time.monotonic()
        cached = self._candles_cache.get(sym)
        if cached and (now - cached[0]) < 120.0:
            return cached[1][-count:], "twelvedata_live_cached"

        if self.settings.twelve_data_api_key and await self.twelve_limiter.acquire():
            url = "https://api.twelvedata.com/time_series"
            params = {
                "symbol": sym,
                "interval": "1h",
                "outputsize": max(count, 80),
                "apikey": self.settings.twelve_data_api_key,
            }
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(url, params=params)
                    values = (resp.json() or {}).get("values") or []
                    if values:
                        bars = []
                        for v in reversed(values):
                            dt = datetime.fromisoformat(v["datetime"].replace(" ", "T")).replace(tzinfo=timezone.utc)
                            bars.append(
                                {
                                    "time": int(dt.timestamp()),
                                    "open": float(v["open"]),
                                    "high": float(v["high"]),
                                    "low": float(v["low"]),
                                    "close": float(v["close"]),
                                }
                            )
                        self._candles_cache[sym] = (now, bars)
                        return bars[-count:], "twelvedata_live"
            except Exception:
                pass

        base = DEFAULT_SNAPSHOTS.get(sym, DEFAULT_SNAPSHOTS["EUR/USD"])
        anchor = float(base["price"])
        atr = float(base["atr_14"])
        now_sec = int(datetime.now(timezone.utc).timestamp()) // 3600 * 3600
        import random
        rng = random.Random(hash(sym) & 0xFFFFFFFF)
        closes = [anchor]
        for _ in range(count - 1):
            closes.append(max(1e-5, closes[-1] - rng.gauss(0.0, atr * 0.42)))
        closes.reverse()

        bars = []
        for idx, c in enumerate(closes):
            prev_c = closes[idx - 1] if idx > 0 else c
            o = prev_c
            wick_up = abs(rng.gauss(0.0, atr * 0.35))
            wick_dn = abs(rng.gauss(0.0, atr * 0.35))
            bars.append(
                {
                    "time": now_sec - (count - 1 - idx) * 3600,
                    "open": round(o, 5),
                    "high": round(max(o, c) + wick_up, 5),
                    "low": round(max(1e-5, min(o, c) - wick_dn), 5),
                    "close": round(c, 5),
                }
            )
        return bars, "offline_fallback"


def asset_pip_specs(symbol: str) -> Tuple[float, float]:
    """Returns (point_size, pip_value_per_standard_lot) for institutional sizing."""
    sym = symbol.upper()
    if "JPY" in sym:
        return 0.01, 9.2
    if "BTC" in sym:
        return 1.0, 1.0
    if "XAU" in sym:
        return 0.1, 10.0
    if sym in ("SPY", "QQQ", "NVDA", "AAPL"):
        return 0.01, 1.0
    return 0.0001, 10.0
