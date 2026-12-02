# -*- coding: utf-8 -*-
"""手机号 + 短信验证码登录（**微信小程序客户端身份**）

     发码  POST /zeekrlife-app-user/v1/user/pub/sms/authCode      body: {"mobile": <RSA密文>}
     登录  POST /zeekrlife-app-user/v1/user/pub/login/mobile      → data.jwtToken
     公钥  GET  /zeekrlife-app-user/v1/user/pub/secretConfig      → data.publicKey

为什么用小程序身份（`toc_mini_zeekrlife` / `app_type: mini` / `platform: MINI`）：

  * H5 身份（`toc_h5_green_zeekrapp`）发码没问题，但登录会被服务端拒绝：
    **"未授权此应用登录"** —— 该 app_code 没有登录授权；
  * Android App 身份可以登录，但容易把手机上的 App 顶下线；
  * 小程序身份实测可用（`300036` / `700001` 都是业务校验，而不是 404 或"未授权"），
    而且微信小程序和 App 本来就是并存的两种入口，登录不会互相踢。

手机号必须 RSA-1024 加密（明文会返回 `300038 手机号解密失败`），公钥由
`secretConfig` 公开下发，用纯标准库实现（见 rsa.py），无需额外依赖。
"""

import json
import random
import time
import urllib.parse

from . import net
from .crypto import random_string, sign
from .rsa import encrypt_b64

BASE = "https://api-gw-toc.zeekrlife.com"

SMS_PATH = "/zeekrlife-app-user/v1/user/pub/sms/authCode"
LOGIN_PATH = "/zeekrlife-app-user/v1/user/pub/login/mobile"
KEY_PATH = "/zeekrlife-app-user/v1/user/pub/secretConfig"

SUCCESS = "000000"

# secretConfig 拿不到时的兜底公钥（2026-12 抓取；轮换后会自动重新拉取）
FALLBACK_PUBKEY = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCMYI4F5KAyEvRWo2DXsjKmSQ6a93bMsaXrxjpWlqoM"
    "49aADDaorEEv26R9JLExfJb9tCYsqRqgRFqBVUcuo2eEVmkHX3fyGWYrXNWv3nBudKhELlCQVWE2igIF0t"
    "4mSs4wdZevSDmRosQ1YFOLdsjjnuBi7MfGzYkWdwKMSLIYTwIDAQAB"
)

CODE_HINTS = {
    "300036": "手机号格式不支持，请填 11 位大陆手机号",
    "300038": "手机号加密失败：极氪公钥可能已轮换，重试会自动重新获取",
    "000007": "刚刚已经发过了，请 60 秒后再试",
    "700001": "验证码不对或已过期",
    "700002": "验证码不对或已过期",
    "000005": "参数不完整，请重填手机号与验证码",
}

_key_cache = {"value": "", "at": 0}
# 发码 → 登录之间要复用同一个 deviceId 和 paramId（服务端靠它串起这次登录）
_pending = {}


def _remember(phone, device_id, data):
    """记下发码时返回的 paramId，登录时带上。"""
    d = data.get("data") if isinstance(data, dict) else None
    d = d if isinstance(d, dict) else {}
    pid = str(d.get("paramId") or d.get("param_id") or d.get("id") or "")
    _pending[phone] = {"param_id": pid, "device_id": device_id, "at": time.time()}
    for k in [k for k, v in _pending.items() if time.time() - v["at"] > 1800]:
        _pending.pop(k, None)
    return pid


def recall(phone):
    """取回发码时记录的 paramId / deviceId（超过 30 分钟就不用了）。"""
    item = _pending.get(phone)
    if not item or time.time() - item["at"] > 1800:
        return {}
    return item


def new_device_id() -> str:
    """小程序端的 device_id 是 20 位数字。"""
    return str(random.randrange(10 ** 19, 10 ** 20))


def _headers(device_id: str, token: str = "") -> dict:
    ts = str(int(time.time() * 1000))
    nonce = random_string(15)
    return {
        "AppId": "ONEX97FB91F061405",
        "app_code": "toc_mini_zeekrlife",
        "app_type": "mini",
        "platform": "MINI",
        "WorkspaceId": "prod",
        "Version": "2",
        "x_ca_key": "H5-SIGN-SECRET-KEY",
        "x_ca_nonce": nonce,
        "x_ca_timestamp": ts,
        "x_ca_sign": sign(nonce, ts),
        "riskTimeStamp": ts,
        "riskVersion": "1",
        "device_id": device_id,
        "Content-Type": "application/json;charset=UTF-8",
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Origin": "https://servicewechat.com",
        "Referer": "https://servicewechat.com/wxffa33630a050f2e1/648/page-frame.html",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 "
            "MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI "
            "MiniProgramEnv/Windows WindowsWechat/WMPF XWEB/26514"
        ),
        "Authorization": token,
    }


def public_key(force=False) -> str:
    """取加密公钥（缓存 6 小时；拿不到就用兜底值）。"""
    now = time.time()
    if not force and _key_cache["value"] and now - _key_cache["at"] < 6 * 3600:
        return _key_cache["value"]
    try:
        status, text = net.request_raw(
            "GET", BASE + KEY_PATH, _headers(new_device_id()), None, 10
        )
        data = json.loads(text) if text else {}
        key = ((data.get("data") or {}).get("publicKey") or "").strip()
        if key.startswith("MIGf"):
            _key_cache.update({"value": key, "at": now})
            return key
    except Exception:
        pass
    return _key_cache["value"] or FALLBACK_PUBKEY


def normalize_phone(raw) -> tuple:
    """返回 (手机号, 区域码)。支持 13800138000 / +8613800138000 / 138 0013 8000。"""
    s = str(raw or "")
    for ch in (" ", "-", "(", ")", "\t"):
        s = s.replace(ch, "")
    region = "+86"
    if s.startswith("+"):
        digits = s[1:]
        region = "+" + digits[:2]
        if digits.startswith("86"):
            digits = digits[2:]
        s = digits
    elif s.startswith("86") and len(s) == 13:
        s = s[2:]
    return s, region


def _call(method, path, device_id, params=None, payload=None, timeout=15):
    url = BASE + path
    if params:
        url += "?" + "&".join(
            "%s=%s" % (k, urllib.parse.quote(str(v), safe="+")) for k, v in params.items()
        )
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    status, text = net.request_raw(method, url, _headers(device_id), body, timeout)
    try:
        data = json.loads(text) if text else {}
    except Exception:
        data = {"code": str(status), "msg": (text or "")[:200]}
    return status, data


def _hint(data):
    code = str(data.get("code") or "")
    return CODE_HINTS.get(code) or data.get("msg") or ("请求失败（%s）" % code)


def send_sms(phone, region="+86", device_id=None):
    """发送短信验证码（手机号 RSA 加密后 POST）。返回 {ok, msg, code, device_id}。"""
    device_id = device_id or new_device_id()
    try:
        enc = encrypt_b64(phone, public_key())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": "手机号加密失败：%s" % e}
    try:
        status, data = _call("POST", SMS_PATH, device_id, payload={"mobile": enc})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": "发送失败：%s" % e}
    if not isinstance(data, dict):
        return {"ok": False, "msg": "网关返回异常（HTTP %s）" % status}

    if str(data.get("code")) == "300038":
        # 公钥可能轮换：强制刷新后重试一次
        try:
            enc = encrypt_b64(phone, public_key(force=True))
            status, data = _call("POST", SMS_PATH, device_id, payload={"mobile": enc})
        except Exception:
            pass

    ok = str(data.get("code")) == SUCCESS
    param_id = _remember(phone, device_id, data) if ok else ""
    return {
        "ok": ok,
        "msg": "验证码已发送，请查收短信" if ok else _hint(data),
        "code": str(data.get("code") or ""),
        "device_id": device_id,
        "param_id": param_id,
    }


def login(phone, sms_code, device_id=None, region="+86", param_id="", business_type="830004"):
    """用验证码换 JWT。

    body 取自小程序真实抓包 —— 注意两点与发码接口不同：
      * 登录这里的 mobile 是**明文**（发码那份才是 RSA 密文）；
      * 必须带 businessType / paramId / channel=1，否则服务端回
        "未授权此应用登录"（不是验证码错误，容易被误判）。
    """
    device_id = device_id or new_device_id()
    payload = {
        "mobile": phone,
        "smsCode": str(sms_code),
        "businessType": business_type,
        "paramId": str(param_id or ""),
        "regionCode": region,
        "channel": 1,
        "deviceId": device_id,
        "deviceName": "zeekrMini-microsoft",
        "ip": "0.0.0.0",
    }
    try:
        status, data = _call("POST", LOGIN_PATH, device_id, payload=payload)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": "登录失败：%s" % e}
    if not isinstance(data, dict):
        return {"ok": False, "msg": "网关返回异常（HTTP %s）" % status}
    if str(data.get("code")) != SUCCESS:
        return {"ok": False, "msg": _hint(data), "code": str(data.get("code") or "")}

    d = data.get("data") or {}
    jwt = d.get("jwtToken") or d.get("token") or ""
    if not jwt:
        return {"ok": False, "msg": "登录成功但没返回 jwtToken", "raw": data}
    jwt = str(jwt)
    if not jwt.lower().startswith("bearer "):
        jwt = "Bearer " + jwt
    return {"ok": True, "token": jwt, "device_id": device_id, "msg": "登录成功"}


def self_check(token, device_id=""):
    """用登录得到的 token 查一次用户信息，确认它真的能用于后续接口。"""
    if not token:
        return {"ok": False, "msg": "没有 token"}
    headers = _headers(device_id or new_device_id())
    headers["Authorization"] = token
    try:
        status, text = net.request_raw(
            "GET", BASE + "/zeekrlife-app-user/v1/user/info/query", headers, None, 12
        )
        data = json.loads(text) if text else {}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": str(e)}
    ok = isinstance(data, dict) and str(data.get("code")) == SUCCESS
    nickname = ""
    if ok:
        d = data.get("data") or {}
        nickname = d.get("nickName") or d.get("nickname") or ""
    return {
        "ok": ok,
        "msg": "Token 有效" if ok else _hint(data if isinstance(data, dict) else {}),
        "nickname": nickname,
    }
