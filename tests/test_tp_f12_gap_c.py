# -*- coding: utf-8 -*-
"""失败测丙（争用）：同一批两端同时再翻，间隔未满时只许失败，不得叠双份已翻。

夹具：PILE-南糯04 最近一条 TR-03 为 gap_hours=24（下限 48h），间隔未满。
两名翻堆员并发点「已翻」：红相下两条都可能写成功（行数 +2）。
收口：同窗再翻只许失败——两条均拒、翻堆条数不动、无新「已翻」。
"""
import os
import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
TEST_DATA = ROOT / ".testdata_gap_c"
os.environ["TEAPILE_DATA"] = str(TEST_DATA)

import db  # noqa: E402
from db import connect, ensure_db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import turn_svc  # noqa: E402

PILE = "PILE-南糯04"


def _reset() -> None:
    # db 在首次导入时已固化 DB_PATH，这里显式重绑到本模块独立目录，杜绝跨模块串库。
    db.DATA = TEST_DATA
    db.DB_PATH = TEST_DATA / "teapile.sqlite3"
    shutil.rmtree(TEST_DATA, ignore_errors=True)
    ensure_db()
    seed_data()


def _turn_count() -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) AS c FROM turn_log").fetchone()["c"]


def test_concurrent_under_gap_re_turn_both_fail():
    _reset()
    before = _turn_count()
    barrier = threading.Barrier(2)
    results: list[dict] = []
    lock = threading.Lock()

    def worker(turn_no: str) -> None:
        barrier.wait()  # 两端同时进闸
        try:
            turn_svc.create_item(
                {
                    "turn_no": turn_no,
                    "pile_no": PILE,
                    "gap_hours": 24.0,
                    "status": "已翻",
                    "note": "并发偷再翻",
                },
                "dispatcher",
            )
            with lock:
                results.append({"turn_no": turn_no, "ok": True})
        except ValueError as e:
            with lock:
                results.append({"turn_no": turn_no, "ok": False, "error": str(e)})

    t1 = threading.Thread(target=worker, args=("TR-GAP-C-甲",))
    t2 = threading.Thread(target=worker, args=("TR-GAP-C-乙",))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    assert len(results) == 2
    # 同窗再翻只许失败
    assert all(not r["ok"] for r in results), results
    assert all("间隔" in r["error"] for r in results)

    # 收口：条数不动，两条偷翻均未落库，已翻数不双份
    assert _turn_count() == before
    with connect() as conn:
        leaked = conn.execute(
            "SELECT COUNT(*) AS c FROM turn_log WHERE turn_no IN (?, ?)",
            ("TR-GAP-C-甲", "TR-GAP-C-乙"),
        ).fetchone()["c"]
        done = conn.execute(
            "SELECT COUNT(*) AS c FROM turn_log WHERE pile_no=? AND status='已翻'", (PILE,)
        ).fetchone()["c"]
    assert leaked == 0
    assert done == 0
