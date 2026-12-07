
import pandas as pd


def calculate_ma(df):
    """計算股票的 MA5、MA20、MA60 移動平均線"""

    df = df.copy()
    df = df.sort_values("date")

    df["MA5"] = df["close"].rolling(window=5).mean()
    df["MA20"] = df["close"].rolling(window=20).mean()
    df["MA60"] = df["close"].rolling(window=60).mean()

    return df



def calculate_rsi(df, period=14):
    """計算 RSI(14)，使用 Wilder 平滑法"""

    df = df.copy()
    df = df.sort_values("date")

    delta = df["close"].diff()

    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    # 前 period 筆漲跌幅建立初始平均
    avg_gain = gain.iloc[1:period + 1].mean()
    avg_loss = loss.iloc[1:period + 1].mean()

    rsi = pd.Series(float("nan"), index=df.index)

    if len(df) <= period:
        df["RSI"] = rsi
        return df

    def rsi_value(g, l):
        if l == 0:
            return 100.0 if g > 0 else 50.0
        return 100 - 100 / (1 + g / l)

    rsi.iloc[period] = rsi_value(avg_gain, avg_loss)

    for i in range(period + 1, len(df)):
        avg_gain = (
            avg_gain * (period - 1) + gain.iloc[i]
        ) / period

        avg_loss = (
            avg_loss * (period - 1) + loss.iloc[i]
        ) / period

        rsi.iloc[i] = rsi_value(avg_gain, avg_loss)

    df["RSI"] = rsi
    return df



def calculate_macd(df):
    """計算 MACD(12, 26, 9) 技術指標"""

    df = df.copy()
    df = df.sort_values("date")

    # 計算 12 日與 26 日指數移動平均
    ema12 = df["close"].ewm(
        span=12, adjust=False
    ).mean()

    ema26 = df["close"].ewm(
        span=26, adjust=False
    ).mean()

    # MACD 線
    df["MACD"] = ema12 - ema26

    # Signal 訊號線
    df["Signal"] = df["MACD"].ewm(
        span=9, adjust=False
    ).mean()

    # Histogram 柱狀圖
    df["Histogram"] = df["MACD"] - df["Signal"]

    return df


if __name__ == "__main__":
    from backend.market.database import load_stock_prices

    # 從 MySQL 讀取台積電歷史資料
    data = load_stock_prices(
        "2330", "2026-01-01", "2026-11-20"
    )

    # 將 list 轉換成 Pandas DataFrame
    df = pd.DataFrame(data)

    # 計算移動平均線
    df = calculate_ma(df)
    df = calculate_rsi(df)
    df = calculate_macd(df)

    # 顯示最後五筆計算結果
    print(
        df[
         ["date", "close", "MA5", "MA20", "MA60",
          "RSI", "MACD", "Signal", "Histogram"]
         ].tail().round(2).to_string(index=False)
    )
