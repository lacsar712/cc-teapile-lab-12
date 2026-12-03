# -*- coding: utf-8 -*-
"""race_tp_gap_12 · 同一批两端同时再翻的并发争用脚本（真实 HTTP）。

场景：PILE-南糯04 距上次翻堆间隔未满（夹具 TR-03 = 24h，下限 48h），
两名翻堆员同窗并发点「已翻」。
收口断言：
  1) 两个再翻请求都失败（HTTP 400，拒因停在间隔详情条）；
  2) 翻堆条数不动，没有任何一条偷翻落库（不叠双份已翻）。

用法：
  python3 race_tp_gap_12.py [base_url]
默认 base_url=http://127.0.0.1:13511（docker-compose 映射口）；
本地直起 waitress 时可传 http://127.0.0.1:13500。
仅用标准库，避免第三方依赖。
"""
from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DEFAULT_BASE = "http://127.0.0.1:13511"
PILE = "PILE-南糯04"
USERNAME = "dispatcher"
PASSWORD = "teapile"


def _request(method: str, url: str, token: str | None = None, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Teapile-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8") or "{}")
        except json.JSONDecodeError:
            payload = {}
        return e.code, payload


def login(base: str) -> str:
    status, payload = _request(
        "POST", base + "/api/login",
        body={"username": USERNAME, "password": PASSWORD},
    )
    if status != 200 or not payload.get("token"):
        raise SystemExit(f"登录失败 status={status} payload={payload}")
    return str(payload["token"])


def turn_count(base: str, token: str) -> int:
    status, payload = _request("GET", base + "/api/turns", token=token)
    if status != 200:
        raise SystemExit(f"读取翻堆列表失败 status={status}")
    return len(payload.get("items") or [])


def re_turn(base: str, token: str, turn_no: str, barrier: threading.Barrier) -> dict:
    barrier.wait()  # 两端同时进闸，最大化争用
    status, payload = _request(
        "POST", base + "/api/turns", token=token,
        body={
            "turn_no": turn_no,
            "pile_no": PILE,
            "gap_hours": 24.0,
            "status": "已翻",
            "note": "race_tp_gap_12 并发偷再翻",
        },
    )
    return {"turn_no": turn_no, "status": status, "error": payload.get("error", "")}


def main() -> int:
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else DEFAULT_BASE
    print(f"[race_tp_gap_12] base={base} pile={PILE}")
    token = login(base)
    before = turn_count(base, token)
    print(f"[race_tp_gap_12] 并发前翻堆条数={before}")

    barrier = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda no: re_turn(base, token, no, barrier),
            ("TR-RACE12-甲", "TR-RACE12-乙"),
        ))
    for r in results:
        print(f"[race_tp_gap_12] {r['turn_no']} -> HTTP {r['status']} error={r['error']}")

    after = turn_count(base, token)
    print(f"[race_tp_gap_12] 并发后翻堆条数={after}")

    problems: list[str] = []
    if not all(r["status"] == 400 for r in results):
        problems.append("存在未满再翻请求未被拒绝（应全部 HTTP 400）")
    if not all("间隔" in r["error"] for r in results):
        problems.append("拒因未停在间隔详情条（应含「间隔」与小时数）")
    if after != before:
        problems.append(f"翻堆条数发生变化 {before} -> {after}（应不动，不得叠双份已翻）")

    if problems:
        for p in problems:
            print("[race_tp_gap_12][FAIL] " + p)
        return 1
    print("[race_tp_gap_12][PASS] 同窗两端再翻均被间隔闸拒绝，条数不动，无双份已翻。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
