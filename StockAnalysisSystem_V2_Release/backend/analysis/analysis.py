
import pandas as pd
from datetime import date, timedelta
from backend.market.database import load_stock_prices
from backend.analysis.indicators import (
    calculate_ma,
    calculate_rsi,
    calculate_macd
)


def safe_float(value):
    """將數值轉換為可供 JSON 使用的格式"""
    if pd.isna(value):
        return None
    return round(float(value), 2)


def analyze_stock(stock_id, start_date, end_date):
    """整合技術指標，產生股票分析結果"""

    # 1. 從 MySQL 讀取歷史股價
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if start > end:
        raise ValueError("開始日期不可晚於結束日期")

    # 使用更早的交易資料計算指標，避免短日期區間無法分析。
    # 僅讀取 MySQL 已儲存資料，不會自動更新股價。
    warmup_start = (start - timedelta(days=400)).isoformat()
    data = load_stock_prices(stock_id, warmup_start, end_date)

    df = pd.DataFrame(data)

    if len(df) < 60:
        raise ValueError(
            "歷史資料不足，至少需要60個交易日"
        )

    # 2. 計算技術指標
    df = df.sort_values("date").reset_index(drop=True)

    df = calculate_ma(df)
    df = calculate_rsi(df)
    df = calculate_macd(df)

    # 只使用指定期間內最後一個交易日作為分析基準
    selected = df.loc[(df["date"] >= start_date) & (df["date"] <= end_date)]
    if selected.empty:
        raise ValueError("指定期間沒有股票資料")
    latest = selected.iloc[-1]

    close = float(latest["close"])
    ma5 = safe_float(latest["MA5"])
    ma20 = safe_float(latest["MA20"])
    ma60 = safe_float(latest["MA60"])
    rsi = safe_float(latest["RSI"])
    macd = safe_float(latest["MACD"])
    signal_line = safe_float(latest["Signal"])
    histogram = safe_float(latest["Histogram"])

    # 3. 檢查必要指標是否完整
    required = [ma20, ma60, rsi, macd, signal_line]

    if any(value is None for value in required):
        raise ValueError("技術指標資料不足，無法完成分析")

    # 4. 綜合評分
    # 以50分為基準，根據技術指標加減分
    score = 50
    reasons = []

    # (1) 股價與20日均線
    if close > ma20:
        score += 15
        reasons.append(
            "股價高於20日均線，短期趨勢偏強"
        )
    elif close < ma20:
        score -= 15
        reasons.append(
            "股價低於20日均線，短期趨勢偏弱"
        )
    else:
        reasons.append(
            "股價接近20日均線，短期方向尚不明確"
        )

    # (2) 中長期均線比較
    if ma20 > ma60:
        score += 10
        reasons.append(
            "20日均線高於60日均線，中期趨勢偏強"
        )
    elif ma20 < ma60:
        score -= 10
        reasons.append(
            "20日均線低於60日均線，中期趨勢偏弱"
        )
    else:
        reasons.append(
            "20日與60日均線接近，趨勢方向不明確"
        )

    # (3) RSI 動能分析
    if rsi < 30:
        score -= 10
        reasons.append(
            "RSI低於30，處於超賣區，留意弱勢延續與反彈可能"
        )

    elif rsi < 45:
        score -= 5
        reasons.append(
            "RSI低於45，近期動能偏弱"
        )

    elif rsi <= 55:
        reasons.append(
            "RSI位於45至55之間，市場動能相對中性"
        )

    elif rsi <= 70:
        score += 10
        reasons.append(
            "RSI高於55且未達超買區，近期動能偏強"
        )

    else:
        score -= 5
        reasons.append(
            "RSI高於70，處於超買區，需留意短期回檔風險"
        )

    # (4) MACD 動能分析
    if macd > signal_line:
        score += 15
        reasons.append(
            "MACD高於訊號線，短期動能偏強"
        )

    elif macd < signal_line:
        score -= 15
        reasons.append(
            "MACD低於訊號線，短期動能偏弱"
        )

    else:
        reasons.append(
            "MACD接近訊號線，動能方向不明確"
        )

    # 5. 將分數限制在0至100
    score = max(0, min(100, score))

    # 6. 紅綠燈與分析訊號
    if score >= 70:
        signal = "偏多"
        light = "green"

    elif score >= 40:
        signal = "觀望"
        light = "yellow"

    else:
        signal = "偏空"
        light = "red"

    # 7. 回傳完整分析結果
    return {
        "stock_id": stock_id,
        "date": str(latest["date"]),
        "close": close,

        "score": score,
        "signal": signal,
        "light": light,
        "reasons": reasons,

        "indicators": {
            "MA5": ma5,
            "MA20": ma20,
            "MA60": ma60,
            "RSI": rsi,
            "MACD": macd,
            "Signal": signal_line,
            "Histogram": histogram
        }
    }


# 8. 單獨執行時的測試
if __name__ == "__main__":

    result = analyze_stock(
        "2330",
        "2026-11-01",
     "2026-11-20"
    )

    print("\n========== 股票分析結果 ==========")
    print("股票代碼：", result["stock_id"])
    print("分析日期：", result["date"])
    print("收盤價格：", result["close"])
    print("綜合評分：", result["score"])
    print("分析訊號：", result["signal"])
    print("紅綠燈：", result["light"])

    print("\n========== 技術指標 ==========")

    for name, value in result["indicators"].items():
        print(f"{name}: {value}")

    print("\n========== 評分依據 ==========")

    for reason in result["reasons"]:
        print("-", reason)
