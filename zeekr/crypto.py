# -*- coding: utf-8 -*-
"""签名 / 编码 / Token 解析。

与极氪 H5 前端的算法保持一致：
  x_ca_sign   = sha1( sorted([SECRET, nonce, timestamp]).join("") )
  stepSecret  = base64 迭代 6 层( f"{steps}_salt" )
"""

import base64
import hashlib
import json
import random
import re
import time
from datetime import datetime, timedelta, timezone

# 极氪 H5 前端的固定签名 key（公开前端资源里就有，不是账号凭证）
ZEEKR_SECRET = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCz09z6e9WOcNq+nUMX8Vq1Xe2EmJxuR3XbturefioF)E(Fl"
)

CST = timezone(timedelta(hours=8))

# 与手机端一致的 nonce 字符集（去掉了易混淆的 I/L/O/V/U 等）
_NONCE_CHARS = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz1234567890"

# 零宽空格 / BOM / 双向标记 / 不换行空格 / 制表换行
_INVISIBLE = re.compile("[\u200b-\u200f\ufeff\u2060\u00a0\t\r\n]")

_BEARER_JWT = re.compile(r"^Bearer\s+[\w-]+\.[\w-]+\.[\w-]*$")
_BARE_JWT = re.compile(r"^eyJ[\w-]+\.[\w-]+\.")


def sha1_hex(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def b64_encode(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def b64_decode(text: str) -> str:
    """兼容 JWT 的 base64url 与缺失补位。"""
    s = str(text).replace("-", "+").replace("_", "/")
    s = re.sub(r"[^A-Za-z0-9+/=]", "", s).split("=")[0]
    s += "=" * (-len(s) % 4)
    try:
        return base64.b64decode(s).decode("utf-8", "replace")
    except Exception:
        return ""


def random_string(length: int = 15) -> str:
    return "".join(random.choice(_NONCE_CHARS) for _ in range(length))


def sign(nonce: str, timestamp: str) -> str:
    """x_ca_sign：三段排序后拼接再 sha1（排序用字典序，与 JS 默认 sort 一致）。"""
    return sha1_hex("".join(sorted([ZEEKR_SECRET, nonce, timestamp])))


def encode_step_secret(steps: int, layers: int = 6) -> str:
    """步数字段套 6 层 base64，解出来正好是 `{steps}_salt`。"""
    out = "%s_salt" % steps
    for _ in range(layers):
        out = b64_encode(out)
    return out


# ---------------- 时间（北京时间，不依赖系统时区） ----------------

def now_cst() -> datetime:
    return datetime.now(CST)


def now_cst_str() -> str:
    d = now_cst()
    return "%d/%d/%d %02d:%02d:%02d" % (d.year, d.month, d.day, d.hour, d.minute, d.second)


def ts_to_cst_str(ms: int) -> str:
    if not ms:
        return "未知"
    d = datetime.fromtimestamp(ms / 1000.0, CST)
    return "%d/%d/%d %02d:%02d" % (d.year, d.month, d.day, d.hour, d.minute)


def cst_day(ms: int = 0) -> str:
    """返回 YYYY-MM-DD（北京时间当天）。"""
    d = datetime.fromtimestamp((ms or time.time() * 1000) / 1000.0, CST)
    return "%04d-%02d-%02d" % (d.year, d.month, d.day)


def cst_day_js(ms: int = 0) -> str:
    """不补零的日期写法，用于生成每日指纹：2026/12/2。"""
    d = datetime.fromtimestamp((ms or time.time() * 1000) / 1000.0, CST)
    return "%d/%d/%d" % (d.year, d.month, d.day)


def cst_day_shift(days: int, base_ms: int = 0) -> str:
    d = datetime.fromtimestamp((base_ms or time.time() * 1000) / 1000.0, CST) + timedelta(days=days)
    return "%04d-%02d-%02d" % (d.year, d.month, d.day)


# ---------------- Token ----------------

def _json_exact(raw: str):
    """大整数（>=16 位，例如 accountId）保留为字符串，避免精度丢失。"""
    return json.loads(raw, parse_int=lambda s: s if len(s.lstrip("-")) >= 16 else int(s))


def clean_token(raw) -> str:
    """清洗粘贴进来的 Token：引号 / 空格 / 零宽字符 / 缺 Bearer 前缀 / 占位符。

    返回空串表示"这不是一个可用的 Token"（例如配置里没替换掉的 ${TOKEN}）。
    """
    s = "" if raw is None else str(raw)
    s = _INVISIBLE.sub(" ", s)
    s = re.sub(r"^[\s\"']+|[\s\"']+$", "", s)
    m = re.search(r"Bearer\s", s, re.I)
    if m and m.start() > 0:
        s = s[m.start():]
    s = re.sub(r"\s+", " ", s).strip()
    if s and not re.match(r"^Bearer\s", s, re.I) and _BARE_JWT.match(s):
        s = "Bearer " + s
    if s and not _BEARER_JWT.match(s):
        return ""
    return s


def parse_token(token: str) -> dict:
    """从 JWT 里取 accountId / deviceId / 签发平台 / 过期时间。"""
    out = {
        "account_id": "",
        "device_id": "",
        "source_platform": "",
        "nickname": "",
        "exp_ms": 0,
        "days_left": 999,
        "valid": False,
    }
    raw = re.sub(r"^Bearer\s+", "", str(token or ""), flags=re.I)
    parts = raw.split(".")
    if len(parts) < 2:
        return out
    try:
        payload = _json_exact(b64_decode(parts[1]))
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    sub = payload.get("sub")
    if isinstance(sub, str):
        sub_raw = sub
        try:
            sub = _json_exact(sub_raw)
        except Exception:
            sub = {}
    else:
        sub_raw = json.dumps(sub or {}, ensure_ascii=False)
    if not isinstance(sub, dict):
        sub = {}

    m_acc = re.search(r'"accountId"\s*:\s*"?(\d{10,})', sub_raw)
    acc_dto = sub.get("accountInfoDTO") or {}
    account_id = (m_acc.group(1) if m_acc else "") or str(acc_dto.get("accountId") or "")

    m_dev = re.search(r'"lastLoginDeviceId"\s*:\s*"([^"]+)"', sub_raw)
    login_dto = sub.get("accountLoginInfoDTO") or {}
    device_id = (m_dev.group(1) if m_dev else "") or str(
        login_dto.get("lastLoginDeviceId") or ""
    )

    exp_ms = int(payload.get("exp") or 0) * 1000
    days_left = int((exp_ms - time.time() * 1000) // 86400000) if exp_ms else 999

    out.update(
        {
            "account_id": account_id,
            "device_id": device_id,
            "source_platform": str(login_dto.get("platform") or ""),
            "nickname": str(acc_dto.get("nickname") or acc_dto.get("userName") or ""),
            "exp_ms": exp_ms,
            "days_left": days_left,
            "valid": bool(account_id and device_id and (not exp_ms or exp_ms > time.time() * 1000)),
        }
    )
    return out


def mask_token(token: str) -> str:
    """给前端展示用的脱敏串：只留头和尾。"""
    s = str(token or "")
    if len(s) <= 24:
        return s[:6] + "***" if s else ""
    return s[:22] + "..." + s[-6:]
