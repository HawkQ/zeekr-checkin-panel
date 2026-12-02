# -*- coding: utf-8 -*-
"""最小 HTTP 层（只用标准库，不额外装 requests）。"""

import gzip
import json
import urllib.error
import urllib.request
import zlib

# 某些网关会按 UA 判断客户端；业务请求会覆盖这个默认值
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _decompress(raw, encoding):
    """网关可能回 gzip/deflate（okhttp 客户端默认开压缩）。"""
    if not raw:
        return raw
    enc = (encoding or "").lower()
    try:
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            return gzip.decompress(raw)
        if "deflate" in enc:
            return zlib.decompress(raw)
    except Exception:
        pass
    return raw


def request_bytes(method, url, headers=None, body=None, timeout=20):
    """发请求，返回 (status_code, bytes)。4xx/5xx 也返回正文，不抛异常。"""
    data = None
    if body is not None:
        data = body.encode("utf-8") if isinstance(body, str) else body
    hdrs = {"User-Agent": DEFAULT_UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            enc = resp.headers.get("Content-Encoding")
            return resp.status, _decompress(resp.read(), enc)
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        enc = e.headers.get("Content-Encoding") if e.headers else None
        return e.code, _decompress(raw, enc)


def request_raw(method, url, headers=None, body=None, timeout=20):
    """发请求，返回 (status_code, text)。"""
    status, raw = request_bytes(method, url, headers, body, timeout)
    return status, raw.decode("utf-8", "replace")


def request_json(method, url, headers=None, body=None, timeout=20):
    """发请求并解析 JSON；解析失败返回 (status, None, text)。"""
    status, text = request_raw(method, url, headers, body, timeout)
    try:
        return status, json.loads(text) if text else {}, text
    except Exception:
        return status, None, text
