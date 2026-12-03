# -*- coding: utf-8 -*-
"""失败测甲（turn_svc）：间隔未满偷再翻必须被写口拒绝，且翻堆条数不动。

夹具：PILE-南糯04 最近一条 TR-03 为 gap_hours=24（下限 48h），间隔未满。
红相：当前 turn_svc 不校验间隔，未满仍能写出「已翻」且行数上涨。
"""
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
TEST_DATA = ROOT / ".testdata_gap_a"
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


def _row(turn_no: str) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM turn_log WHERE turn_no=?", (turn_no,)).fetchone()
    return dict(r) if r else None


def test_under_gap_create_blocked_and_count_unchanged():
    _reset()
    before = _turn_count()

    with pytest.raises(ValueError) as ei:
        turn_svc.create_item(
            {
                "turn_no": "TR-GAP-A-偷翻",
                "pile_no": PILE,
                "gap_hours": 12.0,
                "status": "已翻",
                "note": "间隔未满偷再翻",
            },
            "dispatcher",
        )
    msg = str(ei.value)
    # 拒因必须落在间隔详情条语义上：点名间隔、对出小时数与下限
    assert "间隔" in msg
    assert "12" in msg
    assert "48" in msg

    # 收口：再翻条数不动
    assert _turn_count() == before
    assert _row("TR-GAP-A-偷翻") is None


def test_under_gap_status_flip_blocked():
    _reset()
    before = _turn_count()
    tr03 = _row("TR-03")
    assert tr03["status"] == "待翻"
    assert float(tr03["gap_hours"]) < 48.0

    with pytest.raises(ValueError) as ei:
        turn_svc.update_status(int(tr03["id"]), "已翻", "dispatcher")
    assert "间隔" in str(ei.value)

    # 原记录仍停在待翻，间隔仍未满，条数不动
    again = _row("TR-03")
    assert again["status"] == "待翻"
    assert float(again["gap_hours"]) == 24.0
    assert _turn_count() == before


def test_compliant_gap_still_allowed():
    _reset()
    before = _turn_count()
    item = turn_svc.create_item(
        {
            "turn_no": "TR-GAP-A-达标",
            "pile_no": PILE,
            "gap_hours": 48.0,
            "status": "已翻",
            "note": "间隔达标允许再翻",
        },
        "dispatcher",
    )
    assert item["status"] == "已翻"
    assert _turn_count() == before + 1
