# -*- coding: utf-8 -*-
"""SQLite 存储：账号、执行记录、设置。"""

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
# 可用 ZEEKR_DB 指定另一个库（演示 / 测试用，避免污染正式数据）
DB_PATH = os.environ.get("ZEEKR_DB") or os.path.join(DATA_DIR, "zeekr.db")

_lock = threading.Lock()


def _connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def db():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL DEFAULT '',
                token TEXT NOT NULL DEFAULT '',
                device_id TEXT DEFAULT '',
                account_id TEXT DEFAULT '',
                nickname TEXT DEFAULT '',
                platform TEXT DEFAULT '',
                exp_ms INTEGER DEFAULT 0,
                created_at TEXT DEFAULT '',
                last_run_at TEXT DEFAULT '',
                last_ok INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER,
                account_name TEXT DEFAULT '',
                mode TEXT DEFAULT '',
                ok INTEGER DEFAULT 0,
                day TEXT DEFAULT '',
                started_at TEXT DEFAULT '',
                finished_at TEXT DEFAULT '',
                duration REAL DEFAULT 0,
                steps INTEGER DEFAULT 0,
                debris INTEGER DEFAULT 0,
                lottery INTEGER DEFAULT 0,
                walk_val INTEGER DEFAULT 0,
                integral_val INTEGER DEFAULT 0,
                summary TEXT DEFAULT '',
                result_json TEXT DEFAULT '{}',
                log_json TEXT DEFAULT '[]'
            );

            CREATE INDEX IF NOT EXISTS idx_runs_day ON runs(day);
            CREATE INDEX IF NOT EXISTS idx_runs_account ON runs(account_id);

            CREATE TABLE IF NOT EXISTS kv (
                k TEXT PRIMARY KEY,
                v TEXT DEFAULT ''
            );
            """
        )
        # 老库补列（手机号登录要记录设备号，签到请求头会带同一个）
        try:
            conn.execute("ALTER TABLE accounts ADD COLUMN device_id TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass


# ---------------- 账号 ----------------

def list_accounts():
    with db() as conn:
        rows = conn.execute("SELECT * FROM accounts ORDER BY id ASC").fetchall()
    return [dict(r) for r in rows]


def get_account(acc_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM accounts WHERE id=?", (acc_id,)).fetchone()
    return dict(row) if row else None


def add_account(name, token, meta, device_id=""):
    with _lock, db() as conn:
        cur = conn.execute(
            """INSERT INTO accounts(name, token, device_id, account_id, nickname, platform, exp_ms, created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                name or "",
                token,
                device_id or "",
                meta.get("account_id", ""),
                meta.get("nickname", ""),
                meta.get("source_platform", ""),
                int(meta.get("exp_ms") or 0),
                time.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        return cur.lastrowid


def update_account(acc_id, name=None, token=None, meta=None, device_id=None):
    fields, values = [], []
    if name is not None:
        fields.append("name=?")
        values.append(name)
    if token is not None:
        fields.append("token=?")
        values.append(token)
    if device_id is not None:
        fields.append("device_id=?")
        values.append(device_id)
    if meta:
        fields += ["account_id=?", "nickname=?", "platform=?", "exp_ms=?"]
        values += [
            meta.get("account_id", ""),
            meta.get("nickname", ""),
            meta.get("source_platform", ""),
            int(meta.get("exp_ms") or 0),
        ]
    if not fields:
        return
    values.append(acc_id)
    with _lock, db() as conn:
        conn.execute("UPDATE accounts SET %s WHERE id=?" % ",".join(fields), values)


def delete_account(acc_id):
    with _lock, db() as conn:
        conn.execute("DELETE FROM accounts WHERE id=?", (acc_id,))


def touch_account(acc_id, ok):
    with _lock, db() as conn:
        conn.execute(
            "UPDATE accounts SET last_run_at=?, last_ok=? WHERE id=?",
            (time.strftime("%Y-%m-%d %H:%M:%S"), 1 if ok else 0, acc_id),
        )


# ---------------- 执行记录 ----------------

def save_run(record):
    with _lock, db() as conn:
        cur = conn.execute(
            """INSERT INTO runs(account_id, account_name, mode, ok, day, started_at, finished_at,
                                duration, steps, debris, lottery, walk_val, integral_val,
                                summary, result_json, log_json)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                record.get("account_id"),
                record.get("account_name", ""),
                record.get("mode", ""),
                1 if record.get("ok") else 0,
                record.get("day", ""),
                record.get("started_at", ""),
                record.get("finished_at", ""),
                float(record.get("duration") or 0),
                int(record.get("steps") or 0),
                int(record.get("debris") or 0),
                int(record.get("lottery") or 0),
                int(record.get("walk_val") or 0),
                int(record.get("integral_val") or 0),
                record.get("summary", ""),
                json.dumps(record.get("result") or {}, ensure_ascii=False),
                json.dumps(record.get("lines") or [], ensure_ascii=False),
            ),
        )
        return cur.lastrowid


def list_runs(limit=30, account_id=None):
    sql = "SELECT id,account_id,account_name,mode,ok,day,started_at,duration,steps,debris,lottery,walk_val,integral_val,summary FROM runs"
    args = []
    if account_id:
        sql += " WHERE account_id=?"
        args.append(account_id)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with db() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def account_stats(acc_id):
    """单个账号的累计数据（抽屉头部用）。"""
    with db() as conn:
        row = conn.execute(
            """SELECT COUNT(*) n, SUM(ok) ok_n, SUM(debris) debris, SUM(walk_val) walk,
                      SUM(integral_val) integral, SUM(steps) steps, MAX(started_at) last_at
               FROM runs WHERE account_id=?""",
            (acc_id,),
        ).fetchone()
    return {
        "runs": int(row["n"] or 0),
        "ok": int(row["ok_n"] or 0),
        "debris": int(row["debris"] or 0),
        "walk": int(row["walk"] or 0),
        "integral": int(row["integral"] or 0),
        "steps": int(row["steps"] or 0),
        "last_at": row["last_at"] or "",
    }


def get_run(run_id):
    with db() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["result"] = json.loads(d.pop("result_json") or "{}")
    except Exception:
        d["result"] = {}
    try:
        d["lines"] = json.loads(d.pop("log_json") or "[]")
    except Exception:
        d["lines"] = []
    return d


def stats(days=14):
    """近 N 天按天的聚合 + 累计。"""
    from .crypto import cst_day, cst_day_shift

    today = cst_day()
    start = cst_day_shift(-(days - 1))
    with db() as conn:
        rows = conn.execute(
            """SELECT day, COUNT(*) n, SUM(ok) ok_n, SUM(debris) debris, SUM(lottery) lottery,
                      SUM(walk_val) walk_val, SUM(integral_val) integral_val, SUM(steps) steps
               FROM runs WHERE day>=? GROUP BY day ORDER BY day ASC""",
            (start,),
        ).fetchall()
        total = conn.execute(
            """SELECT COUNT(*) n, SUM(ok) ok_n, SUM(debris) debris, SUM(walk_val) walk_val,
                      SUM(integral_val) integral_val FROM runs"""
        ).fetchone()
        today_row = conn.execute(
            """SELECT COUNT(*) n, SUM(r.ok) ok_n,
                      COUNT(DISTINCT CASE WHEN r.ok=1 THEN r.account_id END) acc_ok
               FROM runs r JOIN accounts a ON a.id = r.account_id
               WHERE r.day=?""",
            (today,),
        ).fetchone()

    by_day = {r["day"]: dict(r) for r in rows}
    series = []
    for i in range(days):
        d = cst_day_shift(-(days - 1 - i))
        item = by_day.get(d) or {}
        series.append(
            {
                "day": d,
                "runs": int(item.get("n") or 0),
                "ok": int(item.get("ok_n") or 0),
                "debris": int(item.get("debris") or 0),
                "lottery": int(item.get("lottery") or 0),
                "walk": int(item.get("walk_val") or 0),
                "integral": int(item.get("integral_val") or 0),
                "steps": int(item.get("steps") or 0),
            }
        )
    return {
        "series": series,
        "total": {
            "runs": int(total["n"] or 0),
            "ok": int(total["ok_n"] or 0),
            "debris": int(total["debris"] or 0),
            "walk": int(total["walk_val"] or 0),
            "integral": int(total["integral_val"] or 0),
        },
        "today": {
            "runs": int(today_row["n"] or 0),
            "ok": int(today_row["ok_n"] or 0),
            "accounts_ok": int(today_row["acc_ok"] or 0),
        },
    }


def heatmap(days=70):
    """签到热力图：每天成功/失败次数。"""
    from .crypto import cst_day_shift

    start = cst_day_shift(-(days - 1))
    with db() as conn:
        rows = conn.execute(
            """SELECT day, SUM(ok) ok_n, COUNT(*) n FROM runs WHERE day>=? GROUP BY day""",
            (start,),
        ).fetchall()
    by_day = {r["day"]: (int(r["ok_n"] or 0), int(r["n"] or 0)) for r in rows}
    out = []
    for i in range(days):
        d = cst_day_shift(-(days - 1 - i))
        ok_n, n = by_day.get(d, (0, 0))
        out.append({"day": d, "ok": ok_n, "runs": n})
    return out


# ---------------- 通用键值（访问密钥、会话密钥等） ----------------

def get_kv(key, default=None):
    with db() as conn:
        row = conn.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["v"])
    except Exception:
        return row["v"]


def set_kv(key, value):
    with _lock, db() as conn:
        conn.execute(
            "INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (key, json.dumps(value, ensure_ascii=False)),
        )


# ---------------- 设置 ----------------

DEFAULT_SETTINGS = {
    "schedule_enabled": False,
    "window_start": "07:00",
    "window_end": "09:00",
    "claim_delay": 10,          # 主任务跑完后多久补领（分钟）
    "next_main_at": "",         # 下次主任务时间 YYYY-MM-DD HH:MM:SS
    "next_claim_at": "",        # 下次补领时间
    "steps": "",
    "notify": False,
}


def get_settings():
    """只返回白名单里的设置项。

    注意：kv 表里还存着 access_salt / access_digest / session_secret 等敏感值，
    绝不能整表返回——之前这里会把它们一起吐给前端。
    """
    with db() as conn:
        rows = conn.execute("SELECT k,v FROM kv").fetchall()
    out = dict(DEFAULT_SETTINGS)
    out["wxpusher_configured"] = False
    for r in rows:
        if r["k"] == "wxpusher_spt":
            out["wxpusher_configured"] = bool(json.loads(r["v"]))
        if r["k"] not in DEFAULT_SETTINGS:
            continue
        try:
            out[r["k"]] = json.loads(r["v"])
        except Exception:
            out[r["k"]] = r["v"]
    return out


def set_settings(patch):
    with _lock, db() as conn:
        for k, v in patch.items():
            if k in DEFAULT_SETTINGS or k == "wxpusher_spt":
                conn.execute(
                    "INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                    (k, json.dumps(v, ensure_ascii=False)),
                )
    return get_settings()
