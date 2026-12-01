import os
from dataclasses import dataclass


def _load_dotenv_if_present() -> None:
    env_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env"))
    if not os.path.isfile(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


_load_dotenv_if_present()


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    finnhub_api_key: str = os.getenv("FINNHUB_API_KEY", "")
    twelve_data_api_key: str = os.getenv("TWELVE_DATA_API_KEY", "")
    alpaca_api_key: str = os.getenv("ALPACA_API_KEY", "")
    alpaca_secret_key: str = os.getenv("ALPACA_SECRET_KEY", "")
    alpaca_base_url: str = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")

    initial_balance: float = float(os.getenv("AEGIS_INITIAL_BALANCE", "100000.0"))
    daily_max_loss_pct: float = float(os.getenv("AEGIS_DAILY_MAX_LOSS_PCT", "2.0"))
    max_risk_per_trade_pct: float = float(os.getenv("AEGIS_MAX_RISK_PER_TRADE_PCT", "1.0"))
    max_cvar_99_limit_pct: float = float(os.getenv("AEGIS_MAX_CVAR99_PCT", "2.5"))
    default_mc_paths: int = int(os.getenv("AEGIS_MC_PATHS", "10000000"))


def get_settings() -> Settings:
    _load_dotenv_if_present()
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        finnhub_api_key=os.getenv("FINNHUB_API_KEY", ""),
        twelve_data_api_key=os.getenv("TWELVE_DATA_API_KEY", ""),
        alpaca_api_key=os.getenv("ALPACA_API_KEY", ""),
        alpaca_secret_key=os.getenv("ALPACA_SECRET_KEY", ""),
        alpaca_base_url=os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets"),
        initial_balance=float(os.getenv("AEGIS_INITIAL_BALANCE", "100000.0")),
        daily_max_loss_pct=float(os.getenv("AEGIS_DAILY_MAX_LOSS_PCT", "2.0")),
        max_risk_per_trade_pct=float(os.getenv("AEGIS_MAX_RISK_PER_TRADE_PCT", "1.0")),
        max_cvar_99_limit_pct=float(os.getenv("AEGIS_MAX_CVAR99_PCT", "2.5")),
        default_mc_paths=int(os.getenv("AEGIS_MC_PATHS", "10000000")),
    )
