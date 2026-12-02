# -*- coding: utf-8 -*-
"""安全组件：访问密钥哈希、防爆破限速、输入清洗。

设计要点
  * 密钥只存 PBKDF2-SHA256(12 万次) + 随机盐，任何地方都不回显；
  * 失败计数**落库**，重启不清零；第 5 次起退避 60s → 300s → 900s → 1800s → 1h；
  * 24 小时没有失败则计数自然衰减，避免一次手滑永久重罚；
  * 输入统一截断 + 类型收敛，配合全参数化 SQL 防注入。
"""

import hashlib
import hmac
import os
import time

ITERATIONS = 120_000
MIN_LEN = 6

# 第 1~4 次失败不锁，第 5 次起开始退避
BACKOFF = [0, 0, 0, 0, 0, 60, 300, 900, 1800, 3600]
DECAY_SECONDS = 24 * 3600


def hash_key(key: str, salt_hex: str = ""):
    """返回 (salt_hex, digest_hex)。"""
    salt = salt_hex or os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256", str(key).encode("utf-8"), bytes.fromhex(salt), ITERATIONS
    ).hex()
    return salt, digest


def verify_key(key: str, salt_hex: str, expected: str) -> bool:
    if not (salt_hex and expected):
        return False
    _, digest = hash_key(key, salt_hex)
    return hmac.compare_digest(digest, expected)


class Limiter:
    """按 IP 的失败计数，落库持久化（重启不清零）。"""

    def __init__(self, namespace: str = "sec_fail"):
        self.ns = namespace

    def _read(self, ip: str) -> dict:
        from . import store  # 延迟导入，避免循环依赖

        data = store.get_kv("%s:%s" % (self.ns, ip))
        return data if isinstance(data, dict) else {}

    def _write(self, ip: str, data: dict):
        from . import store

        store.set_kv("%s:%s" % (self.ns, ip), data)

    def blocked_for(self, ip: str) -> int:
        data = self._read(ip)
        return max(0, int(float(data.get("until") or 0) - time.time()))

    def fail(self, ip: str) -> int:
        """记一次失败，返回本次锁定时长（秒）。"""
        now = time.time()
        data = self._read(ip)
        count = int(data.get("count") or 0)
        if now - float(data.get("last") or 0) > DECAY_SECONDS:
            count = 0
        count += 1
        delay = BACKOFF[min(count, len(BACKOFF) - 1)]
        self._write(
            ip,
            {"count": count, "last": now, "until": now + delay if delay else 0},
        )
        return delay

    def ok(self, ip: str):
        self._write(ip, {"count": 0, "last": time.time(), "until": 0})


# ---------------- 输入清洗 ----------------

def text(value, maxlen: int = 120, default: str = "") -> str:
    """转字符串 + 去首尾空白 + 截断，杜绝超长与奇怪类型。"""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return default
    return str(value).strip()[:maxlen]


def digits(value, maxlen: int = 20) -> str:
    s = text(value, maxlen)
    return "".join(ch for ch in s if ch.isdigit())


def as_int(value, default: int = 0, lo=None, hi=None) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    if lo is not None and n < lo:
        n = lo
    if hi is not None and n > hi:
        n = hi
    return n


def as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).lower() in ("1", "true", "yes", "on")
