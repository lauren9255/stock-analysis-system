將整個 scripts 資料夾放在專案根目錄，與 backend、data、database、docs、tests 同一層。
首次使用先 setup.bat，啟動 MySQL 後使用 start_api.bat。
手動更新前停止自動排程；不要同時啟動兩份專案。
批次工具不含金鑰、不會自行啟動 XAMPP，也不會自動建立資料庫。
run_offline_tests.bat 不呼叫 Gemini；test_api.bat 與 test_news_link.bat 需先啟動 Flask。
refresh_all_news.bat、refresh_one_news.bat、start_scheduler.bat 可能呼叫 Gemini。
