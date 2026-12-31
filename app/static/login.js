(function () {
  "use strict";

  var form = document.getElementById("login-form");
  var errorBox = document.getElementById("login-error");
  var button = document.getElementById("login-submit");
  var shell = document.querySelector(".login-form");
  var phoneInput = document.getElementById("phone");
  var passwordInput = document.getElementById("password");

  function showError(message) {
    errorBox.textContent = message;
    errorBox.classList.remove("hidden");
    shell.classList.remove("shake");
    void shell.offsetWidth;
    shell.classList.add("shake");
  }

  function extractError(payload, status) {
    if (payload && typeof payload.detail === "string") return payload.detail;
    if (payload && Array.isArray(payload.detail)) {
      return payload.detail.map(function (item) { return item.msg || ""; }).join("；");
    }
    return "登录失败（HTTP " + status + "）";
  }

  document.querySelectorAll(".pw-toggle").forEach(function (toggle) {
    toggle.addEventListener("click", function () {
      var target = document.getElementById(toggle.dataset.target);
      var revealing = target.type === "password";
      target.type = revealing ? "text" : "password";
      toggle.textContent = revealing ? "隐藏" : "显示";
      target.focus();
    });
  });

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    errorBox.classList.add("hidden");

    var phone = phoneInput.value.replace(/\s/g, "");
    var password = passwordInput.value;
    if (!/^1[3-9]\d{9}$/.test(phone)) {
      showError("请输入正确的 11 位手机号");
      phoneInput.focus();
      return;
    }
    if (!password) {
      showError("请输入密码");
      passwordInput.focus();
      return;
    }

    button.disabled = true;
    button.textContent = "正在登录…";
    try {
      var resp = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: phone, password: password })
      });
      var payload = null;
      try { payload = await resp.json(); } catch (err) { payload = null; }

      if (!resp.ok) {
        showError(extractError(payload, resp.status));
        button.disabled = false;
        button.textContent = "登录";
        passwordInput.select();
        return;
      }
      button.textContent = "登录成功";
      window.location.replace((payload && payload.redirect) || "/");
    } catch (err) {
      showError("网络异常，请确认服务仍在运行");
      button.disabled = false;
      button.textContent = "登录";
    }
  });

  phoneInput.addEventListener("input", function () {
    phoneInput.value = phoneInput.value.replace(/\D/g, "").slice(0, 11);
    if (phoneInput.value.length === 11) passwordInput.focus();
  });
})();
