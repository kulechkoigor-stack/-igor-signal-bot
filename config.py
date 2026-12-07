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


# Telegram (підтримуємо обидва поширені варіанти назв змінних)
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
SCAN_INTERVAL_SEC = _get_env_int("SCAN_INTERVAL_SEC", 900)  # 15 хв

# Пороги сигналів та ризику
MIN_SCORE_STANDARD = _get_env_float("MIN_SCORE_STANDARD", 85.0)
MIN_SCORE_IMPULSE = _get_env_float("MIN_SCORE_IMPULSE", 75.0)
MIN_RR_RATIO = _get_env_float("MIN_RR_RATIO", 1.5)

# Фільтри об'єму, волатильності (ATR) та моментуму
MIN_VOLUME_RATIO = _get_env_float("MIN_VOLUME_RATIO", 1.5)
MIN_ATR_PCT = _get_env_float("MIN_ATR_PCT", 0.3)
MAX_ATR_PCT = _get_env_float("MAX_ATR_PCT", 8.0)
MIN_MOMENTUM_PCT = _get_env_float("MIN_MOMENTUM_PCT", 0.5)

# М'які бонуси SMC (без жорсткого блокування сетапів)
SMC_SWEEP_BONUS = _get_env_float("SMC_SWEEP_BONUS", 10.0)
SMC_FVG_BONUS = _get_env_float("SMC_FVG_BONUS", 10.0)
