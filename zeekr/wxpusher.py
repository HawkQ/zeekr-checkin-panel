# -*- coding: utf-8 -*-
"""WxPusher SPT 极简推送。"""

import json
import logging
import re
from http.client import HTTPException

from . import net, store

URL = "https://wxpusher.zjiecode.com/api/send/message/simple-push"
MODE_NAMES = {"all": "全流程", "sign": "只签到", "claim": "只领取"}


def valid_spt(spt):
    return bool(re.fullmatch(r"SPT_[A-Za-z0-9_-]+", spt))


def send(spt, summary, content):
    body = json.dumps(
        {"spt": spt, "summary": summary, "content": content, "contentType": 1},
        ensure_ascii=False,
    )
    try:
        status, result, _ = net.request_json(
            "POST", URL, {"Content-Type": "application/json"}, body, timeout=8
        )
    except (OSError, HTTPException):
        return "无法连接 WxPusher，请检查网络"
    if not 200 <= status < 300:
        return "WxPusher 请求失败（HTTP %d）" % status
    if not isinstance(result, dict):
        return "WxPusher 返回格式异常"
    if result.get("code") != 1000:
        code = result.get("code")
        return (
            "WxPusher 拒绝推送（错误码 %d）" % code
            if type(code) is int
            else "WxPusher 拒绝推送，请检查 SPT"
        )
    return ""


def notify_job(job, mode):
    items = [item for item in job.items if item["status"] == "done"]
    if not items or not store.get_kv("notify", False):
        return
    spt = store.get_kv("wxpusher_spt")
    if not spt:
        return

    succeeded = sum(item["ok"] for item in items)
    mode_name = MODE_NAMES[mode]
    summary = "极氪签到 · %s · %d 成功 / %d 失败" % (
        mode_name, succeeded, len(items) - succeeded
    )
    lines = [summary, "开始时间（北京时间）：%s" % job.started_at]
    for item in items:
        status = "成功" if item["ok"] else "失败"
        title = item["result"]["title"]
        lines.append("%s：%s %s" % (item["name"], status, title))
    error = send(spt, summary, "\n".join(lines))
    if error:
        job.add_line("warn", error)
        logging.getLogger(__name__).warning("%s（任务 %s）", error, job.id)
