
import requests
import trafilatura
from bs4 import BeautifulSoup


def extract_news_content(url):
    """
    擷取新聞網頁正文，支援中文及英文新聞。
    """

    result = {
        "success": False,
        "url": url,
        "final_url": "",
        "title": "",
        "content": "",
        "content_length": 0,
        "error": ""
    }

    headers = {
        "User-Agent": "StockAnalysisResearch/2.0",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"
    }

    try:
        response = requests.get(
            url,
            headers=headers,
            timeout=20,
            allow_redirects=True
        )

        result["final_url"] = response.url

        response.raise_for_status()

        html = response.text

        # 取得網頁標題
        soup = BeautifulSoup(html, "html.parser")

        if soup.title:
            result["title"] = soup.title.get_text(strip=True)

        # 使用 Trafilatura 擷取新聞正文
        content = trafilatura.extract(
            html,
            url=response.url,
            include_comments=False,
            include_tables=False,
            favor_precision=True
        )

        if not content:
            result["error"] = "無法擷取新聞正文"
            return result

        content = content.strip()

        result["content"] = content
        result["content_length"] = len(content)

        # 初步正文品質檢查
        if len(content) < 200:
            result["error"] = "正文過短，可能擷取不完整"
            return result

        result["success"] = True

        return result

    except requests.exceptions.Timeout:
        result["error"] = "連線逾時"

    except requests.exceptions.HTTPError as e:
        result["error"] = f"HTTP 錯誤：{e}"

    except requests.exceptions.RequestException as e:
        result["error"] = f"網路連線錯誤：{e}"

    except Exception as e:
        result["error"] = str(e)

    return result


if __name__ == "__main__":

    print("=" * 60)
    print("V2 新聞正文擷取測試工具")
    print("=" * 60)

    while True:

        url = input("\n請輸入新聞網址（輸入 q 結束）：").strip()

        if url.lower() == "q":
            break

        if not url.startswith(("http://", "https://")):
            print("請輸入有效的新聞網址")
            continue

        result = extract_news_content(url)

        print("\n" + "=" * 60)
        print("擷取測試結果")
        print("=" * 60)

        print("擷取狀態：", "成功" if result["success"] else "失敗")
        print("原始網址：", result["url"])
        print("最終網址：", result["final_url"])
        print("新聞標題：", result["title"])
        print("正文字元數：", result["content_length"])

        if result["success"]:

            print("\n新聞正文預覽（前1500字元）：")
            print("-" * 60)
            print(result["content"][:1500])
            print("-" * 60)

        else:
            print("失敗原因：", result["error"])

        print("=" * 60)
