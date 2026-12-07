from typing import Any, Callable, Dict, List, Optional
import pandas as pd

import config
from signal_generator import generate_signal


def _fetch_df(client: Any, symbol: str, timeframe: str) -> Optional[pd.DataFrame]:
    if hasattr(client, "get_klines"):
        raw = client.get_klines(symbol=symbol, timeframe=timeframe)
    elif hasattr(client, "fetch_ohlcv"):
        raw = client.fetch_ohlcv(symbol=symbol, timeframe=timeframe)
    else:
        raise AttributeError(
            "Клієнт повинен реалізовувати метод get_klines або fetch_ohlcv"
        )

    if raw is None:
        return None
    if isinstance(raw, pd.DataFrame):
        return raw
    return pd.DataFrame(raw)


def _fetch_symbols(client: Any, limit: int) -> List[str]:
    if hasattr(client, "get_top_symbols"):
        symbols = client.get_top_symbols(limit=limit)
    elif hasattr(client, "get_symbols"):
        symbols = client.get_symbols()[:limit]
    else:
        raise AttributeError(
            "Клієнт повинен реалізовувати метод get_top_symbols або get_symbols"
        )
    return list(symbols)[:limit]


def run_scan(
    client: Any,
    on_signal: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    symbols = _fetch_symbols(client, config.TOP_PAIRS_LIMIT)
    timeframe = config.TIMEFRAME

    signals: List[Dict[str, Any]] = []
    smc_boosted_count = 0
    errors_count = 0

    print(
        f"=== Початок сканування ({timeframe}) | Пар: {len(symbols)} ===",
        flush=True,
    )

    for symbol in symbols:
        try:
            df = _fetch_df(client, symbol, timeframe)
            if df is None or df.empty:
                continue

            signal = generate_signal(symbol, df)
            if not signal:
                continue

            signals.append(signal)
            smc_tags = signal.get("smc_tags") or []
            smc_boosted = bool(signal.get("smc_boosted", False))
            if smc_boosted:
                smc_boosted_count += 1

            smc_label = ",".join(smc_tags) if smc_tags else "NONE"
            print(
                f"[SIGNAL] {signal['symbol']} | {signal['signal_type']} | "
                f"SCORE={signal['score']} | RR={signal['rr']} | "
                f"smc={smc_label} | smc_boosted={smc_boosted}",
                flush=True,
            )

            if on_signal is not None:
                on_signal(signal)

        except Exception as exc:
            errors_count += 1
            print(f"[ERROR] {symbol}: {exc}", flush=True)

    summary = {
        "timeframe": timeframe,
        "scanned_pairs": len(symbols),
        "signals_found": len(signals),
        "smc_boosted": smc_boosted_count,
        "errors": errors_count,
        "signals": signals,
    }

    print(
        "=== ПІДСУМОК СКАНУВАННЯ === "
        f"Пар: {summary['scanned_pairs']} | "
        f"Сигналів: {summary['signals_found']} | "
        f"smc_boosted: {summary['smc_boosted']} | "
        f"Помилок: {summary['errors']}",
        flush=True,
    )

    return summary
