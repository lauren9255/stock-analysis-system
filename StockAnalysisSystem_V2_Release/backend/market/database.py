import os
import mysql.connector
from backend.market.stock_data import STOCKS, get_stock_data

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "stock_analysis_db")
}


def get_connection():
    config = dict(DB_CONFIG, use_pure=True)
    if config["host"] not in ("127.0.0.1", "localhost"):
        config["ssl_disabled"] = False
    return mysql.connector.connect(**config)


def save_stock_prices(stock_id, start_date, end_date):
    df = get_stock_data(stock_id, start_date, end_date)

    if df.empty:
        print(f"{stock_id} 沒有可儲存的資料")
        return 0

    sql = """
        INSERT INTO stock_prices
        (stock_id, trade_date, open_price, high_price,
         low_price, close_price, volume)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            open_price = VALUES(open_price),
            high_price = VALUES(high_price),
            low_price = VALUES(low_price),
            close_price = VALUES(close_price),
            volume = VALUES(volume)
    """

    rows = [
        (
            stock_id,
            row.date.date(),
            float(row.open),
            float(row.high),
            float(row.low),
            float(row.close),
            int(row.volume)
        )
        for row in df.itertuples(index=False)
    ]

    conn = get_connection()

    try:
        cursor = conn.cursor()
        try:
            cursor.executemany(sql, rows)
            conn.commit()
        finally:
            cursor.close()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"{STOCKS[stock_id]}：已處理 {len(rows)} 筆資料")
    return len(rows)


if __name__ == "__main__":
    save_stock_prices(
        "2330", "2026-08-01", "2026-11-20"
    )


def load_stock_prices(stock_id, start_date, end_date):
    if stock_id not in STOCKS:
        raise ValueError("不支援此股票代碼")

    if start_date > end_date:
        raise ValueError("開始日期不可晚於結束日期")

    sql = """
        SELECT
            stock_id,
            trade_date AS date,
            open_price AS open,
            high_price AS high,
            low_price AS low,
            close_price AS close,
            volume
        FROM stock_prices
        WHERE stock_id = %s
          AND trade_date BETWEEN %s AND %s
        ORDER BY trade_date ASC
    """

    conn = get_connection()

    try:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                sql, (stock_id, start_date, end_date)
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        conn.close()

    for row in rows:
        row["date"] = row["date"].isoformat()

        for key in ["open", "high", "low", "close"]:
            row[key] = float(row[key])

    return rows
