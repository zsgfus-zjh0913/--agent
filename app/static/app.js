(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var LAYOUT_LABELS = {
    kpi: "关键指标",
    trend: "趋势",
    comparison: "排行对比",
    composition: "占比构成",
    detail: "明细清单",
    mixed: "综合分析"
  };
  var state = {
    last: null,
    baseQuestion: "",
    clarifications: [],
    chart: null,
    chartType: null
  };

  /* ------------------------------------------------------------ 工具函数 */
  function extractError(payload, status) {
    if (payload && typeof payload.detail === "string") return payload.detail;
    if (payload && Array.isArray(payload.detail)) {
      return payload.detail.map(function (item) { return item.msg || ""; }).join("；");
    }
    return "请求失败（HTTP " + status + "）";
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMarkdown(markdown) {
    if (window.marked) return window.marked.parse(markdown || "");
    return "<pre class='plain-md'>" + escapeHtml(markdown) + "</pre>";
  }

  function show(el) { el.classList.remove("hidden"); }
  function hide(el) { el.classList.add("hidden"); }

  function setLoading(text) {
    hide($("empty"));
    hide($("error"));
    hide($("clarify"));
    hide($("result"));
    $("loading-text").textContent = text;
    show($("loading"));
  }

  function fail(message) {
    hide($("loading"));
    var box = $("error");
    box.textContent = message;
    show(box);
  }

  async function askApi(question, clarifications) {
    var resp = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: question,
        format: "json",
        clarifications: clarifications || []
      })
    });
    if (resp.status === 401) {
      window.location.replace("/login");
      throw new Error("登录已过期，正在跳转登录页");
    }
    var payload = null;
    try { payload = await resp.json(); } catch (err) { payload = null; }
    if (!resp.ok) throw new Error(extractError(payload, resp.status));
    return payload;
  }

  /* ------------------------------------------------------------ 提问主流程 */
  async function submitQuestion(question) {
    var text = (question || "").trim();
    if (!text) return;
    state.baseQuestion = text;
    state.clarifications = [];
    await runAgent();
  }

  async function runAgent() {
    $("submit").disabled = true;
    $("question").disabled = true;
    setLoading(state.clarifications.length ? "已按补充信息重新分析…" : "正在理解你的问题…");
    try {
      var data = await askApi(state.baseQuestion, state.clarifications);
      hide($("loading"));
      if (data.status === "clarify") {
        showClarify(data, state.baseQuestion);
      } else {
        render(data);
      }
    } catch (err) {
      fail(err.message);
    } finally {
      $("submit").disabled = false;
      $("question").disabled = false;
    }
  }

  /* ------------------------------------------------------------ 澄清交互 */
  function showClarify(data, question) {
    var info = data.clarify || {};
    $("clarify-question").textContent = info.question || "能再具体描述一下吗？";
    $("clarify-missing").textContent = (info.missing || []).length
      ? "缺少的信息：" + info.missing.join(" / ")
      : "";

    var options = $("clarify-options");
    options.innerHTML = "";
    (info.options || []).forEach(function (option) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "clarify-option";
      btn.textContent = option;
      btn.addEventListener("click", function () { answerClarify(option); });
      options.appendChild(btn);
    });

    var input = $("clarify-input");
    input.value = "";
    input.onkeydown = function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        if (input.value.trim()) answerClarify(input.value.trim());
      }
    };
    $("clarify-submit").onclick = function () {
      if (input.value.trim()) answerClarify(input.value.trim());
    };

    state.pendingClarifyQuestion = info.question || "";
    show($("clarify"));
    hide($("result"));
    hide($("empty"));
    $("clarify").scrollIntoView({ behavior: "smooth", block: "center" });
  }

  async function answerClarify(answer) {
    state.clarifications.push({
      question: state.pendingClarifyQuestion || "",
      answer: answer
    });
    hide($("clarify"));
    await runAgent();
  }

  /* ------------------------------------------------------------ 结果渲染 */
  function render(data) {
    state.last = data;
    hide($("error"));
    hide($("empty"));
    hide($("clarify"));
    show($("result"));

    $("result-title").textContent = data.title || "分析结果";
    $("result-question").textContent = "问：" + data.question;
    $("layout-badge").textContent = LAYOUT_LABELS[data.layout] || "综合分析";
    $("summary").innerHTML = renderMarkdown(data.summary_markdown);

    renderKpis(data.kpis || []);
    renderChart(data);
    renderTable(data);
    renderFollowups(data.followups || []);

    $("sql-code").textContent = data.sql || "";
    $("sql-reasoning").textContent = data.sql_reasoning || "";
    $("sql-summary").textContent =
      "· " + (data.attempts || 1) + " 次生成 · " + (data.elapsed_ms || 0) + " ms";

    // 依据版式调整阅读顺序：趋势先看图，明细先看表
    var grid = $("result-grid");
    var chartCard = $("chart-card");
    if (data.layout === "trend" && !chartCard.classList.contains("hidden")) {
      grid.insertBefore(chartCard, grid.firstChild);
      $("chart").style.height = "380px";
    } else {
      $("chart").style.height = "340px";
    }
    if (chartCard.classList.contains("hidden")) {
      grid.classList.add("single");
    } else {
      grid.classList.remove("single");
    }
    $("table-card").classList.toggle("dim", data.layout !== "detail");

    $("result").scrollIntoView({ behavior: "smooth", block: "start" });

    if (state.chart) {
      state.chart.resize();
    }
  }

  function renderKpis(kpis) {
    var row = $("kpi-row");
    row.innerHTML = "";
    if (!kpis.length) { hide(row); return; }
    kpis.forEach(function (kpi) {
      var card = document.createElement("div");
      card.className = "kpi-card " + (kpi.trend ? "trend-" + kpi.trend : "");
      card.innerHTML =
        '<p class="kpi-label">' + escapeHtml(kpi.label) + "</p>" +
        '<p class="kpi-value">' + escapeHtml(kpi.value) + "</p>" +
        (kpi.hint ? '<p class="kpi-hint">' + escapeHtml(kpi.hint) + "</p>" : "");
      row.appendChild(card);
    });
    show(row);
  }

  function renderChart(data) {
    var card = $("chart-card");
    var holder = $("chart");
    var option = data.chart_option;

    if (!option) {
      hide(card);
      if (state.chart) { state.chart.dispose(); state.chart = null; }
      return;
    }

    $("chart-title").textContent = (data.chart && data.chart.title) || "图表";
    show(card);

    if (!state.chart) {
      state.chart = window.echarts.init(holder);
      window.addEventListener("resize", function () {
        if (state.chart) state.chart.resize();
      });
    }
    state.chart.setOption(option, true);

    var type = data.chart && data.chart.type;
    state.chartType = type;
    var switcher = $("chart-type-switch");
    if (type === "bar" || type === "line") {
      show(switcher);
      switcher.querySelectorAll("button").forEach(function (btn) {
        btn.classList.toggle("active", btn.dataset.type === type);
      });
    } else {
      hide(switcher);
    }
  }

  function renderTable(data) {
    var columns = data.columns || [];
    var rows = (data.rows || []).slice();
    $("table-count").textContent =
      "· " + (data.row_count || rows.length) + " 行" + (data.truncated ? "（已截断）" : "");

    if (!rows.length) {
      $("table-wrap").innerHTML = '<p class="empty-rows">没有查询到数据</p>';
      return;
    }

    var sortKey = null;
    var sortAsc = true;

    function build() {
      var head = columns.map(function (col) {
        var mark = col === sortKey ? (sortAsc ? " ▲" : " ▼") : "";
        return '<th data-col="' + escapeHtml(col) + '">' + escapeHtml(col) + mark + "</th>";
      }).join("");
      var body = rows.map(function (row) {
        return "<tr>" + columns.map(function (col) {
          var value = row[col];
          var isNumber = typeof value === "number";
          return '<td class="' + (isNumber ? "num" : "") + '">' +
            escapeHtml(value == null ? "-" : value) + "</td>";
        }).join("") + "</tr>";
      }).join("");
      $("table-wrap").innerHTML =
        '<table class="data-table"><thead><tr>' + head + "</tr></thead><tbody>" + body + "</tbody></table>";

      $("table-wrap").querySelectorAll("th").forEach(function (th) {
        th.addEventListener("click", function () {
          var col = th.dataset.col;
          if (sortKey === col) {
            sortAsc = !sortAsc;
          } else {
            sortKey = col;
            sortAsc = true;
          }
          rows.sort(function (a, b) {
            var va = a[col];
            var vb = b[col];
            if (va == null) return 1;
            if (vb == null) return -1;
            if (typeof va === "number" && typeof vb === "number") {
              return sortAsc ? va - vb : vb - va;
            }
            return sortAsc
              ? String(va).localeCompare(String(vb), "zh-CN")
              : String(vb).localeCompare(String(va), "zh-CN");
          });
          build();
        });
      });
    }

    build();
  }

  function renderFollowups(items) {
    var row = $("followup-row");
    var box = $("followup-chips");
    box.innerHTML = "";
    if (!items.length) { hide(row); return; }
    items.forEach(function (text) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip followup";
      btn.textContent = text;
      btn.addEventListener("click", function () {
        $("question").value = text;
        submitQuestion(text);
      });
      box.appendChild(btn);
    });
    show(row);
  }

  /* ------------------------------------------------------------ 导出与复制 */
  function tableToMarkdown(columns, rows, limit) {
    if (!columns.length || !rows.length) return "_（无数据）_";
    var head = "| " + columns.join(" | ") + " |";
    var divider = "| " + columns.map(function () { return "---"; }).join(" | ") + " |";
    var body = rows.slice(0, limit || 50).map(function (row) {
      return "| " + columns.map(function (col) {
        var value = row[col];
        return String(value == null ? "-" : value).replace(/\|/g, "\\|");
      }).join(" | ") + " |";
    });
    return [head, divider].concat(body).join("\n");
  }

  function buildMarkdown(data) {
    var lines = ["# " + (data.title || "分析结果"), "", "> 问题：" + data.question, ""];
    if ((data.kpis || []).length) {
      lines.push("## 关键指标", "");
      data.kpis.forEach(function (kpi) {
        lines.push("- **" + kpi.label + "**：" + kpi.value + (kpi.hint ? "（" + kpi.hint + "）" : ""));
      });
      lines.push("");
    }
    lines.push("## 结论", "", (data.summary_markdown || "").trim(), "");
    lines.push("## 执行 SQL", "", "```sql", (data.sql || "").trim(), "```", "");
    lines.push("## 明细数据", "", tableToMarkdown(data.columns || [], data.rows || []), "");
    return lines.join("\n");
  }

  async function copyText(text, button) {
    try {
      await navigator.clipboard.writeText(text);
      var original = button.textContent;
      button.textContent = "已复制";
      setTimeout(function () { button.textContent = original; }, 1400);
    } catch (err) {
      button.textContent = "复制失败";
      setTimeout(function () { button.textContent = "复制 Markdown"; }, 1400);
    }
  }

  function downloadDashboard(data) {
    var kpiHtml = (data.kpis || []).map(function (kpi) {
      return '<div class="kpi"><div class="k-label">' + escapeHtml(kpi.label) +
        '</div><div class="k-value">' + escapeHtml(kpi.value) + "</div>" +
        (kpi.hint ? '<div class="k-hint">' + escapeHtml(kpi.hint) + "</div>" : "") + "</div>";
    }).join("");

    var tableHtml = data.columns && data.rows && data.rows.length
      ? "<table><thead><tr>" + data.columns.map(function (col) {
          return "<th>" + escapeHtml(col) + "</th>";
        }).join("") + "</tr></thead><tbody>" + data.rows.map(function (row) {
          return "<tr>" + data.columns.map(function (col) {
            return "<td>" + escapeHtml(row[col] == null ? "-" : row[col]) + "</td>";
          }).join("") + "</tr>";
        }).join("") + "</tbody></table>"
      : "<p class='muted'>无数据</p>";

    var option = data.chart_option ? JSON.stringify(data.chart_option) : "null";
    var html = [
      "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>",
      "<meta name='viewport' content='width=device-width,initial-scale=1'>",
      "<title>" + escapeHtml(data.title || "数据看板") + "</title>",
      "<script src='https://cdn.jsdelivr.net/npm/echarts@5.5.1/dist/echarts.min.js'><\/script>",
      "<style>",
      "body{margin:0;background:#f6f8fc;color:#16203a;font:14px/1.6 -apple-system,'Segoe UI','Microsoft YaHei',sans-serif}",
      ".wrap{max-width:1080px;margin:0 auto;padding:32px 20px 48px}",
      "h1{font-size:24px;margin:0 0 6px}.q{color:#5b6b84;font-size:13px;margin:0 0 20px}",
      ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin-bottom:16px}",
      ".kpi{background:#fff;border:1px solid #e8eef8;border-radius:14px;padding:14px 16px}",
      ".k-label{font-size:12px;color:#6b7a94}.k-value{font-size:22px;font-weight:650;margin-top:4px}.k-hint{font-size:12px;color:#8794ab;margin-top:2px}",
      "section{background:#fff;border:1px solid #e8eef8;border-radius:16px;padding:18px 20px;margin-bottom:16px}",
      "h2{font-size:14px;margin:0 0 12px}",
      "table{width:100%;border-collapse:collapse;font-size:13px}",
      "th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #eef2f9}th{background:#f8fafd;font-weight:600}",
      "pre{background:#0f172a;color:#d8e4ff;padding:14px;border-radius:10px;overflow:auto;font-size:12px}",
      "#chart{height:360px}",
      "</style></head><body><div class='wrap'>",
      "<h1>" + escapeHtml(data.title || "数据看板") + "</h1>",
      "<p class='q'>问：" + escapeHtml(data.question) + " · " + escapeHtml(data.model || "") +
        " · " + (data.row_count || 0) + " 行</p>",
      kpiHtml ? "<div class='kpis'>" + kpiHtml + "</div>" : "",
      "<section><h2>结论</h2><div>" + renderMarkdown(data.summary_markdown || "") + "</div></section>",
      option !== "null" ? "<section><div id='chart'></div></section>" : "",
      "<section><h2>明细数据</h2>" + tableHtml + "</section>",
      "<section><h2>执行 SQL</h2><pre>" + escapeHtml(data.sql || "") + "</pre></section>",
      "</div><script>var o=" + option + ";if(o&&window.echarts){var c=echarts.init(document.getElementById('chart'));c.setOption(o);window.addEventListener('resize',function(){c.resize()})}<\/script></body></html>"
    ].join("");

    var blob = new Blob([html], { type: "text/html;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = (data.title || "data-dashboard") + ".html";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  /* ------------------------------------------------------------ 事件绑定 */
  function bind() {
    $("ask-form").addEventListener("submit", function (event) {
      event.preventDefault();
      var text = $("question").value.trim();
      if (!text) {
        $("question").focus();
        return;
      }
      submitQuestion(text);
    });

    $("examples").addEventListener("click", function (event) {
      var button = event.target.closest(".chip");
      if (!button) return;
      $("question").value = button.textContent.trim();
      submitQuestion(button.textContent.trim());
    });

    $("btn-html").addEventListener("click", function () {
      if (state.last) downloadDashboard(state.last);
    });

    $("btn-markdown").addEventListener("click", function () {
      if (state.last) copyText(buildMarkdown(state.last), this);
    });

    $("chart-type-switch").addEventListener("click", function (event) {
      var button = event.target.closest("button");
      if (!button || !state.last || !state.last.chart_option) return;
      var type = button.dataset.type;
      if (type === state.chartType) return;
      state.chartType = type;
      this.querySelectorAll("button").forEach(function (item) {
        item.classList.toggle("active", item === button);
      });
      var option = JSON.parse(JSON.stringify(state.last.chart_option));
      (option.series || []).forEach(function (series) {
        series.type = type;
        if (type === "line") {
          series.smooth = true;
          series.areaStyle = { opacity: 0.1 };
          series.symbolSize = 6;
        } else {
          delete series.smooth;
          delete series.areaStyle;
          series.barMaxWidth = 26;
        }
      });
      if (state.chart) state.chart.setOption(option, true);
    });

    var logoutBtn = $("btn-logout");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async function () {
        logoutBtn.disabled = true;
        try { await fetch("/api/logout", { method: "POST" }); } catch (err) { /* ignore */ }
        window.location.replace("/login");
      });
    }
  }

  bind();
})();
