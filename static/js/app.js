/* ==========================================================
   极氪签到 前端逻辑（无框架、无构建）
   ========================================================== */

const state = {
  accounts: [],
  selected: new Set(),
  settings: {},
  nextRun: null,
  stats: null,
  heatmap: [],
  chartKey: "debris",
  mode: "all",
  job: null,
  timer: null,
  termFilter: "",
  termSig: "",
  drawerAcc: null,
  editingId: null,
};

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

const COLORS = { debris: "#f59e0b", walk: "#10b981", integral: "#6366f1", steps: "#0ea5e9" };
const KEY_NAME = { debris: "碎片", walk: "能量球(g)", integral: "极值", steps: "步数" };

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
    ...opts,
  });
  if (res.status === 401) {
    location.href = "/login";
    throw new Error("未验证访问密钥");
  }
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    data = { ok: false, error: "服务返回异常" };
  }
  if (!res.ok || data.ok === false) throw new Error(data.error || "请求失败");
  return data;
}

function toast(msg, type = "") {
  const t = el("div", "toast " + type, msg);
  $("#toasts").appendChild(t);
  setTimeout(() => {
    t.style.opacity = "0";
    t.style.transition = "opacity .25s";
    setTimeout(() => t.remove(), 260);
  }, 2400);
}

/* ---------------- 主题 ---------------- */

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  $("#btn-theme").textContent = theme === "dark" ? "☀️" : "🌙";
  localStorage.setItem("zeekr-theme", theme);
  if (state.stats) drawChart();
}

/* ---------------- 加载 ---------------- */

async function loadMeta() {
  const data = await api("/api/meta");
  state.accounts = data.accounts;
  state.settings = data.settings;
  state.nextRun = data.next_run;
  state.stats = data.stats;
  state.heatmap = data.heatmap;
  // 默认选中全部账号
  if (!state.selected.size) state.accounts.forEach((a) => state.selected.add(a.id));
  renderAccounts();
  renderStats(data);
  renderChart();
  renderHeatmap();
  renderSettings();
}

function renderStats(meta) {
  const s = meta.stats;
  const okAcc = s.today.accounts_ok != null ? s.today.accounts_ok : s.today.ok;
  $("#st-today").textContent = okAcc;
  $("#st-total-acc").textContent = state.accounts.length;
  $("#st-today-hint").textContent = s.today.runs
    ? `今日已执行 ${s.today.runs} 次`
    : "还没有执行记录";
  $("#st-debris").textContent = s.total.debris;
  $("#st-walk").textContent = s.total.walk;
  $("#st-integral").textContent = s.total.integral;
  $("#today-line").textContent = `${meta.now} · 共 ${state.accounts.length} 个账号 · 累计执行 ${s.total.runs} 次`;
  $("#acc-count").textContent = state.accounts.length;
}

/* ---------------- 账号列表 ---------------- */

function renderAccounts() {
  const box = $("#account-list");
  box.innerHTML = "";
  if (!state.accounts.length) {
    const empty = el("div", "hint", "还没有账号，点右上角 + 添加");
    empty.style.padding = "10px 6px";
    box.appendChild(empty);
    return;
  }
  state.accounts.forEach((a) => {
    const item = el("div", "acc" + (state.selected.has(a.id) ? " active" : ""));
    item.dataset.id = a.id;

    const av = el("div", "acc-avatar", (a.name || a.account_id || "?").slice(0, 1).toUpperCase());
    const main = el("div", "acc-main");
    main.appendChild(el("div", "acc-name", a.name || a.account_id));
    const sub = el("div", "acc-sub", `${a.account_id || "—"} · ${a.platform || "未知"}`);
    main.appendChild(sub);

    const dot = el("span", "acc-dot" + (a.last_run_at ? (a.last_ok ? " ok" : " bad") : ""));
    const tools = el("div", "acc-tools");
    const logs = el("button", "", "☰");
    logs.title = "查看该账号独立日志";
    logs.onclick = (e) => {
      e.stopPropagation();
      openAccountDrawer(a);
    };
    const edit = el("button", "", "✎");
    edit.title = "编辑";
    edit.onclick = (e) => {
      e.stopPropagation();
      openAccountModal(a);
    };
    const del = el("button", "", "🗑");
    del.title = "删除";
    del.onclick = (e) => {
      e.stopPropagation();
      removeAccount(a);
    };
    tools.appendChild(logs);
    tools.appendChild(edit);
    tools.appendChild(del);

    item.appendChild(av);
    item.appendChild(main);
    item.appendChild(dot);
    item.appendChild(tools);

    item.onclick = () => {
      if (state.selected.has(a.id)) state.selected.delete(a.id);
      else state.selected.add(a.id);
      renderAccounts();
      updateRunBtn();
    };
    item.ondblclick = () => runAccounts([a.id]);

    box.appendChild(item);
  });
  updateRunBtn();
}

function updateRunBtn() {
  const n = state.selected.size;
  const btn = $("#btn-run-sel");
  btn.textContent = n ? `执行选中账号（${n}）` : "执行选中账号";
  btn.disabled = n === 0;
  $("#btn-run-all").disabled = state.accounts.length === 0;
}

/* ---------------- 账号增删改 ---------------- */

function openAccountModal(acc) {
  state.editingId = acc ? acc.id : null;
  state.accTab = acc ? "token" : "sms";
  $("#acc-modal-title").textContent = acc ? "编辑账号" : "添加账号";
  $("#acc-name").value = acc ? acc.name : "";
  $("#acc-token").value = "";
  $("#acc-token").placeholder = acc
    ? "留空表示不修改 Token"
    : "粘贴 Bearer eyJhbGciOi... （会自动去掉引号/空格/零宽字符）";
  $("#sms-name").value = "";
  $("#sms-phone").value = "";
  $("#sms-code").value = "";
  setSmsStatus("");
  $("#acc-tabs").style.display = acc ? "none" : "flex";
  setAccTab(state.accTab);
  const pv = $("#token-preview");
  pv.className = "token-preview";
  pv.textContent = "";
  $("#modal-account").classList.add("show");
  setTimeout(() => {
    if (!acc) $("#sms-phone").focus();
    else $("#acc-name").focus();
  }, 60);
}

function setAccTab(tab) {
  state.accTab = tab;
  $$("#acc-tabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $("#pane-sms").hidden = tab !== "sms";
  $("#pane-token").hidden = tab !== "token";
  $("#btn-sms-login").style.display = tab === "sms" ? "" : "none";
  $("#btn-save-acc").style.display = tab === "token" ? "" : "none";
}

function setSmsStatus(text, type = "") {
  const n = $("#sms-status");
  n.className = "sms-status " + type;
  n.textContent = text || "";
}

function readPhone() {
  return $("#sms-phone").value.replace(/[\s-]/g, "");
}

/* 发送验证码（60 秒倒计时） */
let smsDeviceId = "";
let smsParamId = "";
$("#btn-send-code").onclick = async () => {
  const phone = readPhone();
  if (!/^1[3-9]\d{9}$/.test(phone)) {
    setSmsStatus("请填写 11 位手机号", "err");
    return;
  }
  const btn = $("#btn-send-code");
  btn.disabled = true;
  btn.textContent = "发送中…";
  try {
    const d = await api("/api/login/send", {
      method: "POST",
      body: JSON.stringify({ phone }),
    });
    smsDeviceId = d.device_id || "";
    smsParamId = d.param_id || "";
    setSmsStatus("验证码已发送，请查收短信", "ok");
    let n = 60;
    const tick = () => {
      if (n <= 0) {
        btn.disabled = false;
        btn.textContent = "重新获取";
        return;
      }
      btn.textContent = n + "s";
      n -= 1;
      setTimeout(tick, 1000);
    };
    tick();
    $("#sms-code").focus();
  } catch (e) {
    setSmsStatus(e.message, "err");
    btn.disabled = false;
    btn.textContent = "获取验证码";
  }
};

/* 用验证码登录并添加账号 */
$("#btn-sms-login").onclick = async () => {
  const phone = readPhone();
  const code = $("#sms-code").value.trim();
  if (!/^1[3-9]\d{9}$/.test(phone)) {
    setSmsStatus("请填写 11 位手机号", "err");
    return;
  }
  if (!/^\d{4,8}$/.test(code)) {
    setSmsStatus("请填写短信验证码（一般是 4~6 位）", "err");
    return;
  }
  const btn = $("#btn-sms-login");
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "登录中…";
  setSmsStatus("正在登录…", "info");
  try {
    const d = await api("/api/login/verify", {
      method: "POST",
      body: JSON.stringify({
        phone,
        code,
        name: $("#sms-name").value.trim(),
        device_id: smsDeviceId,
        param_id: smsParamId,
      }),
    });
    state.selected.add(d.account.id);
    closeModals();
    await loadMeta();
    await loadHistory();
    toast(d.msg || "登录成功", "ok");
    if (d.check && !d.check.ok) {
      toast("Token 自检未通过：" + (d.check.msg || ""), "err");
    }
  } catch (e) {
    setSmsStatus(e.message, "err");
    btn.disabled = false;
    btn.textContent = old;
  }
};

$$("#acc-tabs .tab").forEach((b) => {
  b.onclick = () => setAccTab(b.dataset.tab);
});

$("#sms-phone").addEventListener("input", () => {
  const v = readPhone();
  if (v.length === 11) $("#sms-code").focus();
});

let previewTimer = null;
$("#acc-token").addEventListener("input", () => {
  clearTimeout(previewTimer);
  const token = $("#acc-token").value.trim();
  const pv = $("#token-preview");
  if (!token) {
    pv.className = "token-preview";
    return;
  }
  previewTimer = setTimeout(async () => {
    try {
      const d = await api("/api/accounts/preview", {
        method: "POST",
        body: JSON.stringify({ token }),
      });
      const parts = [
        ["账号 ID", d.account_id || "解析失败"],
        ["昵称", d.nickname || "—"],
        ["签发平台", d.platform || "未知"],
        ["有效期", `${d.exp_text}（剩余 ${d.days_left} 天）`],
      ];
      pv.innerHTML = parts
        .map(([k, v]) => `<span class="k">${k}</span> <span class="v">${escapeHtml(String(v))}</span>`)
        .join(" · ");
      pv.className = "token-preview show" + (d.has_device ? "" : " bad");
      if (!d.has_device) pv.innerHTML += "<br><span class='k'>缺少设备 ID，签到会失败</span>";
    } catch (e) {
      pv.textContent = e.message;
      pv.className = "token-preview show bad";
    }
  }, 350);
});

async function saveAccount() {
  const name = $("#acc-name").value.trim();
  const token = $("#acc-token").value.trim();
  try {
    if (state.editingId) {
      const payload = { name };
      if (token) payload.token = token;
      const d = await api(`/api/accounts/${state.editingId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      const idx = state.accounts.findIndex((x) => x.id === d.account.id);
      if (idx >= 0) state.accounts[idx] = d.account;
      toast("已保存", "ok");
    } else {
      const d = await api("/api/accounts", {
        method: "POST",
        body: JSON.stringify({ name, token }),
      });
      state.accounts.push(d.account);
      state.selected.add(d.account.id);
      toast("账号已添加", "ok");
    }
    closeModals();
    await loadMeta();
    await loadHistory();
  } catch (e) {
    toast(e.message, "err");
  }
}

async function removeAccount(acc) {
  if (!confirm(`删除账号「${acc.name || acc.account_id}」？历史记录会保留。`)) return;
  try {
    await api(`/api/accounts/${acc.id}`, { method: "DELETE" });
    state.accounts = state.accounts.filter((x) => x.id !== acc.id);
    state.selected.delete(acc.id);
    renderAccounts();
    await loadMeta();
    toast("已删除");
  } catch (e) {
    toast(e.message, "err");
  }
}

/* ---------------- 执行 ---------------- */

function collectParams() {
  return {
    mode: state.mode,
    steps: $("#steps-input").value.trim(),
    poll: $("#poll-input").checked,
  };
}

async function runAccounts(ids) {
  if (state.job) {
    toast("正在执行中，请稍候");
    return;
  }
  const params = collectParams();
  try {
    const d = await api("/api/run", {
      method: "POST",
      body: JSON.stringify({ account_ids: ids, ...params }),
    });
    startJob(d.job_id);
  } catch (e) {
    toast(e.message, "err");
  }
}

function startJob(jobId) {
  clearTerminal();
  state.termFilter = "";
  state.termSig = "";
  $("#term-filter").innerHTML = "";
  state.job = { id: jobId, cursor: 0 };
  setRunState("running");
  state.timer = setInterval(pollJob, 700);
  pollJob();
}

async function pollJob() {
  if (!state.job) return;
  try {
    const d = await api(`/api/jobs/${state.job.id}?since=${state.job.cursor}`);
    d.lines.forEach(appendLine);
    state.job.cursor = d.cursor;
    if (d.items) {
      const names = d.items.filter((it) => it.status !== "skipped").map((it) => it.name);
      const sig = names.join("|");
      if (sig !== state.termSig) {
        state.termSig = sig;
        renderTermFilter(names);
        applyTermFilter();
      }
      d.items.forEach((it) => {
        if (it.status === "running") markAccountRunning(it.account_id, true);
        else markAccountRunning(it.account_id, false);
      });
    }
    if (d.status === "done") {
      clearInterval(state.timer);
      state.timer = null;
      state.job = null;
      setRunState("done");
      toast("执行完成", "ok");
      await refreshAll();
      setTimeout(() => setRunState("idle"), 2500);
    }
  } catch (e) {
    clearInterval(state.timer);
    state.timer = null;
    state.job = null;
    setRunState("idle");
    toast(e.message, "err");
  }
}

function markAccountRunning(accId, running) {
  const node = document.querySelector(`.acc[data-id="${accId}"] .acc-dot`);
  if (!node) return;
  if (running) node.className = "acc-dot run";
  else {
    const acc = state.accounts.find((a) => a.id === accId);
    node.className = "acc-dot" + (acc && acc.last_ok ? " ok" : " bad");
  }
}

function setRunState(s) {
  const b = $("#run-state");
  b.className = "badge";
  if (s === "running") {
    b.textContent = "执行中";
    b.classList.add("running");
    $("#btn-run-sel").disabled = true;
    $("#btn-run-all").disabled = true;
  } else if (s === "done") {
    b.textContent = "已完成";
    b.classList.add("done");
    $("#btn-run-sel").disabled = false;
    $("#btn-run-all").disabled = false;
    updateRunBtn();
  } else {
    b.textContent = "空闲";
    updateRunBtn();
  }
}

/* ---------------- 终端 ---------------- */

function clearTerminal() {
  const t = $("#terminal");
  t.innerHTML = "";
}

function appendLine(line) {
  const t = $("#terminal");
  const empty = t.querySelector(".term-empty");
  if (empty) empty.remove();
  const row = el("div", "line " + (line.level || "info"));
  row.dataset.acc = line.acc || "";
  if (state.termFilter && line.acc !== state.termFilter) row.classList.add("filtered-out");
  row.appendChild(el("span", "ts", line.t || ""));
  if (line.acc) row.appendChild(el("span", "acc", "[" + line.acc + "]"));
  row.appendChild(el("span", "msg", line.text));
  t.appendChild(row);
  if (t.childElementCount > 800) t.removeChild(t.firstChild);
  t.scrollTop = t.scrollHeight;
}

/* ---------------- 图表 ---------------- */

function renderChart() {
  drawChart();
  const key = state.chartKey;
  const series = state.stats.series;
  const vals = series.map((d) => d[key]);
  const sum = vals.reduce((a, b) => a + b, 0);
  const max = Math.max(...vals, 0);
  const maxDay = series[vals.indexOf(max)];
  const foot = $("#chart-foot");
  foot.innerHTML = "";
  const items = [
    ["总计", sum.toLocaleString()],
    ["日均", (sum / series.length).toFixed(1)],
    ["最高", `${max.toLocaleString()}${maxDay && max > 0 ? " (" + maxDay.day.slice(5) + ")" : ""}`],
  ];
  items.forEach(([k, v]) => {
    const s = el("span", "", k + "：");
    const b = el("b", "", v);
    s.appendChild(b);
    foot.appendChild(s);
  });
}

function drawChart() {
  const wrap = $("#chart");
  if (!wrap || !state.stats) return;
  const W = Math.max(wrap.clientWidth || 560, 320);
  const H = Math.max(wrap.clientHeight || 238, 200);
  const padL = 40, padR = 14, padT = 16, padB = 26;
  const series = state.stats.series;
  const key = state.chartKey;
  const vals = series.map((d) => d[key]);
  const rawMax = Math.max(...vals, 0);

  if (rawMax <= 0) {
    wrap.innerHTML =
      `<svg viewBox="0 0 ${W} ${H}" xmlns="http://www.w3.org/2000/svg">` +
      `<text x="${W / 2}" y="${H / 2 - 6}" text-anchor="middle" fill="var(--text-3)" font-size="13">暂无执行数据</text>` +
      `<text x="${W / 2}" y="${H / 2 + 16}" text-anchor="middle" fill="var(--text-3)" font-size="11">跑一次签到后这里会出现趋势</text>` +
      `</svg>`;
    return;
  }

  const step = niceStep(rawMax / 4);
  const maxY = Math.ceil(rawMax / step) * step;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;
  const slot = innerW / series.length;
  const bw = Math.min(26, slot * 0.56);

  let svg = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">`;

  // 网格 + y 轴
  for (let i = 0; i <= 4; i++) {
    const v = (maxY / 4) * i;
    const y = padT + innerH - (v / maxY) * innerH;
    svg += `<line class="grid-line" x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}"/>`;
    svg += `<text class="axis-text" x="${padL - 8}" y="${y + 3}" text-anchor="end">${fmtNum(v)}</text>`;
  }

  // 柱子 + x 轴
  const color = COLORS[key];
  series.forEach((d, i) => {
    const v = d[key];
    const h = (v / maxY) * innerH;
    const x = padL + slot * i + (slot - bw) / 2;
    const y = padT + innerH - h;
    if (v > 0) {
      svg += `<rect class="bar" x="${x}" y="${y}" width="${bw}" height="${Math.max(h, 2)}" rx="3" fill="${color}"><title>${d.day} · ${KEY_NAME[key]} ${v}</title></rect>`;
    } else {
      svg += `<rect x="${x}" y="${padT + innerH - 2}" width="${bw}" height="2" rx="1" fill="var(--border-strong)"/>`;
    }
    if (i % 2 === 0) {
      svg += `<text class="axis-text" x="${x + bw / 2}" y="${H - 8}" text-anchor="middle">${d.day.slice(5)}</text>`;
    }
  });

  svg += `</svg>`;
  wrap.innerHTML = svg;
}

function niceStep(raw) {
  if (raw <= 1) return 1;
  const exp = Math.floor(Math.log10(raw));
  const base = Math.pow(10, exp);
  const n = raw / base;
  let m = 1;
  if (n > 5) m = 10;
  else if (n > 2) m = 5;
  else if (n > 1) m = 2;
  return m * base;
}

function fmtNum(v) {
  if (v >= 10000) return (v / 1000).toFixed(0) + "k";
  return String(Math.round(v));
}

/* ---------------- 热力图 ---------------- */

function renderHeatmap() {
  const box = $("#heatmap");
  box.innerHTML = "";
  const days = state.heatmap;
  if (!days.length) return;
  const first = new Date(days[0].day + "T00:00:00");
  const offset = (first.getDay() + 6) % 7; // 周一为第一行
  for (let i = 0; i < offset; i++) {
    const pad = el("i");
    pad.style.visibility = "hidden";
    box.appendChild(pad);
  }
  days.forEach((d) => {
    const cell = el("i");
    const lvl = d.ok === 0 && d.runs === 0 ? 0 : d.ok === 0 ? "err" : d.ok >= 3 ? 4 : d.ok;
    if (lvl) cell.className = lvl === "err" ? "err" : "lv" + lvl;
    cell.title = `${d.day} · 执行 ${d.runs} 次，成功 ${d.ok} 次`;
    box.appendChild(cell);
  });
}

/* ---------------- 历史 ---------------- */

async function loadHistory() {
  const tbody = $("#history-body");
  try {
    const d = await api("/api/history?limit=25");
    tbody.innerHTML = "";
    if (!d.runs.length) {
      const tr = el("tr");
      const td = el("td", "empty", "还没有执行记录，先跑一次吧");
      td.colSpan = 9;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }
    d.runs.forEach((r) => {
      const tr = el("tr");
      tr.appendChild(el("td", "", r.started_at || "—"));
      tr.appendChild(el("td", "", r.account_name || "—"));
      const m = el("td");
      m.appendChild(el("span", "pill mode", { all: "全流程", sign: "只签到", claim: "只领取" }[r.mode] || r.mode));
      tr.appendChild(m);
      tr.appendChild(el("td", "num", r.steps || "—"));
      tr.appendChild(el("td", "num", r.debris));
      tr.appendChild(el("td", "num", r.walk_val));
      tr.appendChild(el("td", "num", r.integral_val));
      const st = el("td");
      st.appendChild(el("span", "pill " + (r.ok ? "ok" : "bad"), r.ok ? "成功" : "失败"));
      tr.appendChild(st);
      const op = el("td");
      const btn = el("button", "link-btn", "日志");
      btn.onclick = () => showRunDetail(r.id);
      op.appendChild(btn);
      tr.appendChild(op);
      tbody.appendChild(tr);
    });
  } catch (e) {
    /* 忽略 */
  }
}

async function showRunDetail(runId) {
  const box = $("#run-detail-log");
  box.innerHTML = "";
  try {
    const d = await api(`/api/history/${runId}`);
    $("#run-modal-title").textContent = `${d.run.account_name} · ${d.run.started_at} · ${d.run.summary}`;
    (d.run.lines || []).forEach((l) => {
      const row = el("div", "line " + (l.level || "info"));
      row.appendChild(el("span", "ts", l.t || ""));
      row.appendChild(el("span", "msg", l.text));
      box.appendChild(row);
    });
    if (!d.run.lines || !d.run.lines.length) box.textContent = "（这次执行没有保存日志）";
    $("#modal-run").classList.add("show");
  } catch (e) {
    toast(e.message, "err");
  }
}

async function refreshAll() {
  const meta = await api("/api/meta");
  state.accounts = meta.accounts;
  state.stats = meta.stats;
  state.heatmap = meta.heatmap;
  state.settings = meta.settings;
  state.nextRun = meta.next_run;
  renderSettings();
  renderAccounts();
  renderStats(meta);
  renderChart();
  renderHeatmap();
  loadHistory();
}

/* ---------------- 账号独立日志抽屉 ---------------- */

const MODE_NAME = { all: "全流程", sign: "只签到", claim: "只领取" };

async function openAccountDrawer(acc) {
  state.drawerAcc = acc;
  $("#drawer-name").textContent = acc.name || acc.account_id;
  $("#drawer-sub").textContent =
    `${acc.account_id} · ${acc.platform || "未知"} · Token 剩余 ${acc.days_left} 天`;
  $("#drawer-stats").innerHTML = "";
  $("#drawer-runs").innerHTML = "";
  $("#drawer-count").textContent = "";
  $("#acc-drawer").classList.add("show");
  $("#drawer-mask").classList.add("show");

  try {
    const [h, s] = await Promise.all([
      api(`/api/history?account_id=${acc.id}&limit=40`),
      api(`/api/accounts/${acc.id}/stats`),
    ]);
    const runs = h.runs || [];
    const st = s.stats || {};

    const cell = (label, value) => {
      const d = el("div", "ds");
      d.appendChild(el("b", "", String(value)));
      d.appendChild(el("span", "", label));
      return d;
    };
    const box = $("#drawer-stats");
    box.appendChild(cell("累计碎片", st.debris || 0));
    box.appendChild(cell("累计能量球", st.walk || 0));
    box.appendChild(cell("累计极值", st.integral || 0));

    const rate = st.runs ? Math.round((st.ok / st.runs) * 100) : 0;
    $("#drawer-count").textContent = st.runs
      ? `${st.runs} 次 · 成功 ${st.ok}（${rate}%）`
      : "";

    if (!runs.length) {
      $("#drawer-runs").appendChild(el("div", "drawer-empty", "这个账号还没有执行记录"));
      return;
    }
    runs.forEach((r) => {
      const row = el("div", "run-item");
      const main = el("div", "ri-main");
      main.appendChild(el("div", "ri-time", r.started_at || "—"));
      main.appendChild(
        el("div", "ri-sub", `${MODE_NAME[r.mode] || r.mode} · ${r.summary || ""}`)
      );
      const right = el("div", "ri-right");
      right.appendChild(el("span", "pill " + (r.ok ? "ok" : "bad"), r.ok ? "成功" : "失败"));
      right.appendChild(
        el(
          "div",
          "ri-nums",
          `碎片${r.debris} · 球${r.walk_val} · 极${r.integral_val}`
        )
      );
      row.appendChild(main);
      row.appendChild(right);
      row.onclick = () => showRunDetail(r.id);
      $("#drawer-runs").appendChild(row);
    });
  } catch (e) {
    $("#drawer-runs").appendChild(el("div", "drawer-empty", "加载失败：" + e.message));
  }
}

function closeDrawer() {
  $("#acc-drawer").classList.remove("show");
  $("#drawer-mask").classList.remove("show");
  state.drawerAcc = null;
}

/* ---------------- 终端按账号筛选 ---------------- */

function applyTermFilter() {
  $$("#terminal .line").forEach((n) => {
    n.classList.toggle(
      "filtered-out",
      !!state.termFilter && n.dataset.acc !== state.termFilter
    );
  });
}

function renderTermFilter(names) {
  const box = $("#term-filter");
  const uniq = Array.from(new Set(names || []));
  if (uniq.length <= 1) {
    box.innerHTML = "";
    state.termFilter = "";
    return;
  }
  box.innerHTML = "";
  const add = (label, val) => {
    const b = el("button", "chip" + (state.termFilter === val ? " active" : ""), label);
    b.onclick = () => {
      state.termFilter = val;
      renderTermFilter(names);
      applyTermFilter();
    };
    box.appendChild(b);
  };
  add("全部", "");
  uniq.forEach((n) => add(n, n));
}

/* ---------------- 设置 ---------------- */

function renderSettings() {
  const s = state.settings || {};
  $("#sched-enabled").checked = !!s.schedule_enabled;
  $("#sched-start").value = s.window_start || "07:00";
  $("#sched-end").value = s.window_end || "09:00";
  $("#sched-delay").value = s.claim_delay || 10;
  $("#wxpusher-enabled").checked = !!s.notify;
  $("#wxpusher-spt").value = "";
  $("#wxpusher-spt").placeholder = s.wxpusher_configured ? "已保存，留空保留原 SPT" : "SPT_...";
  renderSchedChip();
  updateSchedPreview();
}

function shortTime(iso) {
  const m = String(iso || "").match(/^\d{4}-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
  return m ? `${m[1]}-${m[2]} ${m[3]}:${m[4]}` : String(iso || "");
}

function renderSchedChip() {
  const s = state.settings || {};
  const on = !!s.schedule_enabled;
  const chip = $("#sched-chip");
  chip.classList.toggle("on", on);
  let text = "定时未开启";
  if (on) {
    const next = (state.nextRun && state.nextRun.main) || s.next_main_at;
    text = next ? "下次 " + shortTime(next) : "定时已开启";
  }
  $("#sched-text").textContent = text;
}

function updateSchedPreview() {
  const box = $("#sched-preview");
  const on = $("#sched-enabled").checked;
  if (!on) {
    box.innerHTML = "未开启，只会在手动点击时执行。";
    return;
  }
  const s = state.settings || {};
  const next = (state.nextRun && state.nextRun.main) || s.next_main_at;
  const delay = Number($("#sched-delay").value || 10);
  box.innerHTML = next
    ? `下次执行：<b>${shortTime(next)}</b>，之后 <b>+${delay} 分钟</b>自动补领一次`
    : `每天 <b>${$("#sched-start").value} ~ ${$("#sched-end").value}</b> 之间随机执行一次`;
}

async function saveSettings() {
  const patch = {
    schedule_enabled: $("#sched-enabled").checked,
    window_start: $("#sched-start").value,
    window_end: $("#sched-end").value,
    claim_delay: Number($("#sched-delay").value || 10),
    notify: $("#wxpusher-enabled").checked,
  };
  for (const key of Object.keys(patch)) {
    if (patch[key] === state.settings[key]) delete patch[key];
  }
  const spt = $("#wxpusher-spt").value.trim();
  if (spt) patch.wxpusher_spt = spt;
  try {
    const d = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify(patch),
    });
    state.settings = d.settings;
    const meta = await api("/api/meta");
    state.nextRun = meta.next_run;
    state.settings = meta.settings;
    renderSettings();
    closeModals();
    toast("设置已保存", "ok");
  } catch (e) {
    toast(e.message, "err");
  }
}

/* ---------------- 弹窗 ---------------- */

function closeModals() {
  $$(".modal-mask").forEach((m) => m.classList.remove("show"));
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ---------------- 事件绑定 ---------------- */

$("#btn-add").onclick = () => openAccountModal(null);
$("#btn-save-acc").onclick = saveAccount;
$("#btn-settings").onclick = () => {
  renderSettings();
  $("#modal-settings").classList.add("show");
};
$("#btn-save-settings").onclick = saveSettings;
$("#btn-test-wxpusher").onclick = async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const d = await api("/api/settings/wxpusher/test", {
      method: "POST",
      body: JSON.stringify({ wxpusher_spt: $("#wxpusher-spt").value.trim() }),
    });
    toast(d.msg, "ok");
  } catch (e) {
    toast(e.message, "err");
  } finally {
    button.disabled = false;
  }
};
["#sched-enabled", "#sched-start", "#sched-end", "#sched-delay"].forEach((sel) => {
  const node = $(sel);
  if (!node) return;
  node.addEventListener("change", updateSchedPreview);
  node.addEventListener("input", updateSchedPreview);
});
$("#btn-refresh").onclick = refreshAll;
$("#btn-change-key").onclick = async () => {
  const old = $("#key-old").value.trim();
  const nw = $("#key-new").value.trim();
  if (!old) return toast("请填写原密钥", "err");
  if (nw.length < 6) return toast("新密钥至少 6 位", "err");
  try {
    await api("/api/auth/change", {
      method: "POST",
      body: JSON.stringify({ old, new: nw }),
    });
    $("#key-old").value = "";
    $("#key-new").value = "";
    toast("访问密钥已修改", "ok");
  } catch (e) {
    toast(e.message, "err");
  }
};

$("#btn-logout").onclick = async () => {
  if (!confirm("退出登录？下次进入需要重新输入访问密钥。")) return;
  try {
    await fetch("/api/auth/logout", {
      method: "POST",
      headers: { "X-Requested-With": "fetch" },
    });
  } catch (e) {}
  location.href = "/login";
};
$("#btn-clear-log").onclick = clearTerminal;

$("#btn-run-all").onclick = () => runAccounts(state.accounts.map((a) => a.id));
$("#btn-run-sel").onclick = () => runAccounts(Array.from(state.selected));

$$("#mode-seg button").forEach((b) => {
  b.onclick = () => {
    $$("#mode-seg button").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.mode = b.dataset.mode;
  };
});

$$("[data-steps]").forEach((b) => {
  b.onclick = () => {
    $("#steps-input").value = b.dataset.steps === "off" ? "off" : b.dataset.steps;
  };
});

$$("#chart-seg button").forEach((b) => {
  b.onclick = () => {
    $$("#chart-seg button").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.chartKey = b.dataset.key;
    renderChart();
  };
});

$$("[data-close]").forEach((b) => (b.onclick = closeModals));
$("#drawer-close").onclick = closeDrawer;
$("#drawer-mask").onclick = closeDrawer;
$$(".modal-mask").forEach((m) => {
  m.addEventListener("click", (e) => {
    if (e.target === m) closeModals();
  });
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeModals();
    closeDrawer();
  }
});

$("#btn-theme").onclick = () => {
  const cur = document.documentElement.getAttribute("data-theme");
  applyTheme(cur === "dark" ? "light" : "dark");
};

window.addEventListener("resize", () => {
  clearTimeout(window.__rz);
  window.__rz = setTimeout(drawChart, 160);
});

/* ---------------- 启动 ---------------- */

(async function init() {
  applyTheme(localStorage.getItem("zeekr-theme") || "light");
  try {
    await loadMeta();
    await loadHistory();
    setRunState("idle");
  } catch (e) {
    toast("加载失败：" + e.message, "err");
  }
})();
