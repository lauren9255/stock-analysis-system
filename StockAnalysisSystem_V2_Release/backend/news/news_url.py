
from urllib.parse import urlparse
from googlenewsdecoder import gnewsdecoder


def resolve_news_url(url):

    result = {
        "success": False,
        "original_url": url,
        "resolved_url": "",
        "error": ""
    }

    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            result["error"] = "無效的新聞網址"
            return result

        # 原本就是媒體網址，不需要解析
        if parsed.hostname != "news.google.com":
            result["success"] = True
            result["resolved_url"] = url
            return result

        # 解析 Google News 編碼網址
        decoded = gnewsdecoder(url, interval=3)

        if decoded.get("status") or decoded.get("success"):

            resolved_url = decoded.get("decoded_url", "")
            target = urlparse(resolved_url)

            if (
                target.scheme in ("http", "https")
                and target.hostname
                and target.hostname != "news.google.com"
            ):
                result["success"] = True
                result["resolved_url"] = resolved_url
            else:
                result["error"] = "解析後仍未取得原始新聞網址"

        else:
            result["error"] = str(
                decoded.get("message", "網址解析失敗")
            )

    except Exception as e:
        result["error"] = str(e)

    return result


if __name__ == "__main__":

    print("=" * 60)
    print("Google News 原始網址解析測試")
    print("=" * 60)

    while True:

        url = input("\n請輸入 Google News 網址（q 結束）：").strip()

        if url.lower() == "q":
            break

        result = resolve_news_url(url)

        print("\n解析狀態：",
              "成功" if result["success"] else "失敗")

        print("原始網址：", result["original_url"])
        print("解析後網址：", result["resolved_url"])

        if not result["success"]:
            print("失敗原因：", result["error"])
