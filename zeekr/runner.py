# -*- coding: utf-8 -*-
"""后台执行器：把签到放到线程里跑，日志增量拉取。"""

import threading
import time
import uuid

from . import store, wxpusher
from .core import ZeekrCheckin
from .crypto import cst_day, now_cst_str


class Job:
    def __init__(self, kind, params):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind  # single / batch / schedule
        self.params = params
        self.items = []
        self.lines = []
        self.status = "running"
        self.started_at = now_cst_str()
        self.finished_at = ""
        self.lock = threading.Lock()

    def add_line(self, level, text, acc=""):
        with self.lock:
            self.lines.append({"t": time.strftime("%H:%M:%S"), "level": level, "text": text, "acc": acc})

    def snapshot(self, since=0):
        with self.lock:
            lines = self.lines[since:]
            total = len(self.lines)
            return {
                "id": self.id,
                "status": self.status,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "lines": lines,
                "cursor": total,
                "items": [dict(i) for i in self.items],
            }


class JobManager:
    def __init__(self):
        self.jobs = {}
        self.busy_accounts = set()
        self.lock = threading.Lock()

    def get(self, job_id):
        return self.jobs.get(job_id)

    def start(self, accounts, params):
        """accounts: [{id, name, token}]；params: mode/steps/poll/..."""
        job = Job("batch" if len(accounts) > 1 else "single", params)
        with self.lock:
            self.jobs[job.id] = job
            # 只保留最近 30 个任务，避免内存里堆日志
            if len(self.jobs) > 30:
                for old in sorted(self.jobs.keys())[:-30]:
                    if self.jobs[old].status != "running":
                        self.jobs.pop(old, None)
        t = threading.Thread(target=self._run, args=(job, accounts, params), daemon=True)
        t.start()
        return job

    def _run(self, job, accounts, params):
        try:
            for idx, acc in enumerate(accounts):
                item = {
                    "account_id": acc["id"],
                    "run_id": None,
                    "name": acc.get("name") or acc.get("nickname") or acc.get("account_id") or ("账号 %d" % (idx + 1)),
                    "status": "running",
                    "ok": False,
                    "result": {},
                }
                with job.lock:
                    job.items.append(item)

                if acc["id"] in self.busy_accounts:
                    item["status"] = "skipped"
                    job.add_line("warn", "⏭ %s 正在执行中，跳过" % item["name"], item["name"])
                    continue

                self.busy_accounts.add(acc["id"])
                job.add_line("head", "▶ %s 开始执行 · %s" % (item["name"], params.get("mode", "all")), item["name"])
                started = time.time()
                checker = None
                try:
                    checker = ZeekrCheckin(
                        acc["token"],
                        mode=params.get("mode", "all"),
                        steps=params.get("steps", ""),
                        poll=bool(params.get("poll")),
                        verbose=bool(params.get("verbose")),
                        daily_steps=bool(params.get("daily_steps")),
                        appver=params.get("appver", ""),
                        device_id=acc.get("device_id") or "",
                        on_log=lambda e, name=item["name"]: job.add_line(e["level"], e["text"], name),
                    )
                    result = checker.run()
                except Exception as e:  # noqa: BLE001
                    result = {"ok": False, "error": str(e), "title": "❌ 执行异常"}
                    job.add_line("err", "⛔ 执行异常: %s" % e, item["name"])
                finally:
                    self.busy_accounts.discard(acc["id"])

                duration = round(time.time() - started, 1)
                item["ok"] = bool(result.get("ok"))
                item["status"] = "done"
                item["result"] = {
                    "title": result.get("title", ""),
                    "steps": result.get("steps", 0),
                    "debris": (result.get("claim") or {}).get("debris", 0),
                    "lottery": (result.get("claim") or {}).get("lottery", 0),
                    "walk": (result.get("claim") or {}).get("walk", 0),
                    "integral": (result.get("claim") or {}).get("integral", 0),
                    "failed": len((result.get("claim") or {}).get("failed") or []),
                    "conclusion": (result.get("claim") or {}).get("conclusion", ""),
                    "error": result.get("error", ""),
                    "duration": result.get("duration", duration),
                }

                store.touch_account(acc["id"], item["ok"])
                try:
                    run_id = store.save_run(
                        {
                            "account_id": acc["id"],
                            "account_name": item["name"],
                            "mode": params.get("mode", "all"),
                            "ok": item["ok"],
                            "day": cst_day(),
                            "started_at": job.started_at,
                            "finished_at": now_cst_str(),
                            "duration": result.get("duration", duration),
                            "steps": result.get("steps", 0),
                            "debris": (result.get("claim") or {}).get("debris", 0),
                            "lottery": (result.get("claim") or {}).get("lottery", 0),
                            "walk_val": (result.get("claim") or {}).get("walk", 0),
                            "integral_val": (result.get("claim") or {}).get("integral", 0),
                            "summary": result.get("title", ""),
                            "result": result,
                            "lines": checker.lines if checker else [],
                        }
                    )
                    item["run_id"] = run_id
                except Exception as e:  # noqa: BLE001
                    job.add_line("warn", "记录保存失败: %s" % e, item["name"])

                job.add_line(
                    "ok" if item["ok"] else "err",
                    "%s（%.1fs）"
                    % (result.get("title") or "执行结束", float(result.get("duration") or duration)),
                    item["name"],
                )
            wxpusher.notify_job(job, params.get("mode", "all"))
        finally:
            job.status = "done"
            job.finished_at = now_cst_str()


manager = JobManager()
