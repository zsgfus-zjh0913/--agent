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
  var state = { base: "", clarifications: [], charts: [], busy: false };

  /* ---------------------------------------------------------------- 基础工具 */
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

  function show(el) { if (el) el.classList.remove("hidden"); }
  function hide(el) { if (el) el.classList.add("hidden"); }

  function scrollBottom() {
    window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  }

  function extractError(payload, status) {
    if (payload && typeof payload.detail === "string") return payload.detail;
    if (payload && Array.isArray(payload.detail)) {
      return payload.detail.map(function (item) { return item.msg || ""; }).join("；");
    }
    return "请求失败（HTTP " + status + "）";
  }

  function setBusy(busy) {
    state.busy = busy;
    $("submit").disabled = busy;
    $("question").disabled = busy;
    $("submit").textContent = busy ? "分析中…" : "发送";
  }

  /* ---------------------------------------------------------------- 消息气泡 */
  function addUserBubble(text) {
    var wrap = document.createElement("div");
    wrap.className = "msg msg-user";
    var bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    wrap.appendChild(bubble);
    $("chat").appendChild(wrap);
    hide($("welcome"));
    scrollBottom();
  }

  function addBotBubble() {
    var wrap = document.createElement("div");
    wrap.className = "msg msg-bot";
    var avatar = document.createElement("div");
    avatar.className = "bot-avatar";
    avatar.textContent = "AI";
    var body = document.createElement("div");
    body.className = "bot-body";
    wrap.appendChild(avatar);
    wrap.appendChild(body);
    $("chat").appendChild(wrap);
    hide($("welcome"));
    scrollBottom();
    return body;
  }

  function addTyping(text) {
    var body = addBotBubble();
    body.innerHTML =
      '<div class="typing"><span class="dots"><i></i><i></i><i></i></span>' +
      '<span class="typing-text">' + escapeHtml(text) + "</span></div>";
    return body.parentNode;
  }

  function addSystemBubble(text) {
    var wrap = document.createElement("div");
    wrap.className = "msg msg-system";
    wrap.textContent = text;
    $("chat").appendChild(wrap);
    scrollBottom();
  }

  /* ---------------------------------------------------------------- 主流程 */
  async function callAsk(question, clarifications) {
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

  function submitQuestion(text) {
    var value = (text || "").trim();
    if (!value || state.busy) return;
    state.base = value;
    state.clarifications = [];
    addUserBubble(value);
    $("question").value = "";
    $("question").style.height = "auto";
    runAgent();
  }

  async function runAgent() {
    setBusy(true);
    var typing = addTyping(
      state.clarifications.length ? "按你补充的口径重新分析…" : "正在理解你的问题…"
    );
    try {
      var data = await callAsk(state.base, state.clarifications);
      typing.remove();
      if (data.status === "clarify") {
        renderClarify(data);
      } else {
        renderResult(data);
      }
    } catch (err) {
      typing.remove();
      renderError(err.message);
    } finally {
      setBusy(false);
      scrollBottom();
    }
  }

  /* ---------------------------------------------------------------- 澄清 */
  function renderClarify(data) {
    var info = data.clarify || {};
    var body = addBotBubble();
    var card = document.createElement("div");
    card.className = "clarify-card";
    card.innerHTML =
      '<p class="clarify-kicker">开始之前，先确认一下</p>' +
      '<h3>' + escapeHtml(info.question || "能再具体描述一下吗？") + "</h3>";

    var options = document.createElement("div");
    options.className = "clarify-options";
    (info.options || []).forEach(function (option) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "clarify-option";
      btn.textContent = option;
      btn.addEventListener("click", function () { answer(option); });
      options.appendChild(btn);
    });
    card.appendChild(options);

    if ((info.missing || []).length) {
      var missing = document.createElement("p");
      missing.className = "clarify-missing";
      missing.textContent = "缺少的信息：" + info.missing.join(" / ");
      card.appendChild(missing);
    }

    var row = document.createElement("div");
    row.className = "clarify-input-row";
    var input = document.createElement("input");
    input.type = "text";
    input.maxLength = 120;
    input.placeholder = "也可以直接补充说明…";
    var send = document.createElement("button");
    send.type = "button";
    send.className = "primary sm";
    send.textContent = "继续分析";
    send.addEventListener("click", function () {
      if (input.value.trim()) answer(input.value.trim());
    });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && input.value.trim()) {
        event.preventDefault();
        answer(input.value.trim());
      }
    });
    row.appendChild(input);
    row.appendChild(send);
    card.appendChild(row);

    body.appendChild(card);

    function answer(value) {
      state.clarifications.push({ question: info.question || "", answer: value });
      addUserBubble(value);
      options.querySelectorAll("button").forEach(function (btn) { btn.disabled = true; });
      send.disabled = true;
      input.disabled = true;
      runAgent();
    }
  }

  function renderError(message) {
    var body = addBotBubble();
    var box = document.createElement("div");
    box.className = "bot-error";
    box.innerHTML =
      '<p class="bot-error-title">这次没能完成</p>' +
      '<p class="bot-error-text">' + escapeHtml(message) + "</p>";
    var retry = document.createElement("button");
    retry.type = "button";
    retry.className = "ghost sm";
    retry.textContent = "重试";
    retry.addEventListener("click", function () { runAgent(); });
    box.appendChild(retry);
    body.appendChild(box);
  }

  /* ---------------------------------------------------------------- 结果卡片 */
  function renderResult(data) {
    var body = addBotBubble();
    var card = document.createElement("div");
    card.className = "result-card";

    var head = document.createElement("div");
    head.className = "result-card-head";
    var titleBlock = document.createElement("div");
    titleBlock.className = "result-title-block";
    titleBlock.innerHTML =
      '<span class="badge">' + escapeHtml(LAYOUT_LABELS[data.layout] || "综合分析") + "</span>" +
      "<h3>" + escapeHtml(data.title || "分析结果") + "</h3>" +
      '<p class="muted sm">' + (data.row_count || 0) + " 行 · " +
      (data.elapsed_ms || 0) + " ms · " + escapeHtml(data.model || "") + "</p>";
    head.appendChild(titleBlock);

    var actions = document.createElement("div");
    actions.className = "result-actions";
    var dl = document.createElement("button");
    dl.type = "button";
    dl.className = "ghost sm";
    dl.textContent = "下载看板";
    dl.addEventListener("click", function () { downloadDashboard(data); });
    var copy = document.createElement("button");
    copy.type = "button";
    copy.className = "ghost sm";
    copy.textContent = "复制";
    copy.addEventListener("click", function () { copyMarkdown(data, copy); });
    actions.appendChild(dl);
    actions.appendChild(copy);
    head.appendChild(actions);
    card.appendChild(head);

    if ((data.kpis || []).length) {
      var kpiRow = document.createElement("div");
      kpiRow.className = "kpi-row";
      data.kpis.forEach(function (kpi) {
        var item = document.createElement("div");
        item.className = "kpi-card " + (kpi.trend ? "trend-" + kpi.trend : "");
        item.innerHTML =
          '<p class="kpi-label">' + escapeHtml(kpi.label) + "</p>" +
          '<p class="kpi-value">' + escapeHtml(kpi.value) + "</p>" +
          (kpi.hint ? '<p class="kpi-hint">' + escapeHtml(kpi.hint) + "</p>" : "");
        kpiRow.appendChild(item);
      });
      card.appendChild(kpiRow);
    }

    if (data.chart_option && window.echarts) {
      var chartDiv = document.createElement("div");
      chartDiv.className = "chart-box";
      card.appendChild(chartDiv);
      requestAnimationFrame(function () {
        try {
          var instance = window.echarts.init(chartDiv);
          instance.setOption(data.chart_option, true);
          state.charts.push(instance);
        } catch (err) {
          chartDiv.textContent = "图表渲染失败：" + err.message;
        }
      });
    }

    var summary = document.createElement("div");
    summary.className = "markdown";
    summary.innerHTML = renderMarkdown(data.summary_markdown);
    card.appendChild(summary);

    if ((data.rows || []).length) {
      var details = document.createElement("details");
      details.className = "table-details";
      var summaryTag = document.createElement("summary");
      summaryTag.textContent = "查看明细（" + (data.row_count || 0) + " 行）" +
        (data.truncated ? " · 已截断" : "");
      details.appendChild(summaryTag);
      details.appendChild(buildTable(data.columns || [], data.rows || []));
      card.appendChild(details);
    }

    if ((data.followups || []).length) {
      var followWrap = document.createElement("div");
      followWrap.className = "followup-row";
      var label = document.createElement("span");
      label.className = "followup-label";
      label.textContent = "继续问：";
      followWrap.appendChild(label);
      var chips = document.createElement("div");
      chips.className = "chips inline";
      data.followups.forEach(function (text) {
        var chip = document.createElement("button");
        chip.type = "button";
        chip.className = "chip followup";
        chip.textContent = text;
        chip.addEventListener("click", function () { submitQuestion(text); });
        chips.appendChild(chip);
      });
      followWrap.appendChild(chips);
      card.appendChild(followWrap);
    }

    var sqlDetails = document.createElement("details");
    sqlDetails.className = "sql-details";
    sqlDetails.innerHTML =
      "<summary>执行 SQL<span class='muted'> · " + escapeHtml(data.sql_reasoning || "") +
      "</span></summary><pre>" + escapeHtml(data.sql || "") + "</pre>";
    card.appendChild(sqlDetails);

    body.appendChild(card);
    scrollBottom();
  }

  function buildTable(columns, rows) {
    var wrap = document.createElement("div");
    wrap.className = "table-wrap";
    var data = rows.slice();
    var sortKey = null;
    var asc = true;

    function draw() {
      var head = columns.map(function (col) {
        var mark = col === sortKey ? (asc ? " ▲" : " ▼") : "";
        return '<th data-col="' + escapeHtml(col) + '">' + escapeHtml(col) + mark + "</th>";
      }).join("");
      var body = data.map(function (row) {
        return "<tr>" + columns.map(function (col) {
          var value = row[col];
          var cls = typeof value === "number" ? "num" : "";
          return '<td class="' + cls + '">' + escapeHtml(value == null ? "-" : value) + "</td>";
        }).join("") + "</tr>";
      }).join("");
      wrap.innerHTML =
        '<table class="data-table"><thead><tr>' + head + "</tr></thead><tbody>" + body + "</tbody></table>";
      wrap.querySelectorAll("th").forEach(function (th) {
        th.addEventListener("click", function () {
          var col = th.dataset.col;
          if (sortKey === col) { asc = !asc; } else { sortKey = col; asc = true; }
          data.sort(function (a, b) {
            var va = a[col];
            var vb = b[col];
            if (va == null) return 1;
            if (vb == null) return -1;
            if (typeof va === "number" && typeof vb === "number") {
              return asc ? va - vb : vb - va;
            }
            return asc
              ? String(va).localeCompare(String(vb), "zh-CN")
              : String(vb).localeCompare(String(va), "zh-CN");
          });
          draw();
        });
      });
    }

    draw();
    return wrap;
  }

  /* ---------------------------------------------------------------- 导出 */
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

  async function copyMarkdown(data, button) {
    try {
      await navigator.clipboard.writeText(buildMarkdown(data));
      button.textContent = "已复制";
      setTimeout(function () { button.textContent = "复制"; }, 1400);
    } catch (err) {
      button.textContent = "复制失败";
      setTimeout(function () { button.textContent = "复制"; }, 1400);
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

  /* ---------------------------------------------------------------- 数据集 */
  function datasetLabel(dataset) {
    if (!dataset) return "演示数据";
    return dataset.name + " · " + dataset.rows + " 行";
  }

  function updateDatasetBadges(dataset) {
    $("dataset-pill").textContent = datasetLabel(dataset);
    $("dataset-label").textContent = dataset ? dataset.name : "演示数据";
  }

  function openUpload() {
    $("upload-status").textContent = "";
    show($("upload-dialog"));
  }

  function closeUpload() { hide($("upload-dialog")); }

  async function uploadFile(file) {
    var status = $("upload-status");
    status.className = "upload-status";
    status.textContent = "正在解析 " + file.name + " …";
    var form = new FormData();
    form.append("file", file);
    try {
      var resp = await fetch("/api/upload", { method: "POST", body: form });
      if (resp.status === 401) { window.location.replace("/login"); return; }
      var payload = null;
      try { payload = await resp.json(); } catch (err) { payload = null; }
      if (!resp.ok) {
        status.className = "upload-status error";
        status.textContent = extractError(payload, resp.status);
        return;
      }
      var dataset = payload.dataset;
      updateDatasetBadges(dataset);
      status.className = "upload-status ok";
      status.textContent = "已切换：" + dataset.name + "（" + dataset.rows + " 行 / " +
        dataset.tables.length + " 张表）";
      addSystemBubble("数据集已切换为「" + dataset.name + "」，可以直接开始提问。");
      setTimeout(closeUpload, 700);
    } catch (err) {
      status.className = "upload-status error";
      status.textContent = "上传失败：" + err.message;
    }
  }

  async function resetDataset() {
    var status = $("upload-status");
    try {
      await fetch("/api/dataset/reset", { method: "POST" });
      updateDatasetBadges(null);
      status.className = "upload-status ok";
      status.textContent = "已恢复演示数据";
      addSystemBubble("已恢复为演示数据。");
    } catch (err) {
      status.className = "upload-status error";
      status.textContent = "操作失败：" + err.message;
    }
  }

  /* ---------------------------------------------------------------- 事件绑定 */
  function bind() {
    $("submit").addEventListener("click", function () {
      submitQuestion($("question").value);
    });

    $("question").addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        submitQuestion($("question").value);
      }
    });

    $("question").addEventListener("input", function () {
      this.style.height = "auto";
      this.style.height = Math.min(this.scrollHeight, 160) + "px";
    });

    $("examples").addEventListener("click", function (event) {
      var chip = event.target.closest(".chip");
      if (!chip) return;
      submitQuestion(chip.textContent.trim());
    });

    ["welcome-upload", "btn-upload", "dataset-pill"].forEach(function (id) {
      var node = $(id);
      if (node) node.addEventListener("click", openUpload);
    });

    var inline = $("dataset-upload-inline");
    if (inline) inline.addEventListener("click", openUpload);

    $("upload-cancel").addEventListener("click", closeUpload);
    $("upload-reset").addEventListener("click", resetDataset);

    $("file-input").addEventListener("change", function () {
      if (this.files && this.files[0]) uploadFile(this.files[0]);
    });

    var dropzone = $("dropzone");
    ["dragenter", "dragover"].forEach(function (name) {
      dropzone.addEventListener(name, function (event) {
        event.preventDefault();
        dropzone.classList.add("dragging");
      });
    });
    ["dragleave", "drop"].forEach(function (name) {
      dropzone.addEventListener(name, function (event) {
        event.preventDefault();
        dropzone.classList.remove("dragging");
      });
    });
    dropzone.addEventListener("drop", function (event) {
      var file = event.dataTransfer.files && event.dataTransfer.files[0];
      if (file) uploadFile(file);
    });

    $("upload-dialog").addEventListener("click", function (event) {
      if (event.target === this) closeUpload();
    });

    window.addEventListener("resize", function () {
      state.charts.forEach(function (chart) { chart.resize(); });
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

  if (!document.getElementById("chat") || !document.getElementById("question")) {
    document.body.insertAdjacentHTML(
      "afterbegin",
      '<div style="position:fixed;left:50%;top:16px;transform:translateX(-50%);z-index:99;' +
        "padding:10px 16px;border-radius:12px;background:#fff3cd;color:#7a5b00;" +
        'font:13px/1.5 sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.12)">' +
        "页面资源是旧版本，请按 Ctrl+F5 强制刷新</div>"
    );
  } else {
    bind();
  }
})();
