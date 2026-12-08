    if close < 0.01:
        prec = 8
    elif close < 1:
        prec = 6
    elif close < 100:
        prec = 4
    else:
        prec = 2

    return {
        "signal_type": signal_type,
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "score": score,
        "rr": rr,
        "entry": round(entry, prec),
        "stop_loss": round(sl, prec),
        "tp1": round(tp1, prec),
        "tp2": round(tp2, prec),
        "tp3": round(tp3, prec),
        "momentum_pct": round(price_change_pct, 2),
        "volume_ratio": round(volume_ratio, 2),
        "atr_pct": atr_pct,
        "smc_tags": smc_tags,
        "smc_boosted": len(smc_tags) > 0,
        "rsi": round(rsi, 1),
    }
