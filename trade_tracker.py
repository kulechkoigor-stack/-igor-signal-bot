import csv
import html
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

STATE_FILE = os.getenv("TRADE_STATE_FILE", "open_trades.json")
HISTORY_FILE = os.getenv("TRADE_HISTORY_FILE", "trade_history.csv")
MAX_TRADE_BARS = int(os.getenv("MAX_TRADE_BARS", "96"))  # 96 * 15m = 24 години
TRACK_KLINES_LIMIT = int(os.getenv("TRACK_KLINES_LIMIT", "100"))

HISTORY_FIELDS = [
    "time_utc", "symbol", "side", "signal_type", "event",
    "price", "entry", "stop_loss", "tp1", "tp2", "tp3", "bars_held",
]


def load_open_trades(path: str = STATE_FILE) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        return [t for t in data if isinstance(t, dict) and t.get("status") == "OPEN"]
    except Exception as exc:
        print(f"[STATE WARN] Не вдалося прочитати {path}: {exc}", flush=True)
        return []


def save_open_trades(trades: List[Dict[str, Any]], path: str = STATE_FILE) -> None:
    open_only = [t for t in trades if t.get("status") == "OPEN"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(open_only, f, ensure_ascii=False, indent=2)


def _log_history(trade: Dict[str, Any], event: str, price: float, bars: int) -> None:
    """Дописує одну подію в CSV-історію. Помилка запису не зупиняє бота."""
    try:
        new_file = not os.path.exists(HISTORY_FILE)
        with open(HISTORY_FILE, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=HISTORY_FIELDS)
            if new_file:
                writer.writeheader()
            writer.writerow({
                "time_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                "symbol": trade.get("symbol"),
                "side": trade.get("side"),
                "signal_type": trade.get("signal_type"),
                "event": event,
                "price": price,
                "entry": trade.get("entry"),
                "stop_loss": trade.get("stop_loss"),
                "tp1": trade.get("tp1"),
                "tp2": trade.get("tp2"),
                "tp3": trade.get("tp3"),
                "bars_held": bars,
            })
    except Exception as exc:
        print(f"[HISTORY WARN] Не вдалося записати історію: {exc}", flush=True)


def add_trade_from_signal(trades: List[Dict[str, Any]], signal: Dict[str, Any]) -> List[Dict[str, Any]]:
    symbol = str(signal["symbol"])
    side = str(signal["side"])

    for t in trades:
        if t.get("symbol") == symbol and t.get("side") == side and t.get("status") == "OPEN":
            return trades

    trades.append(
        {
            "symbol": symbol,
            "timeframe": str(signal.get("timeframe", "15m")),
            "side": side,
            "signal_type": str(signal.get("signal_type", "SETUP")),
            "entry": float(signal["entry"]),
            "stop_loss": float(signal["stop_loss"]),
            "tp1": float(signal["tp1"]),
            "tp2": float(signal["tp2"]),
            "tp3": float(signal["tp3"]),
            "tp1_hit": False,
            "tp2_hit": False,
            "bars_held": 0,
            "last_ts": 0,
            "status": "OPEN",
        }
    )
    return trades


def _format_update_message(trade: Dict[str, Any], event: str, price: float) -> str:
    icon = "🛑" if event == "SL" else ("⏱️" if "TIMEOUT" in event else "✅")
    symbol = html.escape(str(trade["symbol"]))
    tf = html.escape(str(trade.get("timeframe", "15m")))
    side = html.escape(str(trade["side"]))
    safe_event = html.escape(event)
    return (
        f"{icon} <b>{safe_event}</b> | <b>{symbol}</b> ({tf})\n"
        f"Напрямок: <b>{side}</b> | Вхід: <code>{trade['entry']}</code> | Ціна: <code>{price}</code>\n"
        f"SL: <code>{trade['stop_loss']}</code> | TP1: <code>{trade['tp1']}</code> | "
        f"TP2: <code>{trade['tp2']}</code> | TP3: <code>{trade['tp3']}</code>"
    )


def _check_candle(
    trade: Dict[str, Any],
    side: str,
    high: float,
    low: float,
    sl: float,
    tp1: float,
    tp2: float,
    tp3: float,
    bars: int,
) -> Tuple[List[str], bool]:
    """Перевіряє одну закриту свічку. Повертає (повідомлення, чи закрито угоду)."""
    notes: List[str] = []
    symbol = str(trade["symbol"])

    def add(event: str, price: float) -> None:
        notes.append(_format_update_message(trade, event, price))
        _log_history(trade, event, price, bars)

    if side == "LONG":
        if low <= sl:
            print(f"[TRADE EXIT] {symbol} LONG -> SL ({sl})", flush=True)
            add("SL", sl)
            return notes, True
        if not trade.get("tp1_hit") and high >= tp1:
            trade["tp1_hit"] = True
            print(f"[TRADE HIT] {symbol} LONG -> TP1 ({tp1})", flush=True)
            add("TP1", tp1)
        if not trade.get("tp2_hit") and high >= tp2:
            trade["tp2_hit"] = True
            print(f"[TRADE HIT] {symbol} LONG -> TP2 ({tp2})", flush=True)
            add("TP2", tp2)
        if high >= tp3:
            print(f"[TRADE EXIT] {symbol} LONG -> TP3 ({tp3})", flush=True)
            add("TP3", tp3)
            return notes, True
    else:
        if high >= sl:
            print(f"[TRADE EXIT] {symbol} SHORT -> SL ({sl})", flush=True)
            add("SL", sl)
            return notes, True
        if not trade.get("tp1_hit") and low <= tp1:
            trade["tp1_hit"] = True
            print(f"[TRADE HIT] {symbol} SHORT -> TP1 ({tp1})", flush=True)
            add("TP1", tp1)
        if not trade.get("tp2_hit") and low <= tp2:
            trade["tp2_hit"] = True
            print(f"[TRADE HIT] {symbol} SHORT -> TP2 ({tp2})", flush=True)
            add("TP2", tp2)
        if low <= tp3:
            print(f"[TRADE EXIT] {symbol} SHORT -> TP3 ({tp3})", flush=True)
            add("TP3", tp3)
            return notes, True

    return notes, False


def _find_start_ts(df_closed: pd.DataFrame, entry: float) -> Optional[int]:
    """Знаходить свічку, close якої дорівнює ціні входу (свічка сигналу)."""
    if df_closed.empty or entry <= 0:
        return None
    tol = abs(entry) * 1e-5
    matches = df_closed[(df_closed["close"] - entry).abs() <= tol]
    if matches.empty:
        return None
    return int(matches.iloc[-1]["_ts"])


def evaluate_open_trades(
    client: Any,
    trades: List[Dict[str, Any]],
    max_bars: int = MAX_TRADE_BARS,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    remaining: List[Dict[str, Any]] = []
    notifications: List[str] = []

    print(f"[TRADES] Перевірка відкритих угод: {len(trades)}", flush=True)

    for trade in trades:
        if trade.get("status") != "OPEN":
            continue

        symbol = str(trade["symbol"])
        tf = str(trade.get("timeframe", "15m"))
        side = str(trade["side"])
        entry = float(trade["entry"])
        sl = float(trade["stop_loss"])
        tp1 = float(trade["tp1"])
        tp2 = float(trade["tp2"])
        tp3 = float(trade["tp3"])

        try:
            df: pd.DataFrame = client.get_klines(symbol=symbol, timeframe=tf, limit=TRACK_KLINES_LIMIT)
            if df is None or df.empty:
                remaining.append(trade)
                continue

            df = df.copy().reset_index(drop=True)
            df["_ts"] = pd.to_numeric(df["ts"], errors="coerce").fillna(0).astype("int64")
            df = df.sort_values("_ts").reset_index(drop=True)
            last_idx = len(df) - 1  # остання свічка ще не закрита

            last_ts = int(trade.get("last_ts") or 0)
            if last_ts == 0:
                # Перший прохід: починаємо з свічки входу
                closed_df = df.iloc[:-1]
                start_ts = _find_start_ts(closed_df, entry)
                if start_ts is None and len(df) >= 2:
                    start_ts = int(df.iloc[-2]["_ts"])
                last_ts = start_ts if start_ts is not None else int(df.iloc[-1]["_ts"])
                trade["last_ts"] = last_ts

            # Тільки ЗАКРИТІ свічки (формуюча, останній рядок, пропускаємо)
            new_rows = df[(df["_ts"] > last_ts) & (df.index != last_idx)]
            closed = False

            for _, row in new_rows.iterrows():
                high = float(row["high"])
                low = float(row["low"])
                close = float(row["close"])

                trade["bars_held"] = int(trade.get("bars_held", 0)) + 1
                bars = trade["bars_held"]

                notes, hit_exit = _check_candle(trade, side, high, low, sl, tp1, tp2, tp3, bars)
                notifications.extend(notes)
                trade["last_ts"] = int(row["_ts"])

                if hit_exit:
                    closed = True
                    break

                if bars >= max_bars:
                    event = (
                        "TP2_TIMEOUT"
                        if trade.get("tp2_hit")
                        else ("TP1_TIMEOUT" if trade.get("tp1_hit") else "TIMEOUT")
                    )
                    print(f"[TRADE EXIT] {symbol} {side} -> {event} ({close})", flush=True)
                    notifications.append(_format_update_message(trade, event, close))
                    _log_history(trade, event, close, bars)
                    closed = True
                    break

            if closed:
                trade["status"] = "CLOSED"
            else:
                remaining.append(trade)

        except Exception as exc:
            print(f"[TRACK ERR] {symbol}: {exc}", flush=True)
            remaining.append(trade)

    return remaining, notifications
