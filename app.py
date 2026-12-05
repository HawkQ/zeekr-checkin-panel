# -*- coding: utf-8 -*-
"""极氪签到

启动：
    python app.py
然后浏览器打开 http://127.0.0.1:8000
"""

import os
import random
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, render_template, request, session

from zeekr import auth, runner, security, store, wxpusher
from zeekr.core import fetch_app_version
from zeekr.crypto import (
    CST,
    clean_token,
    cst_day,
    now_cst,
    parse_token,
    ts_to_cst_str,
)

app = Flask(__name__, static_folder="static", template_folder="templates")
store.init()


def _boot_secret():
    """会话签名密钥：首次启动生成，存在本地库里，重启后登录态不丢。"""
    value = store.get_kv("session_secret")
    if not value:
        value = secrets.token_hex(32)
        store.set_kv("session_secret", value)
    return value


app.secret_key = _boot_secret()
app.permanent_session_lifetime = timedelta(days=30)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=512 * 1024,  # 请求体上限，挡超大 body
)
# 放在 HTTPS 反向代理之后时置 COOKIE_SECURE=1，会话 Cookie 将只在 HTTPS 下发送
if os.environ.get("COOKIE_SECURE", "").lower() in ("1", "true", "yes", "on"):
    app.config["SESSION_COOKIE_SECURE"] = True

SESSION_MAX_AGE = 30 * 86400
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

_limiter = security.Limiter()
PUBLIC_PATHS = {"/login", "/api/auth/state", "/api/auth/login", "/api/auth/setup"}

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self'; font-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def _client_ip():
    return request.headers.get("X-Real-IP") or request.remote_addr or "-"


def _same_origin():
    """跨站请求判定：有 Origin/Referer 时，主机必须与当前 Host 一致。"""
    host = request.host
    for header in ("Origin", "Referer"):
        value = request.headers.get(header)
        if not value:
            continue
        try:
            if urlparse(value).netloc and urlparse(value).netloc != host:
                return False
        except Exception:
            return False
    return True


def _csrf_ok():
    """写操作必须带自定义头；跨站表单无法设置自定义头，天然被挡。"""
    # 自定义头无法被跨站表单伪造（跨域要带这个头必须过 CORS 预检，而服务端不允许跨域）
    return _same_origin() and request.headers.get("X-Requested-With") == "fetch"


@app.before_request
def guard():
    path = request.path

    # 1) 写操作先过 CSRF/来源校验（放最前，未登录也不该被跨站调用）
    if request.method in MUTATING and path.startswith("/api/"):
        if not _csrf_ok():
            return jsonify({"ok": False, "error": "请求来源不被允许"}), 403

    # 2) 静态资源与登录页放行
    if path.startswith("/static/") or path in PUBLIC_PATHS:
        return None

    # 3) 会话校验（含过期）
    authed_at = session.get("authed_at") or 0
    if session.get("authed") and (time.time() - float(authed_at) <= SESSION_MAX_AGE):
        return None
    session.clear()

    if path.startswith("/api/"):
        return jsonify({"ok": False, "error": "unauthorized", "need_login": True}), 401
    return redirect("/login")


# ---------------- 工具 ----------------

def account_public(row):
    info = parse_token(row.get("token") or "")
    device_id = row.get("device_id") or ""
    return {
        "id": row["id"],
        "name": row.get("name") or "",
        "account_id": row.get("account_id") or info["account_id"],
        "nickname": row.get("nickname") or info["nickname"],
        "platform": row.get("platform") or info["source_platform"],
        "exp_ms": row.get("exp_ms") or info["exp_ms"],
        "exp_text": ts_to_cst_str(row.get("exp_ms") or info["exp_ms"]),
        "days_left": info["days_left"],
        "token_valid": bool(clean_token(row.get("token") or "")),
        "login_method": "sms" if device_id else "token",
        "created_at": row.get("created_at") or "",
        "last_run_at": row.get("last_run_at") or "",
        "last_ok": int(row.get("last_ok") or 0),
    }


def fail(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


# ---------------- 访问密钥 ----------------

@app.get("/login")
def login_page():
    return render_template("login.html", has_key=bool(store.get_kv("access_salt")))


@app.get("/api/auth/state")
def api_auth_state():
    return jsonify(
        {
            "ok": True,
            "has_key": bool(store.get_kv("access_salt")),
            "authed": bool(session.get("authed")),
        }
    )


@app.post("/api/auth/setup")
def api_auth_setup():
    """首次使用：设置访问密钥（只能设一次）。"""
    if store.get_kv("access_salt"):
        return fail("已经设置过访问密钥", 409)
    body = request.get_json(silent=True) or {}
    key = security.text(body.get("key"), 128)
    if len(key) < security.MIN_LEN:
        return fail("密钥至少 %d 位" % security.MIN_LEN)
    salt, digest = security.hash_key(key)
    store.set_kv("access_salt", salt)
    store.set_kv("access_digest", digest)
    session.clear()
    session.permanent = True
    session["authed"] = True
    session["authed_at"] = time.time()
    return jsonify({"ok": True, "msg": "访问密钥已设置"})


@app.post("/api/auth/login")
def api_auth_login():
    ip = _client_ip()
    wait = _limiter.blocked_for(ip)
    if wait:
        return fail("尝试次数过多，请 %d 秒后再试" % wait, 429)

    body = request.get_json(silent=True) or {}
    key = security.text(body.get("key"), 128)
    salt = store.get_kv("access_salt") or ""
    digest = store.get_kv("access_digest") or ""
    if not salt:
        return fail("还没有设置访问密钥", 400)

    time.sleep(0.35)  # 固定延迟，拖慢脚本化枚举
    if not key or not security.verify_key(key, salt, digest):
        delay = _limiter.fail(ip)
        msg = "密钥不对，已锁定 %d 秒" % delay if delay else "密钥不对"
        return fail(msg, 401)

    _limiter.ok(ip)
    session.clear()  # 防会话固定
    session.permanent = True
    session["authed"] = True
    session["authed_at"] = time.time()
    return jsonify({"ok": True})


@app.post("/api/auth/change")
def api_auth_change():
    body = request.get_json(silent=True) or {}
    old = security.text(body.get("old"), 128)
    new = security.text(body.get("new"), 128)
    salt = store.get_kv("access_salt") or ""
    digest = store.get_kv("access_digest") or ""
    if not security.verify_key(old, salt, digest):
        return fail("原密钥不对", 401)
    if len(new) < security.MIN_LEN:
        return fail("新密钥至少 %d 位" % security.MIN_LEN)
    new_salt, new_digest = security.hash_key(new)
    store.set_kv("access_salt", new_salt)
    store.set_kv("access_digest", new_digest)
    return jsonify({"ok": True, "msg": "已修改"})


@app.post("/api/auth/logout")
def api_auth_logout():
    session.clear()
    return jsonify({"ok": True})


# ---------------- 页面 ----------------

@app.route("/")
def index():
    return render_template("index.html")


@app.after_request
def harden(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(404)
def not_found(_e):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "not found"}), 404
    return redirect("/login")


@app.errorhandler(413)
def too_large(_e):
    return jsonify({"ok": False, "error": "请求体过大"}), 413


@app.errorhandler(500)
def server_error(_e):
    # 不把堆栈/内部信息吐给前端
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "服务内部错误"}), 500
    return "服务内部错误", 500


# ---------------- 账号 ----------------

@app.get("/api/accounts")
def api_accounts():
    return jsonify({"ok": True, "accounts": [account_public(r) for r in store.list_accounts()]})


@app.post("/api/accounts")
def api_add_account():
    body = request.get_json(silent=True) or {}
    token = clean_token(security.text(body.get("token"), 4096))
    if not token:
        return fail("Token 格式不对：需要 Bearer eyJ... 三段式 JWT")
    info = parse_token(token)
    if not info["account_id"]:
        return fail("这个 Token 里解析不到 accountId，可能复制不完整")
    exists = [a for a in store.list_accounts() if (a.get("account_id") or "") == info["account_id"]]
    if exists:
        return fail("该账号已存在（ID %s），请直接编辑原账号" % info["account_id"], 409)
    name = security.text(body.get("name"), 40) or info["nickname"] or info["account_id"][-6:]
    acc_id = store.add_account(name, token, info)
    row = store.get_account(acc_id)
    return jsonify({"ok": True, "account": account_public(row)})


@app.patch("/api/accounts/<int:acc_id>")
def api_update_account(acc_id):
    row = store.get_account(acc_id)
    if not row:
        return fail("账号不存在", 404)
    body = request.get_json(silent=True) or {}
    name = security.text(body.get("name"), 40) if body.get("name") is not None else None
    token = body.get("token")
    if token is not None:
        token = clean_token(security.text(token, 4096))
        if not token:
            return fail("Token 格式不对：需要 Bearer eyJ... 三段式 JWT")
        info = parse_token(token)
        if not info["account_id"]:
            return fail("这个 Token 里解析不到 accountId")
        store.update_account(acc_id, name=name, token=token, meta=info)
    elif name is not None:
        store.update_account(acc_id, name=name)
    return jsonify({"ok": True, "account": account_public(store.get_account(acc_id))})


@app.get("/api/accounts/<int:acc_id>/stats")
def api_account_stats(acc_id):
    if not store.get_account(acc_id):
        return fail("账号不存在", 404)
    return jsonify({"ok": True, "stats": store.account_stats(acc_id)})


@app.delete("/api/accounts/<int:acc_id>")
def api_delete_account(acc_id):
    store.delete_account(acc_id)
    return jsonify({"ok": True})


@app.post("/api/accounts/preview")
def api_preview_token():
    """添加账号前先解析一下，给前端预览账号 ID / 有效期。"""
    body = request.get_json(silent=True) or {}
    token = clean_token(body.get("token"))
    if not token:
        return fail("Token 格式不对")
    info = parse_token(token)
    return jsonify(
        {
            "ok": True,
            "account_id": info["account_id"],
            "nickname": info["nickname"],
            "platform": info["source_platform"],
            "exp_text": ts_to_cst_str(info["exp_ms"]),
            "days_left": info["days_left"],
            "has_device": bool(info["device_id"]),
        }
    )


# ---------------- 手机号验证码登录 ----------------

@app.post("/api/login/send")
def api_login_send():
    body = request.get_json(silent=True) or {}
    phone, region = auth.normalize_phone(security.digits(body.get("phone"), 15))
    if not phone.isdigit() or not (6 <= len(phone) <= 15):
        return fail("手机号格式不对，请填 11 位大陆手机号")
    res = auth.send_sms(phone, region)
    if not res.get("ok"):
        return jsonify({"ok": False, "error": res.get("msg"), "code": res.get("code")}), 400
    return jsonify(
        {
            "ok": True,
            "msg": res.get("msg"),
            "device_id": res.get("device_id"),
            "param_id": res.get("param_id", ""),
            "phone": phone,
            "region": region,
        }
    )


@app.post("/api/login/verify")
def api_login_verify():
    body = request.get_json(silent=True) or {}
    phone, region = auth.normalize_phone(body.get("phone"))
    code = security.digits(body.get("code"), 8)
    if not phone.isdigit() or not (6 <= len(phone) <= 15):
        return fail("手机号格式不对")
    if not re.fullmatch(r"\d{4,8}", code):
        return fail("验证码格式不对（一般是 6 位数字）")

    pending = auth.recall(phone)
    device_id = security.text(body.get("device_id"), 40) or pending.get("device_id") or auth.new_device_id()
    param_id = security.text(body.get("param_id"), 40) or pending.get("param_id") or ""
    res = auth.login(phone, code, device_id=device_id, region=region, param_id=param_id)
    if not res.get("ok"):
        return fail(res.get("msg") or "登录失败")

    token = res["token"]
    info = parse_token(token)
    if not info["account_id"]:
        return fail("登录成功但 Token 里解析不到 accountId，请重试")
    if not info["device_id"]:
        return fail("登录返回的 Token 缺少设备 ID，无法用于签到")

    check = auth.self_check(token, device_id)
    name = security.text(body.get("name"), 40) or info["nickname"] or phone[-4:]

    existing = [a for a in store.list_accounts() if (a.get("account_id") or "") == info["account_id"]]
    if existing:
        store.update_account(existing[0]["id"], token=token, meta=info, device_id=device_id)
        acc = store.get_account(existing[0]["id"])
        return jsonify(
            {
                "ok": True,
                "updated": True,
                "account": account_public(acc),
                "check": check,
                "msg": "已更新该账号的 Token",
            }
        )

    acc_id = store.add_account(name, token, info, device_id=device_id)
    return jsonify(
        {
            "ok": True,
            "updated": False,
            "account": account_public(store.get_account(acc_id)),
            "check": check,
            "msg": "登录成功，已添加账号",
        }
    )


# ---------------- 执行 ----------------

@app.post("/api/run")
def api_run():
    body = request.get_json(silent=True) or {}
    ids = [security.as_int(i) for i in (body.get("account_ids") or [])][:50]
    rows = store.list_accounts()
    if ids:
        rows = [r for r in rows if r["id"] in ids]
    if not rows:
        return fail("没有可执行的账号，请先添加")
    mode = security.text(body.get("mode"), 8) or "all"
    if mode not in ("all", "sign", "claim"):
        mode = "all"
    params = {
        "mode": mode,
        "steps": security.text(body.get("steps"), 20),
        "poll": security.as_bool(body.get("poll")),
        "verbose": security.as_bool(body.get("verbose")),
        "daily_steps": security.as_bool(body.get("daily_steps")),
        "appver": security.text(body.get("appver"), 20),
    }
    job = runner.manager.start(rows, params)
    return jsonify({"ok": True, "job_id": job.id})


@app.get("/api/jobs/<job_id>")
def api_job(job_id):
    job = runner.manager.get(job_id)
    if not job:
        return fail("任务不存在或已过期", 404)
    since = int(request.args.get("since") or 0)
    return jsonify({"ok": True, **job.snapshot(since)})


# ---------------- 历史与统计 ----------------

@app.get("/api/history")
def api_history():
    limit = security.as_int(request.args.get("limit"), 30, 1, 200)
    acc = request.args.get("account_id")
    return jsonify({"ok": True, "runs": store.list_runs(limit, int(acc) if acc else None)})


@app.get("/api/history/<int:run_id>")
def api_run_detail(run_id):
    run = store.get_run(run_id)
    if not run:
        return fail("记录不存在", 404)
    return jsonify({"ok": True, "run": run})


@app.get("/api/stats")
def api_stats():
    days = security.as_int(request.args.get("days"), 14, 1, 90)
    return jsonify(
        {
            "ok": True,
            "stats": store.stats(days),
            "heatmap": store.heatmap(70),
        }
    )


def _next_run_info(s):
    enabled = bool(s.get("schedule_enabled"))
    return {
        "enabled": enabled,
        "main": s.get("next_main_at") or "",
        "claim": s.get("next_claim_at") or "",
    }


@app.get("/api/meta")
def api_meta():
    settings = store.get_settings()
    return jsonify(
        {
            "ok": True,
            "accounts": [account_public(r) for r in store.list_accounts()],
            "settings": settings,
            "next_run": _next_run_info(settings),
            "stats": store.stats(14),
            "heatmap": store.heatmap(70),
            "today": cst_day(),
            "now": now_cst().strftime("%Y-%m-%d %H:%M:%S"),
            "app_version": fetch_app_version(),
        }
    )


@app.get("/api/settings")
def api_get_settings():
    return jsonify({"ok": True, "settings": store.get_settings()})


@app.post("/api/settings")
def api_set_settings():
    body = request.get_json(silent=True) or {}
    patch = {}
    spt = str(body.get("wxpusher_spt") or "").strip()
    if spt:
        if not wxpusher.valid_spt(spt):
            return fail("请填写有效的 WxPusher SPT")
        patch["wxpusher_spt"] = spt
    if "notify" in body:
        patch["notify"] = security.as_bool(body["notify"])
        if patch["notify"] and not (spt or store.get_kv("wxpusher_spt")):
            return fail("请先填写 WxPusher SPT")
    if "schedule_enabled" in body:
        patch["schedule_enabled"] = security.as_bool(body["schedule_enabled"])
    for key in ("window_start", "window_end"):
        if key in body:
            if not _parse_hm(body.get(key)):
                return fail("时间格式应为 HH:MM，例如 07:00")
            patch[key] = str(body[key]).strip()[:5]
    if "claim_delay" in body:
        try:
            patch["claim_delay"] = security.as_int(body["claim_delay"], 10, 1, 180)
        except (TypeError, ValueError):
            return fail("补领延后要填分钟数")
    if "steps" in body:
        patch["steps"] = str(body["steps"] or "")
    # 窗口或开关变了，下次时间重新随机
    if any(k in patch for k in ("window_start", "window_end", "schedule_enabled")):
        patch["next_main_at"] = ""
        patch["next_claim_at"] = ""
    return jsonify({"ok": True, "settings": store.set_settings(patch)})


@app.post("/api/settings/wxpusher/test")
def api_test_wxpusher():
    body = request.get_json(silent=True) or {}
    spt = str(body.get("wxpusher_spt") or "").strip() or store.get_kv("wxpusher_spt", "")
    if not wxpusher.valid_spt(spt):
        return fail("请填写有效的 WxPusher SPT")
    error = wxpusher.send(spt, "极氪签到 · 测试推送", "收到此消息表示面板的 WxPusher 推送已连通。")
    if error:
        return fail(error, 502)
    return jsonify({"ok": True, "msg": "WxPusher 已受理，请检查手机通知"})


# ---------------- 定时调度（窗口内随机） ----------------

def _parse_hm(text):
    m = re.fullmatch(r"\s*(\d{1,2})\s*:\s*(\d{2})\s*", str(text or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return (h, mi) if 0 <= h <= 23 and 0 <= mi <= 59 else None


def _parse_dt(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST)
    except Exception:
        return None


def pick_next_run(now, start_text, end_text, next_day=False):
    """在 [开始, 结束] 窗口里随机挑一个时刻；今天窗口过了就顺延到明天。"""
    sh = _parse_hm(start_text) or (7, 0)
    eh = _parse_hm(end_text) or (9, 0)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if next_day:  # 已经跑过今天了，直接从明天开始挑
        day += timedelta(days=1)
    start = day + timedelta(hours=sh[0], minutes=sh[1])
    end = day + timedelta(hours=eh[0], minutes=eh[1])
    if end <= start:  # 结束早于开始 → 视为跨天
        end += timedelta(days=1)
    lo = start if next_day else max(start, now + timedelta(seconds=30))
    if lo >= end:
        start += timedelta(days=1)
        end += timedelta(days=1)
        lo = start
    span = max(1, int((end - lo).total_seconds()))
    return (lo + timedelta(seconds=random.randint(0, span))).replace(microsecond=0)


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def scheduler_loop():
    while True:
        try:
            s = store.get_settings()
            now = now_cst()
            if not s.get("schedule_enabled"):
                if s.get("next_main_at") or s.get("next_claim_at"):
                    store.set_settings({"next_main_at": "", "next_claim_at": ""})
            else:
                patch = {}
                if not s.get("next_main_at"):
                    nxt = pick_next_run(now, s.get("window_start"), s.get("window_end"))
                    patch["next_main_at"] = _fmt(nxt)
                    s["next_main_at"] = patch["next_main_at"]
                    print("[定时] 下次主任务 %s" % patch["next_main_at"])

                due = _parse_dt(s.get("next_main_at"))
                if due and now >= due:
                    accounts = store.list_accounts()
                    if accounts:
                        job = runner.manager.start(
                            accounts, {"mode": "all", "steps": s.get("steps", "")}
                        )
                        print("[定时] %s 主任务触发 %s" % (_fmt(now), job.id))
                    patch["next_main_at"] = _fmt(
                        pick_next_run(now, s.get("window_start"), s.get("window_end"), next_day=True)
                    )
                    try:
                        delay = max(1, int(s.get("claim_delay") or 10))
                    except (TypeError, ValueError):
                        delay = 10
                    patch["next_claim_at"] = _fmt(now + timedelta(minutes=delay))
                    s["next_claim_at"] = patch["next_claim_at"]

                due_claim = _parse_dt(s.get("next_claim_at"))
                if due_claim and now >= due_claim:
                    accounts = store.list_accounts()
                    if accounts:
                        job = runner.manager.start(accounts, {"mode": "claim", "steps": ""})
                        print("[定时] %s 补领触发 %s" % (_fmt(now), job.id))
                    patch["next_claim_at"] = ""

                if patch:
                    store.set_settings(patch)
        except Exception as e:  # noqa: BLE001
            print("[定时] 调度异常:", e)
        time.sleep(20)


def main():
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    threading.Thread(target=scheduler_loop, daemon=True).start()
    print("=" * 56)
    print("  极氪签到")
    print("  http://%s:%d" % (host, port))
    print("=" * 56)
    app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
