# 智慧台股分析與投資決策輔助系統 V2 — 前端交付版

先閱讀 docs/V2_零基礎環境建置與操作手冊.docx，完成 Python 3.10、XAMPP、SQL 匯入、.env 設定與 scripts/setup.bat。
接著閱讀 docs/V2_前後端API介接與網站開發規格.docx，使用同來源方式串接 Flask。

- backend：後端模組；tests：測試；scripts：Windows 操作工具；database：SQL 備份。
- data/runtime：初始為空。新聞須用自己的 Gemini API Key 更新；未更新時系統降級至技術面，並顯示警示。
- 不含個人金鑰、原始新聞全文、歷史實驗資料及虛擬環境。
- 本版供本機課堂展示，不是正式商用部署；勿公開 Flask 開發伺服器。
- API 只支援 2330、2317、2308、2454。評分不是漲跌機率或獲利保證。
