(function () {
  "use strict";

  var form = document.getElementById("register-form");
  var errorBox = document.getElementById("register-error");
  var button = document.getElementById("register-submit");
  var shell = document.querySelector(".login-form");
  var phoneInput = document.getElementById("phone");
  var passwordInput = document.getElementById("password");
  var confirmInput = document.getElementById("confirm");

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
    return "注册失败（HTTP " + status + "）";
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
    var confirmPassword = confirmInput.value;

    if (!/^1[3-9]\d{9}$/.test(phone)) {
      showError("请输入正确的 11 位手机号");
      phoneInput.focus();
      return;
    }
    if (password.length < 8) {
      showError("密码至少 8 位");
      passwordInput.focus();
      return;
    }
    if (password !== confirmPassword) {
      showError("两次输入的密码不一致");
      confirmInput.focus();
      return;
    }

    button.disabled = true;
    button.textContent = "正在注册…";
    try {
      var resp = await fetch("/api/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          phone: phone,
          password: password,
          confirm_password: confirmPassword
        })
      });
      var payload = null;
      try { payload = await resp.json(); } catch (err) { payload = null; }

      if (!resp.ok) {
        showError(extractError(payload, resp.status));
        button.disabled = false;
        button.textContent = "注册";
        return;
      }
      button.textContent = "注册成功，正在跳转…";
      window.location.replace((payload && payload.redirect) || "/login?registered=1");
    } catch (err) {
      showError("网络异常，请确认服务仍在运行");
      button.disabled = false;
      button.textContent = "注册";
    }
  });

  phoneInput.addEventListener("input", function () {
    phoneInput.value = phoneInput.value.replace(/\D/g, "").slice(0, 11);
    if (phoneInput.value.length === 11) passwordInput.focus();
  });
})();
