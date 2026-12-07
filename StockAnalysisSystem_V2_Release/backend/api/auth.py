
import os
import hmac

# 固定測試帳密
# 正式交付時建議改由環境變數設定
USERNAME = os.getenv("STOCK_USERNAME", "admin")
PASSWORD = os.getenv("STOCK_PASSWORD", "1234")


def verify_login(username, password):
    """驗證使用者輸入的帳號與密碼"""

    if not isinstance(username, str):
        return False

    if not isinstance(password, str):
        return False

    username_ok = hmac.compare_digest(
        username.encode("utf-8"),
        USERNAME.encode("utf-8")
    )

    password_ok = hmac.compare_digest(
        password.encode("utf-8"),
        PASSWORD.encode("utf-8")
    )

    return username_ok and password_ok


if __name__ == "__main__":
    print("正確帳密測試：", verify_login("admin", "1234"))
    print("錯誤密碼測試：", verify_login("admin", "0000"))
    print("錯誤帳號測試：", verify_login("user", "1234"))
