from backend.paths import DATA_DIR, PROJECT_ROOT
from datetime import date, datetime, timedelta
from functools import wraps
from flask import Flask, jsonify, request, session, render_template, redirect, url_for
from backend.market.database import load_stock_prices
from backend.market.stock_data import STOCKS, TW, daily_cutoff
from backend.analysis.decision_analysis import analyze_decision, resolve_market_calendar
from backend.analysis.news_scoring import score_news, parse_time
from pathlib import Path
import json
from datetime import time as clock_time
from urllib.parse import urlparse
import os
import pandas as pd
from backend.analysis.indicators import calculate_ma, calculate_rsi, calculate_macd
from backend.api.auth import verify_login

app = Flask(
    __name__,
    template_folder=str(PROJECT_ROOT / "templates"),
    static_folder=str(PROJECT_ROOT / "static")
)
app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "dev-only-change-this-before-sharing"
)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.json.ensure_ascii = False


# =====================================
# 登入權限驗證
# =====================================

def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):

        if not session.get("logged_in", False):
            return jsonify({
                "success": False,
                "message": "請先登入後再使用此功能"
            }), 401

        return func(*args, **kwargs)

    return wrapper

BASE_DIR = DATA_DIR


def analysis_context(now=None):
    """One Taiwan-time cutoff per request. Historical requests never use current news."""
    now = (now or datetime.now(TW)).astimezone(TW)
    today = now.date()
    end_text = request.args.get("end") or today.isoformat()
    try:
        end = date.fromisoformat(end_text)
        start = date.fromisoformat(request.args.get("start") or (end - timedelta(days=90)).isoformat())
        if str(end) != end_text or (request.args.get("start") and str(start) != request.args.get("start")):
            raise ValueError()
    except ValueError as exc:
        raise ValueError("日期格式錯誤，請使用 YYYY-MM-DD") from exc
    if start > end:
        raise ValueError("開始日期不可晚於結束日期")
    if end > today:
        raise ValueError("結束日期不可晚於今天")
    mode = request.args.get("mode") or ("historical" if end < today else "latest")
    if mode not in ("latest", "historical"):
        raise ValueError("mode 必須是 latest 或 historical")
    if mode == "latest" and end != today:
        raise ValueError("最新模式的結束日期須為今日；歷史日期請使用 historical")
    as_of = min(now, datetime.combine(end, clock_time(23, 59, 59), tzinfo=TW))
    cutoff = daily_cutoff(as_of)
    if start > cutoff:
        raise ValueError("指定期間尚無可使用的完整日線，請調整開始日期")
    return start.isoformat(), cutoff.isoformat(), as_of, mode


def get_date_range():
    start, end, _, _ = analysis_context()
    return start, end


def decision_for(stock_id, context, calendar):
    start, _, as_of, mode = context
    result = analyze_decision(stock_id, as_of=as_of, start=start,
                              market_calendar=calendar, mode=mode)
    # Keep the original frontend keys. Reasons remain explicitly technical.
    result["reasons"] = result.get("technical_reasons", [])
    result["as_of_tw"] = as_of.isoformat()
    result["news_source"] = "saved_ai_snapshot" if mode == "latest" else "not_used_historical"
    result["score_is_provisional"] = not result.get("signal_available", False)
    return result


def news_snapshot(stock_id, as_of, mode, limit):
    result = {"stock_id": stock_id, "stock_name": STOCKS[stock_id],
              "as_of": as_of.isoformat(), "mode": mode, "source": "saved_ai_snapshot",
              "count": 0, "news": [], "cached": True, "stale": True,
              "fetched_at": None, "analyzed_at": None, "news_score": None,
              "news_weight": 0, "neii": None, "warnings": [], "status": "unavailable"}
    if mode == "historical":
        result.update(status="historical_not_used", source="not_used_historical",
                      warnings=["歷史模式不使用目前新聞，尚無可驗證的歷史新聞快照。"])
        return result
    try:
        data = json.loads((BASE_DIR / f"news_ai_test_result_{stock_id}.json").read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or str(data.get("stock_id")) != stock_id:
            raise ValueError("新聞股票代號或格式不符")
        scored = score_news(data, as_of=as_of.isoformat())
        result.update(status=scored["status"], news_score=scored["news_score"],
                      news_weight=scored["news_weight"], neii=scored["neii"],
                      warnings=scored.get("warnings", []),
                      fetched_at=(data.get("collection_metadata") or {}).get("collected_at"),
                      analyzed_at=data.get("analyzed_at"),
                      collection_status=data.get("collection_status", "unknown"),
                      risk_alerts=scored.get("risk_alerts", []))
        events = {e["event_id"]: e for e in scored["events"]}
        for article in data.get("articles", []):
            eid = article.get("event_id")
            published = parse_time(article.get("published"))
            event = events.get(eid)
            if not event or article.get("title") != event.get("title") or article.get("selected") is not True or article.get("evidence_verified") is not True or published is None or not 0 <= (as_of-published).total_seconds() <= 72*3600:
                continue
            url = str(article.get("url") or "")
            if urlparse(url).scheme not in ("http", "https"):
                continue
            item = {k: article.get(k) for k in ("article_id", "event_id", "region", "title", "source", "url", "summary", "direction", "impact", "reason", "event_status", "event_date", "source_type", "time_horizon", "direct_impact", "already_reflected", "potential_risk", "uncertainty", "evidence_verified")}
            item.update(published_at=published.isoformat(), neii=event["neii"], event_weight=event["event_weight"])
            result["news"].append(item)
            events.pop(eid)
        result["news"] = result["news"][:limit]
        result["count"] = len(result["news"])
        result["stale"] = scored["status"] not in ("scored", "no_candidates_observed", "no_relevant_news_observed")
        # The aggregate summary may describe excluded/expired articles, so do not expose it here.
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        result["warnings"] = ["目前沒有可使用的新聞分析快照，請勿解讀為沒有重大新聞。"]
        return result


# =====================================
# 前端網頁路由
# =====================================

@app.route("/")
def home():
    if not session.get("logged_in", False):
        return render_template("login.html")
    return render_template("index.html")


@app.route("/compare")
def compare_page():
    if not session.get("logged_in", False):
        return redirect(url_for("home"))
    return render_template("compare.html")


# =====================================
# 股票資料與分析 API
# =====================================

@app.route("/api/stocks")
@login_required
def stocks():
    return jsonify({
        "stocks": [{"id": k, "name": v} for k, v in STOCKS.items()]
    })


@app.route("/api/stock/<stock_id>", methods=["GET"])
@login_required
def stock_history(stock_id):
    if stock_id not in STOCKS:
        return jsonify({"error": "不支援此股票代碼"}), 404

    try:
        start_date, end_date = get_date_range()
        rows = load_stock_prices(stock_id, start_date, end_date)
        if not rows:
            return jsonify({"error": "指定期間沒有股票資料"}), 404

        return jsonify({
            "stock_id": stock_id,
            "stock_name": STOCKS[stock_id],
            "count": len(rows),
            "source": "MySQL",
            "data": rows
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("MySQL 查詢失敗")
        return jsonify({"error": "資料庫查詢失敗"}), 500


@app.route("/api/analysis/<stock_id>", methods=["GET"])
@login_required
def stock_analysis(stock_id):
    if stock_id not in STOCKS:
        return jsonify({"error": "不支援此股票代碼"}), 404

    try:
        context = analysis_context()
        calendar = resolve_market_calendar(context[2])
        result = decision_for(stock_id, context, calendar)
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("股票分析失敗")
        return jsonify({"error": "股票分析失敗，請稍後再試"}), 500


@app.route("/api/news/<stock_id>", methods=["GET"])
@login_required
def stock_news(stock_id):
    if stock_id not in STOCKS:
        return jsonify({"error": "不支援此股票代碼"}), 404
    try:
        limit = int(request.args.get("limit", "5"))
        if not 1 <= limit <= 5:
            raise ValueError("新聞數量須介於1至5")
        _, _, as_of, mode = analysis_context()
        return jsonify(news_snapshot(stock_id, as_of, mode, limit))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("新聞快照讀取失敗")
        return jsonify({"error": "新聞分析暫時無法取得"}), 503


@app.route("/api/compare", methods=["GET"])
@login_required
def compare_stocks():
    try:
        context = analysis_context()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    calendar = resolve_market_calendar(context[2])
    results, errors = [], []
    for stock_id in STOCKS:
        try:
            results.append(decision_for(stock_id, context, calendar))
        except ValueError as exc:
            errors.append({"stock_id": stock_id, "error": str(exc)})
        except Exception:
            app.logger.exception("分析股票 %s 失敗", stock_id)
            errors.append({"stock_id": stock_id, "error": "分析失敗"})
    target = calendar.get("target")
    date_aligned = (calendar.get("status") == "verified" and target is not None
                    and len(results) == len(STOCKS) and not errors
                    and all(r.get("signal_available") and r.get("date") == target.isoformat() for r in results))
    bases = {r.get("status") for r in results}
    ranking_available = date_aligned and len(bases) == 1 and bases <= {"combined", "technical_only"}
    if ranking_available:
        results.sort(key=lambda r: r["score"], reverse=True)
    for i, r in enumerate(results, 1):
        r["rank"] = i if ranking_available else None
    return jsonify({"count": len(results), "comparison": results, "errors": errors,
                    "as_of": context[2].isoformat(), "mode": context[3],
                    "expected_trade_date": target.isoformat() if target else None,
                    "calendar_status": calendar.get("status"), "date_aligned": date_aligned,
                    "ranking_available": ranking_available,
                    "ranking_basis": next(iter(bases)) if ranking_available else None,
                    "ranking_warning": None if ranking_available else "交易日、資料完整性或評分模式未一致，暫不提供正式排名。"})


# =====================================
# 前端圖表資料 API（需登入）
# =====================================

@app.route("/api/chart/<stock_id>", methods=["GET"])
@login_required
def stock_chart(stock_id):
    if stock_id not in STOCKS:
        return jsonify({"error": "不支援此股票代碼"}), 404

    try:
        start_date, end_date = get_date_range()

        # 先載入資料庫中截至結束日的完整歷史，避免選擇短期間
        # 時 MA60、RSI、MACD 缺乏計算所需的前期資料。
        history = load_stock_prices(stock_id, "1900-01-01", end_date)
        if not history:
            return jsonify({"error": "指定期間沒有股票資料"}), 404

        df = pd.DataFrame(history).sort_values("date").reset_index(drop=True)
        df = calculate_ma(df)
        df = calculate_rsi(df)
        df = calculate_macd(df)

        selected = df.loc[(df["date"] >= start_date) &
                          (df["date"] <= end_date)]
        if selected.empty:
            return jsonify({"error": "指定期間沒有股票資料"}), 404

        def number(value):
            return None if pd.isna(value) else round(float(value), 2)

        data = []
        for _, row in selected.iterrows():
            data.append({
                "date": str(row["date"]),
                "open": number(row["open"]),
                "high": number(row["high"]),
                "low": number(row["low"]),
                "close": number(row["close"]),
                "volume": int(row["volume"]),
                "MA5": number(row["MA5"]),
                "MA20": number(row["MA20"]),
                "MA60": number(row["MA60"]),
                "RSI": number(row["RSI"]),
                "MACD": number(row["MACD"]),
                "Signal": number(row["Signal"]),
                "Histogram": number(row["Histogram"])
            })

        return jsonify({
            "stock_id": stock_id,
            "stock_name": STOCKS[stock_id],
            "start": start_date,
            "end": end_date,
            "count": len(data),
            "source": "MySQL",
            "data": data
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("圖表資料查詢失敗")
        return jsonify({"error": "圖表資料查詢失敗，請稍後再試"}), 5


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = data.get("username", "")
    password = data.get("password", "")
    if verify_login(username, password):
        session.clear()
        session["logged_in"] = True
        session["username"] = username
        return jsonify({"success": True, "message": "登入成功", "username": username}), 200
    return jsonify({"success": False, "message": "帳號或密碼錯誤"}), 401

@app.route("/api/login-status", methods=["GET"])
def login_status():
    logged_in = session.get("logged_in", False)
    return jsonify({"logged_in": logged_in, "username": session.get("username") if logged_in else None})

@app.route("/api/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    return jsonify({"success": True, "message": "已成功登出"})
if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
