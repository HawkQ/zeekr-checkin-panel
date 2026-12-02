# -*- coding: utf-8 -*-
"""极氪签到核心流程

流程与手机端一致：
    签到 → 上报步数 → 做任务（阅读文章 / 每周点赞） → 领取（碎片 / 能量球 / 极值 / 七日奖励）

对外只暴露 ZeekrCheckin.run()，返回结构化结果，同时通过 log 回调实时输出日志。
"""

import json
import random
import re
import time

from . import net
from .crypto import (
    b64_decode,
    clean_token,
    cst_day_js,
    encode_step_secret,
    now_cst_str,
    parse_token,
    random_string,
    sha1_hex,
    sign,
    ts_to_cst_str,
)

BASE = "https://api-gw-toc.zeekrlife.com"

API = {
    "signIn": "/zeekrlife-mp-val/toc/v1/zgreen/center",
    "taskMsg": "/zeekrlife-mp-mkt/open/v1/taskProgress/taskMsg",
    "walkData": "/zeekrlife-mp-val/v1/walkData/initDayWalkData",
    "articleDetail": "/zeekrlife-bbs-theme/v1/invitation/pub/detail",
    "squareList": "/zeekrlife-bbs-theme/v1/invitation/pub/list",
    "fabulous": "/zeekrlife-bbs-theme/v1/clicks/fabulous",
    "uncollected": "/zeekrlife-mp-val/v1/carEnergy/getUncollectedBallsPageNew",
    "claimDebris": "/zeekrlife-mp-mkt/toc/v1/apply/batchApply",
    "claimSevenDay": "/zeekrlife-mp-mkt/toc/v1/applyV2/apply",
    "claimWalk": "/zeekrlife-mp-val/v1/carEnergy/collectedAllEnergy",
    "claimIntegral": "/zeekrlife-mp-val/v1/carEnergy/collectIntegralZeekrBalls",
}

VAL_DEBRIS = "DEBRIS"
VAL_WALK = "CARBON_VALUE"
VAL_INTEGRAL = "ZEEKR_VALUE"
SCENE_SEVEN = "SIGN_CONTINUOUS_7_LOTTERY"
RECORD_SEVEN = "zgreen_7day_activity"

TASK_ARTICLE = "阅读文章"
TASK_WALK = "步行3000步"
TASK_PRAISE = "每周点赞帖子"

AUTH_MSG = "认证失败，已停止后续请求；请重新抓取 Token（不一定是过期）"

# 小程序客户端 UA（mp-val 服务会校验身份，UA 也一并对齐）
MINI_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 "
    "MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI "
    "MiniProgramEnv/Windows WindowsWechat/WMPF XWEB/26514"
)

# 成功的业务码
OK_CODE = "000000"

_APPVER_CACHE = {"value": "", "at": 0}


class ZeekrError(Exception):
    def __init__(self, msg, auth=False):
        super().__init__(msg)
        self.auth = auth


def _sleep(ms):
    time.sleep(ms / 1000.0)


def _rand(a, b):
    return random.randint(a, b)


def _path_in(paths, path):
    return path.split("?")[0] in paths


def _fail_reason(rec, fallback=""):
    if not isinstance(rec, dict):
        return str(fallback)
    for k in ("msg", "message", "errorMsg", "remark"):
        if rec.get(k):
            return str(rec[k])
    if isinstance(rec.get("code"), str) and rec["code"]:
        return rec["code"]
    try:
        return fallback or json.dumps(rec, ensure_ascii=False)[:160]
    except Exception:
        return str(fallback)


def _task_done(t):
    if not t:
        return True
    dto = t.get("taskTakeDTO") or {}
    try:
        return int(dto.get("currentComplete") or 0) >= int(dto.get("maxCompleteLimit") or 1)
    except (TypeError, ValueError):
        return False


def resolve_steps(raw, rng=None):
    """步数解析：off/0 → 0；15000-25000 → 区间随机；18000 → 固定；否则 15000~25000。"""
    text = str(raw or "").strip()
    pick = rng or _rand
    if re.match(r"^(off|0|no|false)$", text, re.I):
        return 0
    m = re.match(r"^(\d+)\s*-\s*(\d+)$", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if lo > 0 and hi >= lo:
            return pick(lo, hi)
    elif re.match(r"^\d+$", text):
        n = int(text)
        if n > 0:
            return n
    return pick(15000, 25000)


def resolve_seconds(raw, cap):
    text = str(raw or "").strip()
    m = re.match(r"^(\d+)\s*-\s*(\d+)$", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
    elif re.match(r"^\d+$", text):
        lo = hi = int(text)
    else:
        return 0
    if lo < 0 or hi < lo:
        return 0
    return _rand(min(lo, cap), min(hi, cap))


def daily_rng(account_id):
    """同一天同一账号固定步数，避免每次运行数字乱跳。"""
    day = cst_day_js()

    def pick(lo, hi):
        seed = int(sha1_hex("zeekr-steps:%s:%s" % (day, account_id or ""))[:12], 16)
        return lo + seed % max(1, hi - lo + 1)

    return pick


def fetch_app_version():
    """查 App Store 拿最新版本号；失败退回 4.9.33。缓存 6 小时。"""
    now = time.time()
    if _APPVER_CACHE["value"] and now - _APPVER_CACHE["at"] < 6 * 3600:
        return _APPVER_CACHE["value"]
    ver = "4.9.33"
    try:
        status, data, _ = net.request_json(
            "GET", "https://itunes.apple.com/cn/lookup?id=1570277888", {}, None, timeout=8
        )
        if isinstance(data, dict):
            results = data.get("results") or []
            if results and results[0].get("version"):
                ver = str(results[0]["version"])
    except Exception:
        pass
    _APPVER_CACHE.update({"value": ver, "at": now})
    return ver


class ZeekrCheckin:
    """一次签到的执行上下文。

    参数
      token        Bearer Token（会自动清洗）
      mode         all / sign / claim
      steps        步数设置："" 随机、15000-25000、固定数字、off
      poll         True 时领取阶段长时间轮询（默认只查一轮）
      daily_steps  同账号当天固定步数
      on_log       日志回调 fn(entry)，entry = {t, level, text}
    """

    def __init__(
        self,
        token,
        mode="all",
        steps="",
        poll=False,
        waits="45,60,75",
        settle=180,
        max_sec=600,
        verbose=False,
        tag="",
        appver="",
        force_like=False,
        daily_steps=False,
        device_id="",
        read_wait="",
        delay="",
        on_log=None,
    ):
        self.token = clean_token(token)
        self.mode = mode if mode in ("all", "sign", "claim") else "all"
        self.steps_raw = steps
        self.poll = bool(poll)
        self.waits = waits
        self.settle = settle
        self.max_sec = max_sec
        self.verbose = bool(verbose)
        self.tag = tag
        self.appver = appver
        self.force_like = bool(force_like)
        self.daily_steps = bool(daily_steps)
        self.device_id = device_id or ""
        self.read_wait = read_wait or ""
        self.delay = delay or ""
        self.on_log = on_log

        self.lines = []
        self.ok = True
        self.auth_dead = False
        self.account_id = ""
        self.device_id_jwt = ""
        self.source_platform = ""
        self.identity = "h5"  # h5 / mini：由 Token 签发平台决定
        self.app_version = appver or ""

    # ---------------- 日志 ----------------

    def log(self, text, level="info"):
        entry = {"t": time.strftime("%H:%M:%S"), "level": level, "text": text}
        self.lines.append(entry)
        if self.on_log:
            try:
                self.on_log(entry)
            except Exception:
                pass

    def vlog(self, text):
        if self.verbose:
            self.log(text, "dim")

    # ---------------- 请求层 ----------------

    def _headers(self, path, method):
        """按 Token 的签发平台选客户端身份。

        实测：`zeekrlife-mp-val`（签到 / 可领取）只认与 Token 同源的身份 ——
        小程序签发的 Token 必须用 `toc_mini_zeekrlife` 的头，用 H5 或 App 头一律
        返回 000009「登录已失效」。而 `zeekrlife-mp-mkt`（任务）三种身份都放行。
        所以这里跟随 JWT 里的 platform，而不是写死 H5。
        """
        ts = str(int(time.time() * 1000))
        nonce = random_string(15)
        mini = self.identity == "mini"
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9" if mini else "zh-CN,zh-Hans;q=0.9",
            "Authorization": self.token,
            "x_ca_key": "H5-SIGN-SECRET-KEY",
            "x_ca_nonce": nonce,
            "x_ca_timestamp": ts,
            "x_ca_sign": sign(nonce, ts),
            "WorkspaceId": "prod",
            "Version": "2",
            "app_type": "mini" if mini else "h5",
            "app_code": "toc_mini_zeekrlife" if mini else "toc_h5_green_zeekrapp",
            "platform": "MINI" if mini else ("WEB_PC" if self.source_platform == "WEB_PC" else ""),
            "platform_h5": "" if mini else "IOS",
            "risk_platform": "h5",
            "riskTimeStamp": ts,
            "riskVersion": "1",
            "device_id": self.device_id or "",
            "x_gray_code": "gray45",
            "AppId": "ONEX97FB91F061405",
            "X-CORS-ONEX97FB91F061405-prod": "1",
            "Eagleeye-Sessionid": "",
            "Eagleeye-Traceid": "",
            "Origin": "https://servicewechat.com" if mini else "https://activity-h5.zeekrlife.com",
            "Referer": (
                "https://servicewechat.com/wxffa33630a050f2e1/648/page-frame.html"
                if mini
                else "https://activity-h5.zeekrlife.com/"
            ),
            "User-Agent": (
                MINI_UA
                if mini
                else (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) zeekr_iOS_v%s" % self.app_version
                )
            ),
        }
        if not _path_in([API["walkData"], API["uncollected"]], path):
            h.pop("x_gray_code", None)
        if not _path_in([API["claimDebris"]], path):
            h.pop("riskVersion", None)
        if method == "GET":
            h.pop("Content-Type", None)
        return h

    def _is_auth_dead(self, status, data):
        if int(status or 0) in (401, 403):
            return True
        if not isinstance(data, dict) or data.get("code") == OK_CODE:
            return False
        if str(data.get("code")) == "000009":
            return True
        msg = str(data.get("msg") or data.get("message") or "")
        return bool(
            re.search(
                r"认证失败|未授权|授权失败|登录(?:已)?(?:失效|过期)|未登录|请重新登录|请先登录|"
                r"token\s*(?:失效|过期|无效|invalid|expired)",
                msg,
                re.I,
            )
        )

    def _request(self, path, method="POST", body=None, timeout=20):
        if self.auth_dead:
            raise ZeekrError(AUTH_MSG, auth=True)
        payload = None
        if method != "GET":
            payload = json.dumps(
                body if body is not None else {}, ensure_ascii=False, separators=(",", ":")
            )
        try:
            status, text = net.request_raw(
                method, BASE + path, self._headers(path, method), payload, timeout
            )
        except Exception as e:
            raise ZeekrError("网络请求失败：%s" % e)

        try:
            data = json.loads(text) if text else {}
        except Exception:
            data = {"code": "PARSE_ERROR", "msg": "响应不是有效 JSON"}

        if self._is_auth_dead(status, data):
            self.auth_dead = True
            raise ZeekrError(AUTH_MSG, auth=True)

        # 批量领碎片：外层成功但单条可能认证失败
        if path == API["claimDebris"] and isinstance(data.get("data"), list):
            for item in data["data"]:
                if self._is_auth_dead(200, item):
                    self.auth_dead = True
                    raise ZeekrError(AUTH_MSG, auth=True)
        return data

    def get(self, path, timeout=20):
        return self._request(path, "GET", None, timeout)

    def post(self, path, body=None, timeout=20):
        return self._request(path, "POST", body, timeout)

    # ---------------- 业务动作 ----------------

    def sign_in(self):
        data = self.post(API["signIn"], {})
        if data.get("code") == OK_CODE:
            info = (data.get("data") or {}).get("signInZgreenInfo") or []
            today, streak = None, None
            for t in info:
                if not isinstance(t, dict):
                    continue
                if t.get("taskName") == "每日签到":
                    today = t
                if str(t.get("taskName") or "").startswith("连续签到"):
                    streak = t
            already = bool(today and today.get("taskStatus"))
            self.log("✅ 签到成功" + ("（今日已签到）" if already else ""), "ok")
            if streak:
                self.log("🔥 " + str(streak.get("taskName")), "ok")
            return {"ok": True, "already": already, "streak": str((streak or {}).get("taskName") or "")}
        self.log("❌ 签到失败: " + str(data.get("msg") or json.dumps(data, ensure_ascii=False)), "err")
        return {"ok": False, "already": False, "streak": "", "msg": str(data.get("msg") or "")}

    def sync_walk(self, steps):
        base = {
            "stepCounts": steps,
            "stepCountsSecret": encode_step_secret(steps),
            "sourceType": 20,
        }
        body = dict(base)
        if self.account_id:
            body["accountId"] = self.account_id
        data = self.post(API["walkData"], body)
        if data.get("code") != OK_CODE and self.account_id:
            self.log(
                "⚠️ 步数上报带 accountId 失败（%s %s），改用不带 accountId 重试"
                % (data.get("code"), data.get("msg") or ""),
                "warn",
            )
            data = self.post(API["walkData"], base)
        if data.get("code") == OK_CODE:
            self.log("🚶 步数上报成功: %s 步" % steps, "ok")
            return True
        self.log("❌ 步数上报失败: " + str(data.get("msg") or json.dumps(data, ensure_ascii=False)), "err")
        return False

    def get_tasks(self):
        data = self.post(
            API["taskMsg"],
            {
                "activityRecord": "medal_compose_task_manage",
                "optional": {"fetchTaskTakeAndReachTimesInfo": True},
            },
        )
        if data.get("code") != OK_CODE:
            self.log("❌ 查询任务列表失败: " + str(data.get("msg") or json.dumps(data, ensure_ascii=False)), "err")
            return []
        return (data.get("data") or {}).get("taskReachMsgList") or []

    def read_article(self, tasks):
        task = next((t for t in tasks if t.get("name") == TASK_ARTICLE), None)
        if not task:
            return None
        if _task_done(task):
            self.log("📖 阅读文章: 今日已完成，跳过", "dim")
            return None
        url = (task.get("doc") or {}).get("path") or ""
        m = re.search(r"acticleId=([^&]+)", url)
        if not m:
            self.log("❌ 阅读文章: 任务里没拿到文章 ID", "err")
            return None
        article_id = m.group(1)
        data = self.get(API["articleDetail"] + "?id=" + article_id)
        if data.get("code") == OK_CODE:
            title = (data.get("data") or {}).get("title") or article_id
            self.log("📖 阅读文章成功: " + str(title), "ok")
            wait = resolve_seconds(self.read_wait, 120)
            if wait:
                _sleep(wait * 1000)
            return data.get("data") or {"id": article_id}
        self.log("❌ 阅读文章失败: " + str(data.get("msg") or json.dumps(data, ensure_ascii=False)), "err")
        return None

    def like_post(self, target):
        data = self.post(
            API["fabulous"],
            {
                "moduleId": str(target.get("id")),
                "accountId": self.account_id,
                "fabulousState": 1,
                "moduleType": 1,
                "toAccountId": str(target.get("accountId")),
                "invitationType": 2,
            },
        )
        if data.get("code") == OK_CODE:
            title = target.get("title")
            label = ("《%s》" % str(title)[:18]) if title else "帖子 " + str(target.get("id"))[-6:]
            self.log("👍 社区点赞成功: " + label, "ok")
            return True
        self.log("❌ 社区点赞失败: " + str(data.get("msg") or json.dumps(data, ensure_ascii=False)), "err")
        return None

    def like_square_post(self):
        target = None
        for page in (1, 2, 3):
            listing = self.get(API["squareList"] + "?pageNo=%d&pageSize=20&sort=0" % page)
            items = (listing.get("data") or {}).get("list") or []
            for it in items:
                if it and it.get("isFabulous") == 0 and it.get("id") and it.get("accountId"):
                    target = it
                    break
            if target or not items:
                break
        if not target:
            self.log("⚠️ 广场列表里没有可点赞的帖子（前三页都点过了）", "warn")
            return None
        return self.like_post(target)

    def do_tasks(self):
        tasks = self.get_tasks()
        if not tasks:
            self.log("⚠️ 未取到任务列表（跳过做任务）", "warn")
            return tasks
        article = self.read_article(tasks)
        weekly = next((t for t in tasks if t.get("name") == TASK_PRAISE), None)
        if not self.force_like and _task_done(weekly):
            self.log("👍 每周点赞帖子: 本周已完成，跳过", "dim")
        else:
            if article and article.get("isFabulous") == 0 and article.get("id") and article.get("accountId"):
                self.like_post(article)
            else:
                self.like_square_post()
        return tasks

    def get_uncollected(self):
        data = self.post(API["uncollected"], {"accountId": self.account_id})
        if data.get("code") != OK_CODE:
            self.log("❌ 查询可领取奖品失败: " + str(data.get("msg") or json.dumps(data, ensure_ascii=False)), "err")
            raise ZeekrError("查询可领取奖品失败，无法确认是否还有奖励")
        items = (data.get("data") or {}).get("uncollectedVal") or []
        buckets = {"debris": [], "walk": [], "integral": [], "lottery": []}
        for it in items:
            it = it or {}
            if it.get("sceneCode") == SCENE_SEVEN:
                buckets["lottery"].append(it)
            elif it.get("valDefineCode") == VAL_DEBRIS:
                buckets["debris"].append(it)
            elif it.get("valDefineCode") == VAL_WALK:
                buckets["walk"].append(it)
            elif it.get("valDefineCode") == VAL_INTEGRAL:
                buckets["integral"].append(it)
        total = sum(len(v) for v in buckets.values())
        summary = "%d 个碎片, %d 个七日抽奖球, %d 个能量球, %d 个极值" % (
            len(buckets["debris"]),
            len(buckets["lottery"]),
            len(buckets["walk"]),
            len(buckets["integral"]),
        )
        if total:
            self.log("📦 可领取: " + summary, "info")
        else:
            self.vlog("📦 可领取: " + summary)
        return buckets

    def _debris_name(self, rec):
        snap = ((rec or {}).get("invoice") or {}).get("materialSnapshot") or {}
        name = snap.get("name") or "碎片"
        frag = (snap.get("medalTemplateSnapshot") or {}).get("name") or ""
        return "%s(%s)" % (name, frag) if frag else name

    def claim_debris(self, items):
        if not items:
            return {"claimed": [], "failed": []}

        def to_cmd(item):
            return {
                "record": item.get("eventCode"),
                "payContent": {"bubbleAssetsId": item.get("id")},
                "applyExt": {"origin": item.get("sourceId")},
            }

        def label_of(item):
            return str(item.get("sourceId") or item.get("sceneRemark") or item.get("id"))

        claimed, pending = [], []
        data = self.post(API["claimDebris"], {"applyCmdList": [to_cmd(i) for i in items]})
        if data.get("code") == OK_CODE and isinstance(data.get("data"), list):
            for idx, rec in enumerate(data["data"]):
                item = items[idx] if idx < len(items) else {}
                if isinstance(rec, dict) and rec.get("success"):
                    claimed.append(self._debris_name(rec))
                else:
                    pending.append({"item": item, "reason": _fail_reason(rec, data.get("msg") or "")})
            if pending:
                self.log("⚠️ 批量领取有 %d 个失败，改为逐个重试" % len(pending), "warn")
        else:
            self.log(
                "⚠️ 批量领取碎片失败（%s），改为逐个领取"
                % (data.get("msg") or json.dumps(data, ensure_ascii=False)),
                "warn",
            )
            for item in items:
                pending.append({"item": item, "reason": str(data.get("msg") or "批量接口返回异常")})

        failed = []
        for p in pending:
            it = p["item"]
            one = self.post(API["claimDebris"], {"applyCmdList": [to_cmd(it)]})
            arr = one.get("data")
            any_ok = False
            if one.get("code") == OK_CODE and isinstance(arr, list):
                for rec in arr:
                    if isinstance(rec, dict) and rec.get("success"):
                        any_ok = True
                        claimed.append(self._debris_name(rec))
            if not any_ok:
                why = _fail_reason(
                    (arr[0] if isinstance(arr, list) and arr else None),
                    one.get("msg") or p["reason"],
                )
                self.log("❌ 碎片领取失败（%s）: %s" % (label_of(it), why), "err")
                failed.append({"id": it.get("id"), "label": label_of(it), "reason": why})
            _sleep(_rand(800, 1500))

        if claimed:
            self.log("🧩 碎片奖励: " + "、".join(claimed), "ok")
        return {"claimed": claimed, "failed": failed}

    def claim_seven_day(self, items):
        if not items:
            return {"claimed": [], "failed": []}
        claimed, failed = [], []
        for item in items:
            label = str(item.get("sourceId") or item.get("sceneRemark") or "七日连签抽奖球")
            data = self.post(
                API["claimSevenDay"],
                {
                    "record": RECORD_SEVEN,
                    "fixedZgreenAssetId": item.get("id"),
                    "optional": {"mappingMsg": True},
                },
            )
            payload = data.get("data") or {}
            if data.get("code") == OK_CODE and isinstance(payload, dict) and payload.get("success"):
                snap = ((payload.get("invoice") or {}).get("materialSnapshot")) or {}
                prize = snap.get("name") or "七日连签奖励"
                claimed.append(prize)
                self.log("🎁 七日连签奖励已领: " + str(prize), "ok")
            else:
                why = _fail_reason(payload, data.get("msg") or "七日连签领取失败")
                self.log("❌ 七日连签奖励领取失败（%s）: %s" % (label, why), "err")
                failed.append({"id": item.get("id"), "label": label, "reason": why})
            _sleep(_rand(1000, 2000))
        return {"claimed": claimed, "failed": failed}

    def claim_walk(self, items):
        if not items:
            return {"val": 0, "failed": []}
        total, failed = 0, []
        for it in items:
            val = it.get("val") or 0
            data = self.post(API["claimWalk"], {"energyIds": [it.get("id")]})
            if data.get("code") == OK_CODE:
                total += val
                self.log("♻️ 能量球已领: +%s" % val, "ok")
            else:
                why = str(data.get("msg") or json.dumps(data, ensure_ascii=False))
                self.log("❌ 能量球领取失败（%sg）: %s" % (val, why), "err")
                failed.append({"id": it.get("id"), "label": "%sg 能量球" % val, "reason": why[:160]})
            _sleep(_rand(800, 1500))
        return {"val": total, "failed": failed}

    def claim_integral(self, items):
        if not items:
            return {"val": 0, "failed": []}
        total, failed = 0, []
        for it in items:
            val = it.get("val") or 0
            data = self.post(API["claimIntegral"], {"energyIds": [it.get("id")]})
            if data.get("code") == OK_CODE:
                total += val
                self.log("🏆 极值已领: +%s" % val, "ok")
            else:
                why = str(data.get("msg") or json.dumps(data, ensure_ascii=False))
                self.log("❌ 极值领取失败（%s）: %s" % (val, why), "err")
                failed.append({"id": it.get("id"), "label": "%s 极值" % val, "reason": why[:160]})
            _sleep(_rand(800, 1500))
        return {"val": total, "failed": failed}

    def _parse_waits(self):
        out = []
        for part in str(self.waits or "").split(","):
            try:
                n = float(part)
            except ValueError:
                continue
            if n > 0:
                out.append(int(round(n * 1000)))
        return out or [45000, 60000, 75000, 60000]

    def claim_all(self):
        """领取循环：能量球 → 极值 → 批量碎片 → 七日奖励 → （可选）复查轮询。

        顺序不能反：能量球入账会让「减碳2000g」达标，进而生成新碎片。
        """
        waits = self._parse_waits()
        silent_rounds = 3
        min_settle_ms = self.settle * 1000
        max_ms = self.max_sec * 1000
        start = time.time() * 1000

        claimed = {}
        attempts = {}
        failed_map = {}
        max_attempts = 3
        debris = lottery = walk_val = integral = empty_streak = rounds = 0
        last_claim_at = 0
        conclusion = ""

        def fresh(lst):
            return [x for x in lst if x.get("id") not in claimed]

        def bump(lst):
            todo = []
            for x in lst:
                key = x.get("id")
                n = attempts.get(key, 0) + 1
                attempts[key] = n
                if n <= max_attempts:
                    todo.append(x)
            return todo

        def settle(lst, fail_list):
            bad_ids = {f.get("id") for f in (fail_list or [])}
            for x in lst:
                if x.get("id") not in bad_ids:
                    claimed[x.get("id")] = 1
                    failed_map.pop(x.get("id"), None)

        def merge_failed(fail_list):
            for f in fail_list or []:
                failed_map[f.get("id")] = f

        while True:
            rounds += 1
            got = self.get_uncollected()
            d, w, g, l = (
                fresh(got["debris"]),
                fresh(got["walk"]),
                fresh(got["integral"]),
                fresh(got["lottery"]),
            )
            elapsed = time.time() * 1000 - start

            w_try, g_try, d_try, l_try = bump(w), bump(g), bump(d), bump(l)

            if not (w_try or g_try or d_try or l_try):
                if d or w or g or l:
                    for x in d + w + g + l:
                        if x.get("id") not in failed_map:
                            failed_map[x.get("id")] = {
                                "id": x.get("id"),
                                "label": str(x.get("sourceId") or x.get("sceneRemark") or x.get("id")),
                                "reason": "重试 %d 次仍未领到" % max_attempts,
                            }
                    conclusion = "⚠️ 仍有 %d 项未领到（每项已重试 %d 次）" % (len(failed_map), max_attempts)
                    break
                empty_streak += 1
                since_claim = time.time() * 1000 - (last_claim_at or start)
                if (not self.poll) or (empty_streak >= silent_rounds and since_claim >= min_settle_ms):
                    if failed_map:
                        parts = [
                            "%s(%s)" % (f["label"], f["reason"]) for f in failed_map.values()
                        ]
                        conclusion = "⚠️ 复查结束，但仍有 %d 项领取失败：%s" % (
                            len(parts),
                            "、".join(parts),
                        )
                    elif self.poll:
                        conclusion = "✅ 复查确认：可取皆已领完（共 %d 轮 / %ds）" % (
                            rounds,
                            round(elapsed / 1000),
                        )
                    else:
                        conclusion = "✅ 本次查询无待领取奖励"
                    break
                wait_try = waits[max(0, min(empty_streak - 1, len(waits) - 1))]
                if elapsed + wait_try > max_ms:
                    conclusion = "⏰ 观察到 %ds，到领取窗口上限，结束复查" % round(elapsed / 1000)
                    break
                self.vlog("第 %d 轮暂无可领（已观察 %ds）..." % (rounds, round(elapsed / 1000)))
            else:
                rw = self.claim_walk(w_try)
                walk_val += rw.get("val") or 0
                settle(w_try, rw.get("failed"))
                merge_failed(rw.get("failed"))

                rg = self.claim_integral(g_try)
                integral += rg.get("val") or 0
                settle(g_try, rg.get("failed"))
                merge_failed(rg.get("failed"))

                rd = self.claim_debris(d_try)
                debris += len(rd.get("claimed") or [])
                settle(d_try, rd.get("failed"))
                merge_failed(rd.get("failed"))

                rl = self.claim_seven_day(l_try)
                lottery += len(rl.get("claimed") or [])
                settle(l_try, rl.get("failed"))
                merge_failed(rl.get("failed"))

                empty_streak = 0
                last_claim_at = time.time() * 1000

            if not self.poll:
                conclusion = (
                    "⚠️ 未领净 %d 项（稍后的「只领取」任务会再试）" % len(failed_map)
                    if failed_map
                    else "✅ 已领取一轮（延迟入账的奖励由稍后的「只领取」任务补上）"
                )
                break

            wait = waits[max(0, min(empty_streak - 1, len(waits) - 1))]
            if time.time() * 1000 - start + wait > max_ms:
                conclusion = "⏰ 到领取窗口上限，结束复查"
                break
            self.vlog("%ds 后复查（新奖励可能还在入账路上）..." % round(wait / 1000))
            _sleep(wait)

        if conclusion:
            self.log(conclusion, "warn" if "⚠️" in conclusion or "⏰" in conclusion else "ok")
        return {
            "debris": debris,
            "lottery": lottery,
            "walk": walk_val,
            "integral": integral,
            "rounds": rounds,
            "failed": list(failed_map.values()),
            "conclusion": conclusion,
        }

    # ---------------- 主流程 ----------------

    def run(self):
        started = time.time()
        result = {
            "ok": False,
            "mode": self.mode,
            "account_id": "",
            "nickname": "",
            "platform": "",
            "steps": 0,
            "sign": None,
            "tasks": [],
            "claim": {"debris": 0, "lottery": 0, "walk": 0, "integral": 0, "failed": [], "conclusion": ""},
            "conclusion": "",
            "error": "",
            "duration": 0,
            "title": "",
        }

        try:
            if not self.token:
                self.log("❌ 缺少 Token 或格式不对（应是 Bearer eyJ... 三段式 JWT）", "err")
                result["error"] = "token_invalid"
                result["title"] = "❌ 极氪签到失败（Token 无效）"
                return result

            info = parse_token(self.token)
            self.account_id = info["account_id"]
            self.device_id_jwt = info["device_id"]
            self.source_platform = info["source_platform"]
            # 小程序签发的 Token 必须用小程序身份请求，否则 mp-val 服务报"登录已失效"
            self.identity = "mini" if str(self.source_platform).upper() == "MINI" else "h5"
            result["account_id"] = info["account_id"]
            result["nickname"] = info["nickname"]
            result["platform"] = info["source_platform"]

            if not info["device_id"]:
                self.log("❌ JWT 里没有设备 ID（accountLoginInfoDTO.lastLoginDeviceId），Token 可能不完整", "err")
                result["error"] = "no_device"
                result["title"] = "❌ 极氪签到失败（Token 不完整）"
                return result

            self.log(
                "%s | 账号: %s | 身份: %s"
                % (now_cst_str(), info["account_id"], "小程序" if self.identity == "mini" else "H5"),
                "info",
            )
            self.log(
                "Token 过期: %s (剩余 %d 天)"
                % (ts_to_cst_str(info["exp_ms"]), info["days_left"]),
                "warn" if info["days_left"] < 7 else "dim",
            )
            if info["exp_ms"] and info["exp_ms"] <= time.time() * 1000:
                self.log("❌ Token 已过期，请重新抓包更新", "err")
                result["error"] = "token_expired"
                result["title"] = "❌ 极氪签到失败（Token 已过期）"
                return result
            if info["days_left"] < 7:
                self.log("⚠️ Token 即将过期，请尽快更新！", "warn")

            if not self.app_version:
                self.app_version = fetch_app_version()
            self.vlog("App 版本: v" + self.app_version)

            if self.delay:
                wait = resolve_seconds(self.delay, 120)
                if wait:
                    self.vlog("启动前等待 %ds" % wait)
                    _sleep(wait * 1000)

            steps = 0
            push_steps = None

            if self.mode in ("all", "sign"):
                s = self.sign_in()
                result["sign"] = s
                if not s["ok"]:
                    self.ok = False
                    result["title"] = "❌ 极氪签到失败（签到接口报错）"
                    return result

                rng = daily_rng(self.account_id) if self.daily_steps else None
                steps = resolve_steps(self.steps_raw, rng)
                result["steps"] = steps

                def push_steps():
                    _sleep(_rand(1200, 2200))
                    return self.sync_walk(steps)

                if steps:
                    push_steps()
                _sleep(_rand(1200, 2200))
                self.do_tasks()

            claim_res = {
                "debris": 0,
                "lottery": 0,
                "walk": 0,
                "integral": 0,
                "failed": [],
                "conclusion": "",
            }
            if self.mode in ("all", "claim"):
                _sleep(_rand(2000, 3500))
                claim_res = self.claim_all()
                result["claim"] = claim_res

            if self.mode in ("all", "sign"):
                final_tasks = self.get_tasks()
                result["tasks"] = [
                    {
                        "name": t.get("name"),
                        "done": _task_done(t),
                        "progress": "%s/%s"
                        % (
                            ((t.get("taskTakeDTO") or {}).get("currentComplete") or 0),
                            ((t.get("taskTakeDTO") or {}).get("maxCompleteLimit") or 1),
                        ),
                    }
                    for t in final_tasks
                ]
                for t in final_tasks:
                    self.log(("✅ " if _task_done(t) else "⏳ ") + str(t.get("name")), "ok" if _task_done(t) else "warn")

                walk_task = next((t for t in final_tasks if t.get("name") == TASK_WALK), None)
                if steps and walk_task and not _task_done(walk_task) and self.mode == "all" and push_steps:
                    self.log("🔁 「步行3000步」仍未达标：补报步数后重新扫描", "warn")
                    push_steps()
                    again = self.claim_all()
                    claim_res = {
                        "debris": claim_res["debris"] + again["debris"],
                        "lottery": claim_res["lottery"] + again["lottery"],
                        "walk": claim_res["walk"] + again["walk"],
                        "integral": claim_res["integral"] + again["integral"],
                        "failed": again["failed"] or claim_res["failed"],
                        "conclusion": again["conclusion"],
                    }
                    result["claim"] = claim_res

            self.log(
                "🏁 本次领取: 碎片 %d 个, 七日奖励 %d 个, 能量球 +%s, 极值 +%s"
                % (
                    claim_res["debris"],
                    claim_res["lottery"],
                    claim_res["walk"],
                    claim_res["integral"],
                ),
                "ok",
            )
            failures = claim_res.get("failed") or []
            if failures:
                msgs = ["%s→%s" % (f.get("label"), f.get("reason")) for f in failures]
                self.log("⚠️ 未领净 %d 项（稍后的补领任务会再试）：%s" % (len(failures), "；".join(msgs)), "warn")
                result["conclusion"] = "未领净 %d 项" % len(failures)
                result["title"] = "⚠️ 极氪签到（未领净）"
                self.ok = True
            else:
                self.log("🎉 全部完成！", "ok")
                result["conclusion"] = "全部完成"
                result["title"] = "✅ 极氪签到完成"

            result["ok"] = self.ok
            return result

        except ZeekrError as e:
            self.ok = False
            self.log("⛔ " + str(e), "err")
            result["error"] = str(e)
            result["title"] = "❌ 极氪签到失败（认证失败）" if getattr(e, "auth", False) else "❌ 极氪签到失败"
            return result
        except Exception as e:  # noqa: BLE001 网络/解析异常都要落到结果里
            self.ok = False
            self.log("⛔ 执行异常: %s" % e, "err")
            result["error"] = str(e)
            result["title"] = "❌ 极氪签到失败"
            return result
        finally:
            result["duration"] = round(time.time() - started, 1)
            result["ok"] = bool(result.get("ok"))
