const STOCK_NAMES = {
  "2330": "台積電",
  "2317": "鴻海",
  "2308": "台達電",
  "2454": "聯發科"
};

let currentStock = "2330";
let priceChartInstance = null;
let rsiChartInstance = null;
let macdChartInstance = null;
let returnChartInstance = null;

// 共用 API 請求（自動處理未登入跳轉）
async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options
  });
  if (res.status === 401 && !url.includes("/api/login")) {
    window.location.href = "/";
    return null;
  }
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || data.message || "請求失敗");
  }
  return data;
}

// 登出按鈕綁定
function bindLogout() {
  const btn = document.getElementById("logoutBtn");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    await apiFetch("/api/logout", { method: "POST" });
    window.location.href = "/";
  });
}

// 燈號樣式轉換
function getSignalStyle(signal, color) {
  if (!signal) return { text: "無正式訊號", cls: "signal-neutral" };
  if (color === "green" || signal === "偏多") return { text: signal, cls: "signal-green" };
  if (color === "yellow" || signal === "觀望") return { text: signal, cls: "signal-yellow" };
  if (color === "red" || signal === "偏空") return { text: signal, cls: "signal-red" };
  return { text: signal, cls: "signal-neutral" };
}

// ==========================================
// 1. 登入頁邏輯
// ==========================================
function initLoginPage() {
  const form = document.getElementById("loginForm");
  if (!form) return;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorBox = document.getElementById("loginError");
    errorBox.classList.add("hidden");

    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value;

    try {
      await apiFetch("/api/login", {
        method: "POST",
        body: JSON.stringify({ username, password })
      });
      window.location.href = "/";
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.classList.remove("hidden");
    }
  });
}

// ==========================================
// 2. 單股現況分析頁邏輯
// ==========================================
function initSinglePage() {
  bindLogout();

  // 切換股票分頁
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      currentStock = btn.dataset.stock;
      loadSingleStockData();
    });
  });

  // 模式切換 (latest / historical)
  const modeSelect = document.getElementById("modeSelect");
  const endDateInput = document.getElementById("endDateInput");
  modeSelect.addEventListener("change", () => {
    if (modeSelect.value === "historical") {
      endDateInput.classList.remove("hidden");
      if (!endDateInput.value) {
        const yesterday = new Date(Date.now() - 86400000).toISOString().split("T")[0];
        endDateInput.value = yesterday;
      }
    } else {
      endDateInput.classList.add("hidden");
    }
  });

  document.getElementById("refreshBtn").addEventListener("click", loadSingleStockData);
  loadSingleStockData();
}

async function loadSingleStockData() {
  const mode = document.getElementById("modeSelect").value;
  const endDate = document.getElementById("endDateInput").value;
  const query = mode === "historical" && endDate ? `?mode=historical&end=${endDate}` : "?mode=latest";

  const banner = document.getElementById("statusBanner");
  banner.classList.add("hidden");

  try {
    const [analysis, chartData, newsData] = await Promise.all([
      apiFetch(`/api/analysis/${currentStock}${query}`),
      apiFetch(`/api/chart/${currentStock}${query}`),
      apiFetch(`/api/news/${currentStock}${query}`)
    ]);

    renderAnalysisCards(analysis);
    renderCharts(chartData);
    renderNewsList(newsData);
  } catch (err) {
    banner.className = "alert-box alert-danger";
    banner.textContent = `資料載入異常：${err.message}`;
    banner.classList.remove("hidden");
  }
}

function renderAnalysisCards(data) {
  const banner = document.getElementById("statusBanner");
  const warnings = data.warnings || [];

  // 狀態警告橫幅處理（阻擋狀態 vs 降級技術面）
  if (!data.signal_available) {
    banner.className = "alert-box alert-danger";
    banner.textContent = `訊號阻擋（${data.status}）：${warnings.join("；") || "交易日或資料完整性未通過檢核，不提供正式訊號。"}`;
    banner.classList.remove("hidden");
  } else if (data.status === "technical_only" || warnings.length > 0) {
    banner.className = "alert-box alert-warning";
    banner.textContent = `提示（${data.status}）：${warnings.join("；") || "目前無可用新聞，僅採計技術面評分（權重 100%）。"}`;
    banner.classList.remove("hidden");
  }

  // 綜合分數與燈號
  document.getElementById("finalScore").textContent = data.signal_available && data.score !== null ? data.score.toFixed(2) : "--";
  const sig = getSignalStyle(data.signal_available ? data.signal : null, data.signal_color);
  const badge = document.getElementById("signalBadge");
  badge.textContent = sig.text;
  badge.className = `signal-pill ${sig.cls}`;
  document.getElementById("suggestionText").textContent = data.suggestion || "請確認資料狀態";

  // 技術與新聞分數、動態權重
  const wTech = Math.round((data.technical_weight ?? 1) * 100);
  const wNews = Math.round((data.news_weight ?? 0) * 100);

  document.getElementById("techScore").textContent = data.technical_score !== null ? data.technical_score : "--";
  document.getElementById("techWeight").textContent = `權重 ${wTech}%`;

  if (data.news_score !== null && data.news_score !== undefined) {
    document.getElementById("newsScore").textContent = Number(data.news_score).toFixed(2);
    document.getElementById("newsStatusSub").textContent = "雙語 AI 事件語意量化";
  } else {
    document.getElementById("newsScore").textContent = "無資料";
    document.getElementById("newsStatusSub").textContent = "未取得有效新聞（非 50 分）";
  }
  document.getElementById("newsWeight").textContent = `權重 ${wNews}%`;

  document.getElementById("neiiScore").textContent = data.neii !== null && data.neii !== undefined ? Number(data.neii).toFixed(1) : "--";
  document.getElementById("barTech").style.width = `${wTech}%`;
  document.getElementById("barNews").style.width = `${wNews}%`;

  // 右側基準資訊與理由
  document.getElementById("tradeDate").textContent = data.date || "--";
  document.getElementById("expectedDate").textContent = data.expected_trade_date || "--";
  document.getElementById("asOfTime").textContent = (data.as_of_tw || "").replace("T", " ").slice(0, 19);
  document.getElementById("analysisStatus").textContent = data.status || "--";

  const riskBox = document.getElementById("riskAlertsBox");
  const alerts = data.risk_alerts || [];
  if (alerts.length > 0) {
    riskBox.innerHTML = `<strong>高風險／分歧提醒：</strong><br>` + alerts.map(a => `• ${a.message || a.title}`).join("<br>");
    riskBox.classList.remove("hidden");
  } else {
    riskBox.classList.add("hidden");
  }

  const reasons = data.reasons || data.technical_reasons || [];
  const reasonList = document.getElementById("techReasonsList");
  reasonList.innerHTML = reasons.length > 0 ? reasons.map(r => `<li>${r}</li>`).join("") : "<li>無技術明細資料</li>";
}

function renderCharts(chartData) {
  const rows = chartData.data || [];
  document.getElementById("chartDateRange").textContent = `${chartData.start} ～ ${chartData.end}（共 ${rows.length} 個交易日）`;

  const labels = rows.map(r => r.date);
  const closes = rows.map(r => r.close);
  const ma5 = rows.map(r => r.MA5);
  const ma20 = rows.map(r => r.MA20);
  const ma60 = rows.map(r => r.MA60);
  const rsi = rows.map(r => r.RSI);
  const macd = rows.map(r => r.MACD);
  const signal = rows.map(r => r.Signal);

  if (priceChartInstance) priceChartInstance.destroy();
  priceChartInstance = new Chart(document.getElementById("priceChart"), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "收盤價", data: closes, borderColor: "#0f172a", borderWidth: 2, pointRadius: 0 },
        { label: "MA5", data: ma5, borderColor: "#2563eb", borderWidth: 1.3, pointRadius: 0 },
        { label: "MA20", data: ma20, borderColor: "#d97706", borderWidth: 1.3, pointRadius: 0 },
        { label: "MA60", data: ma60, borderColor: "#16a34a", borderWidth: 1.3, pointRadius: 0 }
      ]
    },
    options: { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false } }
  });

  if (rsiChartInstance) rsiChartInstance.destroy();
  rsiChartInstance = new Chart(document.getElementById("rsiChart"), {
    type: "line",
    data: {
      labels,
      datasets: [{ label: "RSI(14)", data: rsi, borderColor: "#7c3aed", borderWidth: 1.5, pointRadius: 0 }]
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { min: 0, max: 100 } } }
  });

  if (macdChartInstance) macdChartInstance.destroy();
  macdChartInstance = new Chart(document.getElementById("macdChart"), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "MACD", data: macd, borderColor: "#2563eb", borderWidth: 1.4, pointRadius: 0 },
        { label: "Signal", data: signal, borderColor: "#dc2626", borderWidth: 1.4, pointRadius: 0 }
      ]
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } } }
  });
}

function renderNewsList(newsData) {
  const listEl = document.getElementById("newsList");
  const metaEl = document.getElementById("newsMetaInfo");
  const items = newsData.news || [];

  metaEl.textContent = `狀態：${newsData.status}｜入選事件：${items.length} 則`;

  if (items.length === 0) {
    const warn = (newsData.warnings || [])[0] || "目前無合格新聞事件快照（系統已自動降級保護）。";
    listEl.innerHTML = `<p class="meta-info">${warn}</p>`;
    return;
  }

  listEl.innerHTML = items.map(item => {
    const dirCls = item.direction === "利多" ? "signal-green" : (item.direction === "利空" ? "signal-red" : "signal-neutral");
    return `
      <article class="news-item">
        <div class="news-top">
          <a href="${item.url}" target="_blank" rel="noopener noreferrer" class="news-title">${item.title} ↗</a>
          <div class="news-tags">
            <span class="signal-pill ${dirCls}">${item.direction || "中立"}</span>
            <span class="weight-tag">影響：${item.impact || "--"}</span>
            <span class="weight-tag">NEII：${item.neii ?? "--"}</span>
          </div>
        </div>
        <div class="news-meta">來源：${item.source || "未知"} ｜ 區域：${item.region || "--"} ｜ 發布時間：${(item.published_at || "").replace("T", " ").slice(0, 16)}</div>
        <p class="news-summary">${item.summary || ""}</p>
        <div class="news-evidence"><strong>判讀理由：</strong>${item.reason || "--"}</div>
      </article>
    `;
  }).join("");
}

// ==========================================
// 3. 四股比較與累積報酬率頁邏輯
// ==========================================
function initComparePage() {
  bindLogout();
  loadCompareTable();
  loadCumulativeReturnChart();

  document.getElementById("drawReturnBtn").addEventListener("click", loadCumulativeReturnChart);
}

async function loadCompareTable() {
  const tbody = document.getElementById("compareTableBody");
  const banner = document.getElementById("rankingBanner");

  try {
    const data = await apiFetch("/api/compare");
    document.getElementById("compareMeta").textContent = `共同應使用交易日：${data.expected_trade_date || "--"} ｜ 狀態：${data.calendar_status}`;

    // 排名保護警告
    if (!data.ranking_available) {
      banner.className = "alert-box alert-warning";
      banner.textContent = data.ranking_warning || "目前不符合排名條件，正式名次已隱藏。";
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }

    tbody.innerHTML = (data.comparison || []).map(row => {
      const sig = getSignalStyle(row.signal_available ? row.signal : null, row.signal_color);
      const rankText = row.rank !== null ? `#${row.rank}` : "不顯示";
      const wTech = Math.round((row.technical_weight ?? 1) * 100);
      const wNews = Math.round((row.news_weight ?? 0) * 100);

      return `
        <tr>
          <td><strong>${rankText}</strong></td>
          <td><strong>${row.stock_id}</strong> ${row.stock_name}</td>
          <td>${row.date || "--"}</td>
          <td>${row.technical_score ?? "--"}</td>
          <td>${row.news_score !== null ? Number(row.news_score).toFixed(2) : "無資料"}</td>
          <td>${row.neii !== null ? Number(row.neii).toFixed(1) : "--"}</td>
          <td>${wTech}% / ${wNews}%</td>
          <td><strong>${row.signal_available && row.score !== null ? row.score.toFixed(2) : "--"}</strong></td>
          <td><span class="signal-pill ${sig.cls}">${sig.text}</span></td>
        </tr>
      `;
    }).join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="9" class="text-center">載入失敗：${err.message}</td></tr>`;
  }
}

async function loadCumulativeReturnChart() {
  const stockA = document.getElementById("stockASelect").value;
  const stockB = document.getElementById("stockBSelect").value;

  try {
    const [resA, resB] = await Promise.all([
      apiFetch(`/api/chart/${stockA}`),
      apiFetch(`/api/chart/${stockB}`)
    ]);

    const mapA = new Map((resA.data || []).map(d => [d.date, d.close]));
    const mapB = new Map((resB.data || []).map(d => [d.date, d.close]));
    const commonDates = [...mapA.keys()].filter(date => mapB.has(date)).sort();

    if (commonDates.length === 0) return;

    const baseA = mapA.get(commonDates[0]);
    const baseB = mapB.get(commonDates[0]);

    const retA = commonDates.map(d => Number(((mapA.get(d) / baseA - 1) * 100).toFixed(2)));
    const retB = commonDates.map(d => Number(((mapB.get(d) / baseB - 1) * 100).toFixed(2)));

    if (returnChartInstance) returnChartInstance.destroy();
    returnChartInstance = new Chart(document.getElementById("returnChart"), {
      type: "line",
      data: {
        labels: commonDates,
        datasets: [
          { label: `${stockA} ${STOCK_NAMES[stockA]} 累積報酬率 (%)`, data: retA, borderColor: "#2563eb", borderWidth: 2, pointRadius: 0 },
          { label: `${stockB} ${STOCK_NAMES[stockB]} 累積報酬率 (%)`, data: retB, borderColor: "#16a34a", borderWidth: 2, pointRadius: 0 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        scales: { y: { ticks: { callback: val => `${val}%` } } }
      }
    });
  } catch (err) {
    console.error("報酬率圖表繪製失敗", err);
  }
}

// 頁面自動初始化
document.addEventListener("DOMContentLoaded", () => {
  const page = document.body.dataset.page;
  if (page === "login" || document.getElementById("loginForm")) initLoginPage();
  if (page === "single") initSinglePage();
  if (page === "compare") initComparePage();
});