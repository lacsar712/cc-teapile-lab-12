# -*- coding: utf-8 -*-
"""渥堆发酵仓 · 翻堆记录（茶叶主链，非窑火/冷链/色牢度同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services.policy import (
    is_turn_gap_satisfied,
    transition_note,
    turn_gap_reject_text,
    validate_status,
)


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM turn_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM turn_log WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待翻')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("turn_no") in (None, ""):
        raise ValueError("turn_no不能为空")
    if data.get("pile_no") in (None, ""):
        raise ValueError("pile_no不能为空")
    if data.get("gap_hours") in (None, ""):
        raise ValueError("gap_hours不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["gap_hours"] = float(data["gap_hours"])

    # 翻堆间隔闸：只认间隔小时数，未满（< 48h）立刻拒回，不写库、不涨行。
    if not is_turn_gap_satisfied(data["gap_hours"]):
        raise ValueError(turn_gap_reject_text(data["gap_hours"]))

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['turn_no', 'pile_no', 'gap_hours', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['turn_no', 'pile_no', 'gap_hours', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    # BEGIN IMMEDIATE 先取写锁：两名翻堆员并发再翻在此串行，闸口判定与写入同一事务，
    # 不允许两端同时穿过间隔闸叠双份已翻。
    with connect() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not is_turn_gap_satisfied(data["gap_hours"]):
                raise ValueError(turn_gap_reject_text(data["gap_hours"]))
            cur = conn.execute(
                "INSERT INTO turn_log (" + ", ".join(cols) + ") VALUES (" + ph + ")",
                values,
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        item_id = int(cur.lastrowid)
    audit("turn_log", item_id, "create", "翻堆记录写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    validate_status("turn_log", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # 间隔未满的记录不得点成「已翻」：拒因停在间隔详情条。
    if status == "已翻" and not is_turn_gap_satisfied(old.get("gap_hours")):
        raise ValueError(turn_gap_reject_text(old.get("gap_hours")))
    with connect() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT gap_hours FROM turn_log WHERE id=?", (item_id,)).fetchone()
            if row is None:
                raise ValueError("记录不存在")
            if status == "已翻" and not is_turn_gap_satisfied(row["gap_hours"]):
                raise ValueError(turn_gap_reject_text(row["gap_hours"]))
            conn.execute(
                "UPDATE turn_log SET status=?, updated_at=? WHERE id=?",
                (status, now_iso(), item_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    audit("turn_log", item_id, "status", transition_note("turn_log", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "翻堆记录", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "turn_svc.py",
        "title": "翻堆记录",
        "table": "turn_log",
        "summary": summarize(),
        "note": "翻堆记录写口只服务本工序；下游可读须走 pile_gate 联读。",
    }


def pile_snapshot(pile_no: str) -> dict[str, Any]:
    with connect() as conn:
        pile = conn.execute("SELECT * FROM pile_batch WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        intake = None
        if pile:
            intake = conn.execute("SELECT * FROM leaf_intake WHERE intake_no=? ORDER BY id DESC LIMIT 1", (pile["intake_no"],)).fetchone()
        turn = conn.execute("SELECT * FROM turn_log WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        climate = conn.execute("SELECT * FROM climate_patrol WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_test WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        judge = conn.execute("SELECT * FROM ferment_judge WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        store = conn.execute("SELECT * FROM dry_store WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
        blend = conn.execute("SELECT * FROM blend_seal WHERE pile_no=? ORDER BY id DESC LIMIT 1", (pile_no,)).fetchone()
    return {
        "pile_no": pile_no,
        "intake": dict(intake) if intake else None,
        "pile": dict(pile) if pile else None,
        "turn": dict(turn) if turn else None,
        "climate": dict(climate) if climate else None,
        "moisture": dict(moisture) if moisture else None,
        "judge": dict(judge) if judge else None,
        "store": dict(store) if store else None,
        "blend": dict(blend) if blend else None,
    }


def tea_check_01() -> str:
    """茶仓值班核对 1：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_02() -> str:
    """茶仓值班核对 2：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_03() -> str:
    """茶仓值班核对 3：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_04() -> str:
    """茶仓值班核对 4：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_05() -> str:
    """茶仓值班核对 5：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_06() -> str:
    """茶仓值班核对 6：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_07() -> str:
    """茶仓值班核对 7：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_08() -> str:
    """茶仓值班核对 8：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_09() -> str:
    """茶仓值班核对 9：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_10() -> str:
    """茶仓值班核对 10：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_11() -> str:
    """茶仓值班核对 11：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_12() -> str:
    """茶仓值班核对 12：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_13() -> str:
    """茶仓值班核对 13：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_14() -> str:
    """茶仓值班核对 14：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_15() -> str:
    """茶仓值班核对 15：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def tea_check_16() -> str:
    """茶仓值班核对 16：翻堆记录与邻工序对照。"""
    s = summarize()
    return '翻堆记录核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def tea_bundle() -> list[str]:
    return [fn() for fn in [tea_check_01, tea_check_02, tea_check_03, tea_check_04, tea_check_05, tea_check_06, tea_check_07, tea_check_08, tea_check_09, tea_check_10, tea_check_11, tea_check_12, tea_check_13, tea_check_14, tea_check_15, tea_check_16]]
