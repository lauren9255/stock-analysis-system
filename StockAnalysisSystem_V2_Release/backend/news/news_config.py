"""四檔股票的雙語新聞搜尋設定。"""
STOCK_NAMES = {'2330':'台積電','2317':'鴻海','2308':'台達電','2454':'聯發科'}
KEYWORDS = {
 '2330': ('台積電 OR (輝達 AI晶片) OR (半導體 出口管制)', 'TSMC OR (Nvidia AI chips) OR (semiconductor export controls)'),
 '2317': ('鴻海 OR (蘋果 iPhone 供應鏈) OR (AI伺服器 代工)', 'Foxconn OR "Hon Hai" OR (Apple iPhone supply chain) OR (AI server manufacturing)'),
 '2308': ('台達電 OR (AI資料中心 電源) OR (資料中心 散熱)', '"Delta Electronics" OR (AI data center power) OR (data center cooling)'),
 '2454': ('聯發科 OR (高通 手機晶片) OR (智慧手機 晶片需求)', 'MediaTek OR (Qualcomm smartphone chips) OR (smartphone chip demand)'),
}

def get_search_config(stock_id, region, days=1):
    if days not in (1, 2, 3):
        raise ValueError("搜尋天數須為 1、2 或 3")
    if stock_id not in KEYWORDS:
        raise ValueError('不支援此股票代號')
    locales = {'TW': ('zh-TW','TW','TW:zh-Hant',0), 'US': ('en-US','US','US:en',1)}
    hl, gl, ceid, index = locales[region]
    return {'q': '(' + KEYWORDS[stock_id][index] + f') when:{days}d', 'hl':hl,'gl':gl,'ceid':ceid}
