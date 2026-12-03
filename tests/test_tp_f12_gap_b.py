# -*- coding: utf-8 -*-
"""失败测乙（policy + pile_gate）：翻堆对账不得把间隔未满涂成可再翻绿。

夹具：PILE-南糯04 最近一条 TR-03 为 gap_hours=24、status=待翻（间隔未满）。
红相：ferment_rules 的 turn_gap 检查用 `status != 已翻` 把未满样例判成绿；
      阻断队列 triage 也没有间隔未满提示。
三红分属 turn_svc（甲）、policy/pile_gate（本测），须分服务救绿。
"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
TEST_DATA = ROOT / ".testdata_gap_b"
os.environ["TEAPILE_DATA"] = str(TEST_DATA)

import db  # noqa: E402
from db import connect, ensure_db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import pile_gate  # noqa: E402
from services.ferment_rules import readiness_from_snapshot  # noqa: E402
from services.policy import MIN_TURN_GAP_HOURS, is_turn_gap_satisfied  # noqa: E402

PILE = "PILE-南糯04"


def _reset() -> None:
    # db 在首次导入时已固化 DB_PATH，这里显式重绑到本模块独立目录，杜绝跨模块串库。
    db.DATA = TEST_DATA
    db.DB_PATH = TEST_DATA / "teapile.sqlite3"
    shutil.rmtree(TEST_DATA, ignore_errors=True)
    ensure_db()
    seed_data()


def test_policy_gap_predicate():
    # 纯策略：未满即 False，达标即 True，与状态文案脱钩
    assert is_turn_gap_satisfied(24.0) is False
    assert is_turn_gap_satisfied(MIN_TURN_GAP_HOURS - 0.01) is False
    assert is_turn_gap_satisfied(MIN_TURN_GAP_HOURS) is True
    assert is_turn_gap_satisfied(72.0) is True


def test_readiness_turn_gap_is_red_when_under_gap():
    _reset()
    snap = pile_gate.snapshot(PILE)
    # 夹具仍是「待翻 + 24h」，不得因未翻而被涂绿
    assert snap["turn"]["gap_hours"] == 24.0

    check = next(c for c in snap["readiness"]["checks"] if c["code"] == "turn_gap")
    assert check["ok"] is False
    assert "24" in check["detail"]
    assert str(MIN_TURN_GAP_HOURS) in check["detail"]

    blocked_codes = [c["code"] for c in snap["readiness"]["blocked"]]
    assert "turn_gap" in blocked_codes


def test_readiness_turn_gap_green_when_compliant():
    _reset()
    # 同一快照换成达标间隔即翻绿，证明读的是间隔达标集合而非状态字眼
    snap = pile_gate.snapshot(PILE)
    snap["turn"]["gap_hours"] = MIN_TURN_GAP_HOURS
    ready = readiness_from_snapshot(snap)
    check = next(c for c in ready["checks"] if c["code"] == "turn_gap")
    assert check["ok"] is True


def test_triage_lists_under_gap_pile():
    _reset()
    triage = pile_gate.triage()
    hits = [i for i in triage["items"] if i["ref"] == PILE and "间隔" in i["text"]]
    assert hits, "间隔未满的 PILE-南糯04 必须出现在阻断队列"
    assert "24" in hits[0]["text"]
    assert str(MIN_TURN_GAP_HOURS) in hits[0]["text"]

    # 达标间隔的批不得被误报为间隔未满
    with connect() as conn:
        under = conn.execute(
            "SELECT DISTINCT pile_no FROM turn_log WHERE gap_hours < ?", (MIN_TURN_GAP_HOURS,)
        ).fetchall()
    under_refs = {r["pile_no"] for r in under}
    for item in triage["items"]:
        if "间隔" in item["text"]:
            assert item["ref"] in under_refs
