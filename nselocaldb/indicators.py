"""Daily Nadaraya-Watson Envelope and Constant Mirror indicators.

The formulas and default settings are ported from the user's
NADARYA_D_HOUR_5MIN_v10 script. This module does not download data or
modify the SQLite candle cache.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _gauss(x, bandwidth):
    return np.exp(-(np.power(x, 2) / (bandwidth * bandwidth * 2)))


def _nwe_repaint(frame, source="open", bandwidth=3.0, multiplier=1.0, window=500):
    """Two-sided Gaussian NWE, matching the source script's repaint=True mode."""
    out = frame.copy()
    n_rows = len(out)
    nwe = np.full(n_rows, np.nan, dtype=float)
    upper = np.full(n_rows, np.nan, dtype=float)
    lower = np.full(n_rows, np.nan, dtype=float)
    buy = np.zeros(n_rows, dtype=bool)
    sell = np.zeros(n_rows, dtype=bool)

    n = min(int(window), n_rows)
    if n < 3:
        return nwe, upper, lower, buy, sell

    values = out[source].to_numpy(dtype=float)[-n:][::-1]
    idx = np.arange(n)
    weights = _gauss(idx[:, None] - idx[None, :], bandwidth)
    center = (weights @ values) / weights.sum(axis=1)
    sae = np.abs(values - center).sum() / (n - 1) * multiplier
    up = center + sae
    lo = center - sae

    values_chrono = values[::-1]
    center_chrono = center[::-1]
    up_chrono = up[::-1]
    lo_chrono = lo[::-1]

    previous = np.roll(values_chrono, 1)
    previous[0] = np.nan
    buy_tail = (values_chrono < lo_chrono) & (previous > lo_chrono)
    sell_tail = (values_chrono > up_chrono) & (previous < up_chrono)

    nwe[-n:] = center_chrono
    upper[-n:] = up_chrono
    lower[-n:] = lo_chrono
    buy[-n:] = buy_tail
    sell[-n:] = sell_tail
    return nwe, upper, lower, buy, sell


def _nwe_endpoint(frame, source="open", bandwidth=3.0, multiplier=1.0, window=500):
    """One-sided Gaussian NWE, matching the source script's repaint=False mode."""
    values = frame[source].to_numpy(dtype=float)
    n_rows = len(values)
    coefs = _gauss(np.arange(int(window)), bandwidth)
    denominator = coefs.sum()

    conv = np.convolve(values, coefs, mode="full")[:n_rows] / denominator
    conv[: max(0, int(window) - 1)] = np.nan
    center = pd.Series(conv, index=frame.index)
    mae = (frame[source] - center).abs().rolling(int(window) - 1).mean() * multiplier
    upper = (center + mae).to_numpy(dtype=float)
    lower = (center - mae).to_numpy(dtype=float)

    close = frame["close"].to_numpy(dtype=float)
    prev_close = np.roll(close, 1)
    prev_lower = np.roll(lower, 1)
    prev_upper = np.roll(upper, 1)
    buy = (close < lower) & (prev_close >= prev_lower)
    sell = (close > upper) & (prev_close <= prev_upper)
    return center.to_numpy(dtype=float), upper, lower, buy, sell


def _constant_mirror(frame, length=5, multiplier=1.4, smooth_length=1, threshold=0.0):
    """Constant Mirror formula from the source script; reference/source is daily open."""
    source = frame["open"]
    real_upper = (
        source.rolling(int(length)).mean()
        + multiplier * source.rolling(int(length)).std(ddof=0)
    )
    mirror_raw = 2 * source - real_upper
    smooth = (mirror_raw - mirror_raw.shift(1)).rolling(int(smooth_length)).mean()

    raw_values = mirror_raw.to_numpy(dtype=float)
    smooth_values = smooth.to_numpy(dtype=float)
    result = np.full(len(frame), np.nan, dtype=float)

    for i in range(len(frame)):
        previous = result[i - 1] if i > 0 else np.nan
        if np.isnan(previous):
            result[i] = raw_values[i]
        elif not np.isnan(smooth_values[i]) and abs(smooth_values[i]) >= threshold:
            result[i] = previous + smooth_values[i]
        else:
            result[i] = previous

    return result



def _mirror_atr_columns(group):
    """Calculate Blue Support, Orange Support and Green Mirror Upper."""
    length = 5
    multiplier = 1.6
    atr_length = 14
    min_dist = 1.5
    step_atr = 1.0

    src_sma = group["open"].astype(float)
    src_floor = group["low"].astype(float)
    src_ceil = group["high"].astype(float)
    src_price = group["open"].astype(float)

    sma = src_sma.rolling(length).mean()
    std = src_sma.rolling(length).std(ddof=0)
    upper = sma + multiplier * std
    lower = sma - multiplier * std

    previous_close = group["close"].shift(1)
    true_range = pd.concat(
        [
            group["high"] - group["low"],
            (group["high"] - previous_close).abs(),
            (group["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr_values = np.full(len(group), np.nan, dtype=float)
    tr_values = true_range.to_numpy(dtype=float)
    if len(group) >= atr_length:
        atr_values[atr_length - 1] = np.nanmean(tr_values[:atr_length])
        for i in range(atr_length, len(group)):
            atr_values[i] = (
                atr_values[i - 1] * (atr_length - 1) + tr_values[i]
            ) / atr_length
    atr = pd.Series(atr_values, index=group.index)

    mirror_upper = 2.0 * src_floor - upper
    mirror_lower = 2.0 * src_ceil - lower
    support_level = np.minimum(mirror_upper, src_price - min_dist * atr)
    resistance_level = np.maximum(mirror_lower, src_price + min_dist * atr)

    blue_support = np.full(len(group), np.nan, dtype=float)
    orange_support = np.full(len(group), np.nan, dtype=float)
    s_values = support_level.to_numpy(dtype=float)
    r_values = resistance_level.to_numpy(dtype=float)
    p_values = src_price.to_numpy(dtype=float)
    a_values = atr.to_numpy(dtype=float)

    for i in range(len(group)):
        s, r, p, a = s_values[i], r_values[i], p_values[i], a_values[i]
        if np.isnan(s) or np.isnan(r) or np.isnan(p):
            continue

        previous_blue = blue_support[i - 1] if i else np.nan
        prior_blue = s if np.isnan(previous_blue) else previous_blue
        blue_support[i] = s if s > prior_blue or p < prior_blue else prior_blue

        if np.isnan(a):
            continue
        previous_orange = orange_support[i - 1] if i else np.nan
        prior_orange = s if np.isnan(previous_orange) else previous_orange
        candidate = s if s > prior_orange or p < prior_orange else prior_orange
        orange_support[i] = (
            candidate
            if abs(candidate - prior_orange) >= step_atr * a or p < prior_orange
            else prior_orange
        )

    green_source = group["high"].astype(float)
    green_sma = green_source.rolling(5).mean()
    green_std = green_source.rolling(5).std(ddof=0)
    green_lower = green_sma - 1.7 * green_std
    green_mirror_upper = 2.0 * group["open"].astype(float) - green_lower

    group["Blue_Support"] = blue_support
    group["Orange_Support"] = orange_support
    group["Green_Mirror_Upper"] = green_mirror_upper.to_numpy(dtype=float)
    return group

def _calculate_group(
    group,
    source,
    repaint,
    bandwidth,
    nwe_multiplier,
    window,
    cm_length,
    cm_multiplier,
    cm_smooth_length,
    cm_threshold,
):
    group = group.copy()
    if repaint:
        values = _nwe_repaint(
            group, source=source, bandwidth=bandwidth,
            multiplier=nwe_multiplier, window=window
        )
    else:
        values = _nwe_endpoint(
            group, source=source, bandwidth=bandwidth,
            multiplier=nwe_multiplier, window=window
        )

    group["nwe"] = values[0]
    group["nwe_upper"] = values[1]
    group["nwe_lower"] = values[2]
    group["nwe_buy"] = values[3]
    group["nwe_sell"] = values[4]
    group["constant_mirror"] = _constant_mirror(
        group,
        length=cm_length,
        multiplier=cm_multiplier,
        smooth_length=cm_smooth_length,
        threshold=cm_threshold,
    )
    group["constant_mirror_sell"] = np.where(
        group["open"] < group["constant_mirror"], "SELL", ""
    )
    group = _mirror_atr_columns(group)
    return group


def add_daily_indicators(
    df,
    *,
    date_col="date",
    source="open",
    repaint=True,
    bandwidth=3.0,
    nwe_multiplier=1.0,
    window=500,
    cm_length=5,
    cm_multiplier=1.4,
    cm_smooth_length=1,
    cm_threshold=0.0,
):
    """Add daily NWE bands/signals and Constant Mirror columns to OHLC data.

    Defaults match the uploaded script:
      NWE: source=open, repaint=True, bandwidth=3, multiplier=1, window=500
      Constant Mirror: length=5, multiplier=1.4, smooth_length=1, threshold=0

    A DataFrame containing multiple symbols is calculated independently per
    symbol. Input rows and original columns are preserved. The input must have
    open/high/low/close columns and either a date column or DatetimeIndex.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    if df.empty:
        return df.copy()

    required = {"open", "high", "low", "close", source}
    missing = sorted(required.difference(df.columns))
    if missing:
        raise ValueError("Missing required OHLC/source columns: " + ", ".join(missing))
    if int(window) < 3:
        raise ValueError("window must be at least 3")
    if int(cm_length) < 1 or int(cm_smooth_length) < 1:
        raise ValueError("Constant Mirror lengths must be at least 1")
    if bandwidth <= 0:
        raise ValueError("bandwidth must be greater than 0")

    result = df.copy()
    result["nwe"] = np.nan
    result["nwe_upper"] = np.nan
    result["nwe_lower"] = np.nan
    result["nwe_buy"] = False
    result["nwe_sell"] = False
    result["constant_mirror"] = np.nan
    result["constant_mirror_sell"] = ""
    result["Blue_Support"] = np.nan
    result["Orange_Support"] = np.nan
    result["Green_Mirror_Upper"] = np.nan

    if date_col in result.columns:
        dates = pd.to_datetime(result[date_col], errors="coerce")
    elif isinstance(result.index, pd.DatetimeIndex):
        dates = pd.Series(result.index, index=result.index)
    else:
        raise ValueError(
            f"DataFrame needs a '{date_col}' column or a DatetimeIndex"
        )

    if "symbol" in result.columns:
        groups = result.groupby("symbol", sort=False, dropna=False).indices.values()
    else:
        groups = [np.arange(len(result))]

    output_columns = [
        "nwe", "nwe_upper", "nwe_lower", "nwe_buy", "nwe_sell",
        "constant_mirror", "constant_mirror_sell",
        "Blue_Support", "Orange_Support", "Green_Mirror_Upper"
    ]
    for positions in groups:
        positions = np.asarray(positions, dtype=int)
        valid = positions[dates.iloc[positions].notna().to_numpy()]
        if len(valid) == 0:
            continue
        order = np.argsort(dates.iloc[valid].to_numpy(), kind="stable")
        sorted_positions = valid[order]
        sorted_group = result.iloc[sorted_positions].copy()
        calculated = _calculate_group(
            sorted_group,
            source=source,
            repaint=repaint,
            bandwidth=bandwidth,
            nwe_multiplier=nwe_multiplier,
            window=window,
            cm_length=cm_length,
            cm_multiplier=cm_multiplier,
            cm_smooth_length=cm_smooth_length,
            cm_threshold=cm_threshold,
        )
        for column in output_columns:
            result.iloc[
                sorted_positions, result.columns.get_loc(column)
            ] = calculated[column].to_numpy()

    result["nwe_buy"] = np.where(result["nwe_buy"].fillna(False).astype(bool), "BUY", "")
    result["nwe_sell"] = np.where(result["nwe_sell"].fillna(False).astype(bool), "SELL", "")
    result["constant_mirror_sell"] = result["constant_mirror_sell"].fillna("")

    # Round calculated indicator values to 2 decimal places; keep raw OHLC data unchanged.
    result[[
        "nwe", "nwe_upper", "nwe_lower", "constant_mirror",
        "Blue_Support", "Orange_Support", "Green_Mirror_Upper",
    ]] = result[[
        "nwe", "nwe_upper", "nwe_lower", "constant_mirror",
        "Blue_Support", "Orange_Support", "Green_Mirror_Upper",
    ]].round(2)

    # Add simple close-position checks against the NWE bands.
    # The matching column contains "above" or "below"; otherwise it stays blank.
    result["NAD_above"] = np.where(
        result["close"].gt(result["nwe_upper"]), "above", ""
    )
    result["NAD_below"] = np.where(
        result["close"].lt(result["nwe_lower"]), "below", ""
    )

    # Remove columns not required in the final indicator DataFrame/CSV.
    result = result.drop(
        columns=["ltp", "prev_close", "deliverable_percent", "vwap", "trades", "nwe"],
        errors="ignore",
    )

    # Use the requested short names in the returned DataFrame and CSV.
    result = result.rename(columns={
        "nwe_upper": "NADA_UPR",
        "nwe_lower": "NADA_LWRr",
        "nwe_buy": "NADA_buy",
        "nwe_sell": "NADA_sell",
        "constant_mirror": "mirror",
        "constant_mirror_sell": "mirror_sell",
        "Green_Mirror_Upper": "GREEN_LINE",
        "Blue_Support": "BLUE_SUP",
        "Orange_Support": "ORANGE_SUP",
    })

    # Keep the three new indicators as the final columns in this exact order.
    final_indicator_columns = ["GREEN_LINE", "BLUE_SUP", "ORANGE_SUP"]
    result = result[
        [column for column in result.columns if column not in final_indicator_columns]
        + final_indicator_columns
    ]

    return result



def add_all_timeframe_indicators(
    df,
    *,
    date_col="date",
    **indicator_options,
):
    """Apply the existing NWE and Constant Mirror indicators independently
    to each symbol/timeframe group.

    Indicator formulas and defaults are exactly those used by
    add_daily_indicators. The interval grouping prevents 1m, 5m, 1h,
    daily and weekly candles from being mixed together.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    if df.empty:
        return df.copy()
    if "interval" not in df.columns:
        return add_daily_indicators(
            df, date_col=date_col, **indicator_options
        )

    required = {"open", "high", "low", "close"}
    missing = sorted(required.difference(df.columns))
    if missing:
        raise ValueError(
            "Missing required OHLC columns: " + ", ".join(missing)
        )

    work = df.copy().reset_index(drop=True)
    work["_indicator_row_order"] = np.arange(len(work))
    group_columns = [
        column for column in ("symbol", "interval") if column in work.columns
    ]

    calculated_groups = []
    for _, group in work.groupby(group_columns, sort=False, dropna=False):
        calculated_groups.append(
            add_daily_indicators(
                group.drop(columns=["_indicator_row_order"]),
                date_col=date_col,
                **indicator_options,
            ).assign(
                _indicator_row_order=group["_indicator_row_order"].to_numpy()
            )
        )

    if not calculated_groups:
        return df.copy()

    result = pd.concat(calculated_groups, ignore_index=True)
    result = result.sort_values("_indicator_row_order", kind="stable")
    return result.drop(columns=["_indicator_row_order"]).reset_index(drop=True)
