from backend.paths import DATA_DIR, PROJECT_ROOT

import time
import requests
import feedparser
from collections import Counter

from backend.news.news_content import extract_news_content
from backend.news.news_url import resolve_news_url

import json
from pathlib import Path


GOOGLE_NEWS_URL = "https://news.google.com/rss/search"

HEADERS = {
    "User-Agent": "StudentStockResearch/2.0"
}

from backend.news.news_config import STOCK_NAMES, get_search_config
import argparse
import os

# 暫時跳過已知較難取得正文的媒體
SKIP_DOMAINS = (
    "reuters.com",
    "wsj.com",
    "bloomberg.com",
    "cnyes.com"
)


def fetch_candidates(region, limit=10, stock_id="2330", days=1):

    params = get_search_config(stock_id, region, days)

    response = requests.get(
        GOOGLE_NEWS_URL,
        params=params,
        headers=HEADERS,
        timeout=15
    )

    response.raise_for_status()

    feed = feedparser.parse(response.content)

    candidates = []
    seen = set()

    for entry in feed.entries:

        url = entry.get("link", "")
        title = entry.get("title", "")

        if not url or not title or url in seen:
            continue

        seen.add(url)

        candidates.append({
            "region": region,
            "title": title,
            "source": entry.get("source", {}).get(
                "title", "未知來源"
            ),
            "published": entry.get("published", ""),
            "url": url
        })

        if len(candidates) >= limit:
            break

    return candidates


def should_skip(url):

    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()

    return any(
        host == domain or host.endswith("." + domain)
        for domain in SKIP_DOMAINS
    )


if __name__ == "__main__":

    print("=" * 65)
    print("V2 新聞搜尋、網址解析與正文擷取整合測試")
    parser = argparse.ArgumentParser()
    parser.add_argument("stock_id", nargs="?", choices=STOCK_NAMES, default="2330")
    stock_id = parser.parse_args().stock_id
    print("測試股票：", STOCK_NAMES[stock_id], stock_id)
    print("=" * 65)

    all_news = []
    valid_news = []

    resolved_count = 0
    skipped_count = 0
    extraction_attempts = 0
    failure_reasons = Counter()

    rate_limited = False

    # 逐地區擴大搜尋；數量門檻只用於搜尋，不代表市場強度。
    search_errors = []
    search_windows = {}
    for region in ["TW", "US"]:
        region_news = {}
        for days in (1, 2, 3):
            print(f"\n正在搜尋 {region} 新聞（{days * 24} 小時）...")
            try:
                print("搜尋條件：", get_search_config(stock_id, region, days)["q"])
                news = fetch_candidates(region, limit=10, stock_id=stock_id, days=days)
                search_windows[region] = days * 24
                for article in news:
                    region_news.setdefault(article["url"], article)
                print("累計候選新聞：", len(region_news))
            except Exception as e:
                search_errors.append(f"{region}/{days}d: {e}")
                print("搜尋失敗：", e)
                if getattr(getattr(e, "response", None), "status_code", None) == 429:
                    rate_limited = True
                break
            time.sleep(3)
            if len(region_news) >= 5:
                break
        all_news.extend(list(region_news.values())[:10])
        if rate_limited:
            break

    print("\n候選新聞總數：", len(all_news))

    seen_real_urls = set()

    # 第二階段：網址解析及正文擷取

    for i, article in enumerate(all_news, 1):

        if rate_limited:
            break

        print("\n" + "=" * 65)
        print(f"處理新聞 {i}/{len(all_news)}")
        print("=" * 65)

        print("地區：", article["region"])
        print("來源：", article["source"])
        print("標題：", article["title"])

        # 解析 Google News 網址

        resolved = resolve_news_url(article["url"])

        if not resolved["success"]:

            error = resolved["error"]

            print("網址解析：失敗")
            print("原因：", error)

            failure_reasons["網址解析失敗"] += 1

            if "429" in str(error):
                rate_limited = True
                print("偵測到限流，停止測試")
                break

            time.sleep(3)
            continue

        resolved_count += 1

        real_url = resolved["resolved_url"]

        print("網址解析：成功")
        print("原始新聞網址：", real_url)

        if real_url in seen_real_urls:
            failure_reasons["重複原始網址"] += 1
            time.sleep(3)
            continue
        seen_real_urls.add(real_url)

        # 跳過已知受限的新聞網站

        if should_skip(real_url):

            print("正文擷取：跳過受限媒體")

            skipped_count += 1

            time.sleep(3)
            continue

        # 擷取新聞正文

        extraction_attempts += 1

        result = extract_news_content(real_url)

        if not result["success"]:

            print("正文擷取：失敗")
            print("原因：", result["error"])

            failure_reasons["正文擷取失敗"] += 1

            if "429" in str(result["error"]):
                print("偵測到媒體限流，停止測試")
                rate_limited = True
                break

            time.sleep(3)
            continue

        print("正文擷取：成功")
        print("正文字元數：", result["content_length"])

        print("\n正文預覽：")
        print(result["content"][:400])

        valid_news.append({
            "region": article["region"],
            "title": article["title"],
            "source": article["source"],
            "published": article["published"],
            "url": real_url,
            "content": result["content"],
            "content_length": result["content_length"]
        })

        time.sleep(3)

    # 第三階段：統計測試結果

    print("\n" + "=" * 65)
    print("最終整合測試結果")
    print("=" * 65)

    print("候選新聞總數：", len(all_news))
    print("網址解析成功：", resolved_count)
    print("跳過受限媒體：", skipped_count)
    print("正文擷取嘗試：", extraction_attempts)
    print("正文擷取成功：", len(valid_news))
    print("因限流提前停止：", rate_limited)

    if extraction_attempts:

        rate = len(valid_news) / extraction_attempts * 100

        print(f"正文擷取成功率：{rate:.1f}%")

    tw_count = sum(
        article["region"] == "TW"
        for article in valid_news
    )

    us_count = sum(
        article["region"] == "US"
        for article in valid_news
    )

    print("\n台灣有效正文：", tw_count)
    print("國際有效正文：", us_count)

    print("\n失敗原因統計：")

    for reason, count in failure_reasons.items():
        print(f"{reason}：{count}")

    print("\n" + "=" * 65)
    print("成功取得正文的新聞清單")
    print("=" * 65)

    for i, article in enumerate(valid_news, 1):

        print(f"\n新聞 {i}")
        print("地區：", article["region"])
        print("來源：", article["source"])
        print("標題：", article["title"])
        print("正文字元數：", article["content_length"])

    print("\n" + "=" * 65)

    if rate_limited or search_errors:
        status = "collection_error"
    elif not all_news:
        status = "no_candidates"
    elif not valid_news:
        status = "no_valid_content"
    elif failure_reasons or skipped_count:
        status = "partial_content"
    else:
        status = "success"

    print("蒐集狀態：", status)
    print("搜尋時間範圍：", search_windows)
    print("搜尋錯誤：", search_errors)
    print("注意：新聞數量不代表事件重要性，需由 AI 進一步判斷。")

    # 即使零篇也寫入當次結果，避免誤用舊資料。
    from datetime import datetime, timezone
    output_path = DATA_DIR / f"news_test_data_{stock_id}.json"
    output_data = {
        "stock_id": stock_id,
        "stock_name": STOCK_NAMES[stock_id],
        "candidate_count": len(all_news),
        "valid_count": len(valid_news),
        "articles": valid_news,
        "rate_limited": rate_limited,
        "collection_status": status,
        "search_windows_hours": search_windows,
        "search_errors": search_errors,
        "failure_reasons": dict(failure_reasons),
        "skipped_count": skipped_count,
        "extraction_attempts": extraction_attempts,
        "collected_at": datetime.now(timezone.utc).isoformat()
    }
    temp_path = output_path.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(output_data, file, ensure_ascii=False, indent=4)
    os.replace(temp_path, output_path)
    print("新聞測試資料已儲存：", output_path)
