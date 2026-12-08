import os


def _get_env_str(name: str, default: str) -> str:
    val = os.getenv(name)
    return val.strip() if val and val.strip() else default


def _get_env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or not val.strip():
        return default
    try:
        return int(val.strip())
    except ValueError:
        return default


def _get_env_float(name: str, default: float) -> float:
    val = os.getenv(name)
    if val is None or not val.strip():
        return default
    try:
        return float(val.strip())
    except ValueError:
        return default


# Telegram
TELEGRAM_BOT_TOKEN = _get_env_str(
    "BOT_TOKEN", _get_env_str("TELEGRAM_BOT_TOKEN", "")
)
TELEGRAM_CHAT_ID = _get_env_str(
    "CHAT_ID", _get_env_str("TELEGRAM_CHAT_ID", "")
)

# Джерело даних, таймфрейм та кількість пар
DATA_SOURCE = _get_env_str("DATA_SOURCE", "okx")
TIMEFRAME = _get_env_str("TIMEFRAME", "15m")
TOP_PAIRS_LIMIT = _get_env_int("TOP_PAIRS_LIMIT", 150)
SCAN_INTERVAL_SEC = _get_env_int("SCAN_INTERVAL_SEC", 900)

# Пороги оцінки сигналу та ризику
MIN_SCORE_NORMAL = _get_env_float("MIN_SCORE_NORMAL", 80.0)
MIN_SCORE_STANDARD = _get_env_float("MIN_SCORE_STANDARD", 85.0)
MIN_SCORE_IMPULSE = _get_env_float("MIN_SCORE_IMPULSE", 80.0)
MIN_RR_RATIO = _get_env_float("MIN_RR_RATIO", 1.2)

# Множники ATR для стоп-лосу та тейк-профітів
ATR_SL_MULT = _get_env_float("ATR_SL_MULT", 1.8)
ATR_TP1_MULT = _get_env_float("ATR_TP1_MULT", 1.5)
ATR_TP2_MULT = _get_env_float("ATR_TP2_MULT", 2.5)
ATR_TP3_MULT = _get_env_float("ATR_TP3_MULT", 4.0)

# Фільтри об'єму, імпульсу, хвостів свічки та RSI
MIN_VOLUME_RATIO = _get_env_float("MIN_VOLUME_RATIO", 2.3)
MIN_MOMENTUM_PCT = _get_env_float("MIN_MOMENTUM_PCT", 1.8)
MAX_WICK_RATIO = _get_env_float("MAX_WICK_RATIO", 0.30)
MAX_RSI_LONG = _get_env_float("MAX_RSI_LONG", 85.0)
MIN_RSI_SHORT = _get_env_float("MIN_RSI_SHORT", 25.0)

# Бонуси SMC за ліквідність та структуру
SMC_SWEEP_BONUS = _get_env_float("SMC_SWEEP_BONUS", 5.0)
SMC_FVG_BONUS = _get_env_float("SMC_FVG_BONUS", 5.0)
