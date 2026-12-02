/* 访问密钥页（独立出来，便于启用严格 CSP：不允许内联脚本/样式） */
(function () {
  const form = document.getElementById("form");
  const hasKey = form.dataset.hasKey === "1";
  const msg = document.getElementById("msg");

  function show(text, type) {
    msg.className = "msg " + (type || "");
    msg.textContent = text || "";
  }

  async function post(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Requested-With": "fetch",
      },
      body: JSON.stringify(payload),
    });
    let data = {};
    try {
      data = await res.json();
    } catch (e) {
      data = {};
    }
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || "请求失败");
    }
    return data;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("btn");
    btn.disabled = true;
    try {
      if (!hasKey) {
        const k1 = document.getElementById("key").value.trim();
        const k2 = document.getElementById("key2").value.trim();
        if (k1.length < 6) throw new Error("密钥至少 6 位");
        if (k1 !== k2) throw new Error("两次输入不一致");
        await post("/api/auth/setup", { key: k1 });
      } else {
        const k = document.getElementById("key-single").value.trim();
        if (!k) throw new Error("请输入密钥");
        await post("/api/auth/login", { key: k });
      }
      location.href = "/";
    } catch (err) {
      show(err.message, "err");
      btn.disabled = false;
    }
  });
})();
