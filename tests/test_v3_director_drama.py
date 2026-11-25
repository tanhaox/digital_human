# -*- coding: utf-8 -*-
"""1125 v3 导演改造 D: ④ 导演拿到全量输入 + 任务/表演 + 运镜只给状态改变镜.

审计实锤: ④ 手里只有景别/运镜/一句主体运动/一句光影四个旋钮; 输入被截 (画面句
截 80 字, 本弧讲什么截 30 字, 本镜口播原文不给) → 导演回答不了「画面该给这句
旁白添什么」; EP1-3 机位 95% 固定且与节拍无关。"""
import sys

import pytest

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.routers import anim_v3
from app.services.anim_pipeline.v3_pipeline import arcs as v3arcs
from app.services.anim_pipeline.v3_pipeline import direct as vd

_TXT = {1: "先看第一步，识别刺激源。",
        3: "书里讲了个事，柯维在纽约地铁，几个孩子吵闹，他怒气冲天。",
        5: "后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。",
        7: "这就是刺激源——你以为是孩子吵，其实是你不知道的背景。",
        9: "书里提出，刺激与回应之间存在一段距离。",
        11: "成长和幸福的关键，就在于我们如何利用这段距离。"}
_GEO = "柯维坐画左靠窗；孩子们在过道里；父亲坐柯维身旁靠过道一侧"
_FIRST = "观众先看见父亲的状态, 再听到母亲刚去世"
_TURN = "L5 后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。"
_FIXED = {"kind": "固定", "dir": "", "amp": "", "speed": ""}
_PUSH = {"kind": "推", "dir": "", "amp": "小", "speed": "慢"}


def _lines():
    return [{"no": n, "mode": "comm" if n in _TXT else "unknown", "text": _TXT.get(n, "")}
            for n in range(1, 12)]


def _arc(case=True, **kw):
    a = {"arc_id": "A1", "type": "narr", "no_start": 1, "no_end": 11,
         "world": "行驶中的地铁车厢", "narrative": "柯维地铁见闻：从愤怒到同情的刺激源反转",
         "metaphor": "刺激源=看不见的乘客背景", "cast": ["史蒂芬·柯维"], "vocab": []}
    if case:
        a.update(beats={"1": "讲解", "3": "刺激", "5": "转折", "7": "落点",
                        "9": "概念", "11": "概念"},
                 turn_no=5, geography=_GEO, audience_first=_FIRST, cast_wanted=[])
    else:
        a.update(beats={}, turn_no=None, geography="", audience_first="", cast_wanted=[])
    a.update(kw)
    return a


def _shot(sid, refs, arc_id="A1", est=7.0):
    return {"sid": sid, "arc_id": arc_id, "arc_type": "narr", "line_refs": list(refs),
            "est_s": est, "narration": "".join(_TXT.get(n, "") for n in refs),
            "keyframe_zh": "全景地铁车厢：" + "车厢纵深由近处座椅延伸到远处车门，" * 6,
            "in_image_text": [], "text_layer": []}


def _d(size="中景", cam=None, task="推进动作", motion="吊环轻晃", **kw):
    return {"size": size, "cam": dict(cam or _FIXED), "task": task, "performance": "",
            "beat": "", "motion": motion, "light": "车厢顶灯冷白", **kw}


# ── 输入: 给全 ───────────────────────────────────────────────────

def test_batch_prompt_carries_full_input():
    """画面句全文 (不再截 80) + 本镜口播原文 + 节拍/转折行/站位/观众先知。"""
    kf = _shot("s1", [5])["keyframe_zh"]
    assert 100 < len(kf) < 400                                  # 远超旧版的 80 字截断
    line_of = {ln["no"]: ln for ln in _lines()}
    p = vd._batch_prompt([_shot("s1", [5])], {"A1": _arc()}, {"s1": "近景"}, line_of)
    head, row = p.splitlines()
    assert head == ("镜号|槽长|景别预填|视觉世界|本弧讲什么|画面句|口播原文|本镜节拍"
                    "|转折行|站位|观众先知")
    cells = row.split("|")
    assert cells[:5] == ["s1", "7.0s", "近景", "行驶中的地铁车厢",
                         "柯维地铁见闻：从愤怒到同情的刺激源反转"]
    assert cells[5] == kf[:400] and len(cells[5]) > 80          # 全文进提示
    assert cells[6] == _TXT[5]                                  # 本镜口播原文
    assert cells[7:10] == ["转折", _TURN, _GEO] and cells[10] == _FIRST
    assert len(cells) == 11


def test_batch_prompt_non_case_arc_keeps_column_positions():
    p = vd._batch_prompt([_shot("s1", [1])], {"A1": _arc(case=False)}, {}, None)
    row = p.splitlines()[1]
    assert row.count("|") == 10 and row.endswith("||||")       # 后四列留空, 列位不变
    assert _GEO not in row


def test_norm_task():
    assert vd._norm_task("主要是推进动作") == "推进动作"
    assert vd._norm_task("改变情绪") == "改变情绪" and vd._norm_task("施加压力") == "施加压力"
    assert vd._norm_task("随便写的") == "" and vd._norm_task(None) == ""


# ── 校验 ─────────────────────────────────────────────────────────

def test_validate_case_arc_rules():
    shots = [_shot("s1", [1, 3]), _shot("s2", [5]), _shot("s3", [9, 11])]
    direct = {"s1": _d("大场景", _PUSH, beat="刺激"),                  # 刺激镜: 运镜合法
              "s2": _d("近景", task="", motion="柯维愣住", beat="转折"),  # 无 task + 心理词
              "s3": _d("中景", _PUSH, beat="概念")}                      # 概念镜不许运镜
    iss = vd.validate(direct, shots, [_arc()])
    assert "s1" not in iss
    assert any("task「空」不在枚举内" in m for m in iss["s2"])
    assert any("motion 含心理/结果词 (愣住)" in m for m in iss["s2"])
    assert iss["s3"] == ["节拍「概念」镜只准固定 — 运镜只给 转折/刺激/反应/落点 镜 (主体状态改变才动)"]
    assert "弧级" not in iss or not any("转折镜" in m for m in iss["弧级"])


def test_validate_turn_shot_must_exist():
    shots = [_shot("s1", [1, 3]), _shot("s3", [9, 11])]            # L5 不在任何镜
    iss = vd.validate({"s1": _d("大场景"), "s3": _d("中景")}, shots, [_arc()])
    assert any("弧 A1 有转折行 L5 但无转折镜" in m for m in iss.get("弧级", []))
    assert all(k == "弧级" for k in iss)                           # 弧级 = 不拦闸


def test_validate_without_arcs_is_legacy():
    """存量口径: 不传 arcs / 弧无 beats — 旧数据缺 task、motion 带心理词都不报。"""
    shots = [_shot("s2", [5])]
    legacy = {"s2": {"size": "全景", "cam": dict(_FIXED), "motion": "柯维愣住, 满心同情",
                     "light": "x"}}                         # 全景 = 不触景深配额, 只看戏律
    assert vd.validate(legacy, shots) == {}
    assert vd.validate(legacy, shots, []) == {}
    assert vd.validate(legacy, shots, [_arc(case=False)]) == {}
    assert vd.validate(legacy, shots, None) == {}


def test_sys_prompt_has_task_performance_and_camera_rule():
    assert "改变情绪 / 推进动作 / 施加压力" in vd._SYS
    assert "motion 就是 performance" in vd._SYS and "闭口" in vd._SYS
    assert "运镜只给 转折/刺激/反应/落点 镜" in vd._SYS
    assert '"task":"推进动作","performance":' in vd._SYS
    assert vd.MOVE_BEATS == ("转折", "刺激", "反应", "落点") and vd.TASKS


# ── 生成 ─────────────────────────────────────────────────────────

def _llm(monkeypatch, replies, seen):
    from app.services import llm_service

    def fake_chat(sys_p, prompt, **kw):
        seen.append((sys_p, prompt))
        import json
        rows = replies[min(len(seen) - 1, len(replies) - 1)]
        return json.dumps({"shots": rows}, ensure_ascii=False)
    monkeypatch.setattr(llm_service.get_llm_service().__class__, "chat",
                        staticmethod(fake_chat), raising=False)


def _row(sid, size, cam=None, task="推进动作", perf="", motion="一只吊环从横杆上脱落掉下"):
    return {"sid": sid, "size": size, "cam": dict(cam or _FIXED), "task": task,
            "performance": perf, "motion": motion, "light": "车厢顶灯冷白"}


# 样例事件槽都带主体主动做的动作 (1125 废镜闸: 眼神/站姿/风吹衣摆/细微肌肉变化不算动作)
_PERF1 = "柯维扶着座椅靠背站起身，抬手指向过道里追打的孩子"
_PERF2 = "孩子从男人膝边跑过，男人双手仍摊在膝上，头没有抬起"


def test_llm_fill_stores_drama_and_downgrades_camera(monkeypatch):
    """task/performance/beat 落库; 人物镜事件槽=performance; 概念镜运镜确定性降固定。"""
    rows = [_row("s1", "大场景", _PUSH, perf=_PERF1, motion="柯维睁开眼看向孩子"),
            _row("s2", "近景", task="改变情绪", perf=_PERF2, motion="男人缓缓抬头"),
            _row("s3", "中景", _PUSH),                           # 概念镜给了推
            _row("s4", "特写", task="主要是推进动作", motion="吊环轻轻晃动")]
    seen: list = []
    _llm(monkeypatch, [rows], seen)                              # 补投同稿 → 沿用首版
    shots = [_shot("s1", [1, 3]), _shot("s2", [5]), _shot("s3", [9, 11]),
             _shot("s4", [1], arc_id="A2")]
    line_of = {ln["no"]: ln for ln in _lines()}
    direct = vd._llm_fill(shots, [_arc(), _arc(case=False, arc_id="A2")],
                          {s["sid"]: "中景" for s in shots}, line_of=line_of)
    assert len(seen) == 2                                        # 概念镜运镜不达标 → 补投一次
    assert "节拍「概念」镜只准固定" in seen[1][1]
    assert seen[0][1].splitlines()[0].endswith("|站位|观众先知")
    assert direct["s1"]["cam"]["kind"] == "推" and direct["s1"]["beat"] == "刺激"
    assert direct["s1"]["task"] == "推进动作" and direct["s1"]["performance"] == _PERF1
    assert direct["s1"]["motion"] == _PERF1                      # 事件槽 = 闭口表演
    assert direct["s2"]["task"] == "改变情绪" and direct["s2"]["beat"] == "转折"
    assert direct["s2"]["motion"] == _PERF2
    assert direct["s3"]["cam"] == dict(_FIXED) and direct["s3"]["beat"] == "概念"
    assert direct["s4"]["beat"] == "" and direct["s4"]["task"] == "推进动作"
    assert direct["s4"]["motion"] == "吊环轻轻晃动"              # 空镜照旧
    assert vd.validate(direct, shots, [_arc(), _arc(case=False, arc_id="A2")]) == {}


def test_llm_fill_clean_batch_single_call(monkeypatch):
    rows = [_row("s1", "大场景", _PUSH, perf=_PERF1, motion=_PERF1),
            _row("s2", "近景", task="改变情绪", perf=_PERF2, motion=_PERF2)]
    seen: list = []
    _llm(monkeypatch, [rows], seen)
    shots = [_shot("s1", [1, 3]), _shot("s2", [5])]
    vd._llm_fill(shots, [_arc()], {}, line_of={ln["no"]: ln for ln in _lines()})
    assert len(seen) == 1


def test_llm_fill_retries_on_mental_performance(monkeypatch):
    seen: list = []
    _llm(monkeypatch, [[_row("s2", "近景", task="改变情绪",
                             perf="柯维愤怒地攥紧拳, 满心同情", motion="x")],
                       [_row("s2", "近景", task="改变情绪",
                             perf="柯维攥紧拳砸在座椅扶手上，起身走向车门", motion="x")]], seen)
    shots = [_shot("s2", [5])]
    direct = vd._llm_fill(shots, [_arc()], {}, line_of={ln["no"]: ln for ln in _lines()})
    assert len(seen) == 2 and "表演含心理/结果词 (愤怒/同情)" in seen[1][1]
    assert direct["s2"]["motion"] == "柯维攥紧拳砸在座椅扶手上，起身走向车门"
    assert not any(k != "弧级" for k in vd.validate(direct, shots, [_arc()]))


def test_llm_fill_checks_mental_words_in_non_case_arcs_too(monkeypatch):
    """生成时所有弧一样严 (新产出的出口); 校验器对存量只查案例弧。"""
    seen: list = []
    _llm(monkeypatch, [[_row("s4", "特写", motion="技术员慌张地抬起头")],
                       [_row("s4", "特写", motion="技术员猛地转身，一把按住控制台上的按钮")]], seen)
    shots = [_shot("s4", [1], arc_id="A2")]
    direct = vd._llm_fill(shots, [_arc(case=False, arc_id="A2")], {}, None)
    assert len(seen) == 2 and "表演含心理/结果词 (慌张)" in seen[1][1]
    assert direct["s4"]["motion"] == "技术员猛地转身，一把按住控制台上的按钮"


def test_llm_fill_missing_task_after_retry_gets_neutral_default(monkeypatch):
    """补投后 task 仍缺: 程序兜底最中性的「推进动作」— ④ 页无 task 编辑面, 不留死闸。"""
    seen: list = []
    _llm(monkeypatch, [[_row("s2", "近景", task="", perf=_PERF2, motion=_PERF2)]], seen)
    shots = [_shot("s2", [5])]
    direct = vd._llm_fill(shots, [_arc()], {}, None)
    assert len(seen) == 2 and "task「空」不在枚举内" in seen[1][1]
    assert direct["s2"]["task"] == "推进动作"
    assert not any(k != "弧级" for k in vd.validate(direct, shots, [_arc()]))   # 无镜级问题


# ── 端点: 手改保存不抹戏字段 / ② 选角可改 ────────────────────────

def _patch_router(monkeypatch, doc):
    import app.services.anim_pipeline.shots as shots_mod
    monkeypatch.setattr(anim_v3.anim_service, "resolve_ep", lambda b, e: (b, "测试书"))
    monkeypatch.setattr(anim_v3, "_line_gate", lambda *a, **k: None)
    monkeypatch.setattr(anim_v3, "_load_v3_doc", lambda bt, ep: doc)
    monkeypatch.setattr(shots_mod, "save", lambda d: None)


def test_direct_save_keeps_drama_fields(monkeypatch):
    doc = {"v3": {"lines": _lines(), "arcs": [_arc()], "shots": [_shot("s1", [5])],
                 "direct": {"s1": dict(_d("近景", task="改变情绪", motion="手收紧",
                                          performance="手收紧", beat="转折"),
                                       motion_en="hand tightens", light_en="ceiling light")}}}
    _patch_router(monkeypatch, doc)
    body = anim_v3.DirectSaveBody(direct={"s1": {
        "size": "中景", "cam": dict(_PUSH), "motion": "柯维愣住", "light": "车厢顶灯冷白"}})
    r = anim_v3.v3_direct_save("b", 1, body)
    d = doc["v3"]["direct"]["s1"]
    assert d["task"] == "改变情绪" and d["performance"] == "手收紧" and d["beat"] == "转折"
    assert d["motion_en"] == "hand tightens" and d["light_en"] == "ceiling light"
    assert d["size"] == "中景" and d["motion"] == "柯维愣住" and d["cam"]["kind"] == "推"
    assert any("motion 含心理/结果词 (愣住)" in m for m in r["issues"]["s1"])
    assert r["gate"] is False
    # 页面传了 task/performance 才改
    _act = "他转过身，把文件夹重重放到桌上"
    body2 = anim_v3.DirectSaveBody(direct={"s1": {
        "size": "中景", "cam": dict(_FIXED), "motion": _act, "light": "车厢顶灯冷白",
        "task": "施加压力", "performance": _act}})
    r2 = anim_v3.v3_direct_save("b", 1, body2)
    d2 = doc["v3"]["direct"]["s1"]
    assert d2["task"] == "施加压力" and d2["performance"] == _act and r2["gate"] is True


def test_direct_save_without_case_arc_needs_no_task(monkeypatch):
    """存量形 (弧无 beats, 旧条目无 task): 手改保存不因缺 task 拦闸。"""
    doc = {"v3": {"lines": _lines(), "arcs": [_arc(case=False)], "shots": [_shot("s1", [5])],
                 "direct": {"s1": {"size": "近景", "cam": dict(_FIXED), "motion": "手收紧",
                                  "light": "x", "motion_en": "hand tightens"}}}}
    _patch_router(monkeypatch, doc)
    r = anim_v3.v3_direct_save("b", 1, anim_v3.DirectSaveBody(direct={"s1": {
        "size": "中景", "cam": dict(_FIXED), "motion": "手松开", "light": "x"}}))
    # 镜级零问题即放行 (弧级景深配额是整集口径的策略提醒, 单镜用例必触, 不拦闸)
    assert not any(k != "弧级" for k in r["issues"]) and r["gate"] is True


def test_concept_save_cast_edit_and_hint_refresh(monkeypatch):
    """② 页选角可改 (越界剔除/去重); 改对后「选角与口播不符」红字即消, 其他提示不丢。"""
    lines = _lines()
    doc = {"v3": {"lines": lines, "arcs": [_arc(cast=["史蒂芬·柯维", "柯维儿子"])],
                  "arc_hints": ["A1 选角与口播不符: 柯维儿子 (本弧口播未点名) — 本页改选角, 或保留",
                                "A1 建议建卡: 地铁上的父亲 (口播点名但无卡) — 建不建由人定"],
                  "arc_issues": []}}
    _patch_router(monkeypatch, doc)
    cards = {"史蒂芬·柯维": "x", "柯维儿子": "y", "地铁上的父亲": "z"}
    monkeypatch.setattr(v3arcs, "_card_catalog", lambda bt: dict(cards))
    r = anim_v3.v3_concept_save("b", 1, anim_v3.ArcSaveBody(arcs=[{
        "arc_id": "A1", "cast": ["史蒂芬·柯维", "路人甲", "史蒂芬·柯维"]}]))
    assert doc["v3"]["arcs"][0]["cast"] == ["史蒂芬·柯维"] and r["edited"] == 1
    assert r["gate"] is True
    assert not any("选角与口播不符" in h for h in doc["v3"]["arc_hints"])
    assert any("建议建卡: 地铁上的父亲" in h for h in doc["v3"]["arc_hints"])
    # 不发 cast = 原值不动; 字符串「、」分隔也认
    r2 = anim_v3.v3_concept_save("b", 1, anim_v3.ArcSaveBody(arcs=[{"arc_id": "A1"}]))
    assert doc["v3"]["arcs"][0]["cast"] == ["史蒂芬·柯维"] and r2["edited"] == 0
    anim_v3.v3_concept_save("b", 1, anim_v3.ArcSaveBody(
        arcs=[{"arc_id": "A1", "cast": "史蒂芬·柯维、地铁上的父亲"}]))
    assert doc["v3"]["arcs"][0]["cast"] == ["史蒂芬·柯维", "地铁上的父亲"]
    assert any("A1 选角与口播不符: 地铁上的父亲" in h for h in doc["v3"]["arc_hints"])


def test_concept_save_merge_matches_by_range_and_unions_beats(monkeypatch):
    """② 页合并后前端重编号发回 (旧 A3 变 A2): 按行区间找旧弧 = 合并点之后不错位;
    合并弧把被并弧的节拍并进来 (节拍按行号标, 行号没变)。"""
    lines = _lines()
    doc = {"v3": {"lines": lines, "arc_issues": [], "arc_hints": [], "arcs": [
        _arc(arc_id="A1", no_start=1, no_end=5, narrative="甲",
             beats={"1": "讲解", "3": "刺激", "5": "转折"}, turn_no=5),
        _arc(arc_id="A2", no_start=7, no_end=9, narrative="乙",
             beats={"7": "落点", "9": "概念"}, turn_no=None),
        _arc(arc_id="A3", no_start=11, no_end=11, narrative="丙", cast=["史蒂芬·柯维"],
             beats={"11": "概念"}, turn_no=None)]}}
    _patch_router(monkeypatch, doc)
    # 前端把 A2 并进 A1 后重编号: 旧 A3 以新 id「A2」发回
    r = anim_v3.v3_concept_save("b", 1, anim_v3.ArcSaveBody(arcs=[
        {"arc_id": "A1", "no_start": 1, "no_end": 9},
        {"arc_id": "A2", "no_start": 11, "no_end": 11}]))
    arcs = doc["v3"]["arcs"]
    assert [a["arc_id"] for a in arcs] == ["A1", "A2"] and r["gate"] is True
    assert arcs[0]["narrative"] == "甲" and arcs[0]["no_end"] == 9
    assert arcs[0]["beats"] == {"1": "讲解", "3": "刺激", "5": "转折",
                                "7": "落点", "9": "概念"} and arcs[0]["turn_no"] == 5
    # 旧病: 按 id 取到旧 A2 → narrative 成「乙」、选角丢失
    assert arcs[1]["narrative"] == "丙" and arcs[1]["cast"] == ["史蒂芬·柯维"]
    assert arcs[1]["beats"] == {"11": "概念"}


def test_concept_save_rejects_partial_arc_list_without_writing(monkeypatch):
    """1125 防误删 (API 只发部分弧实锤): 会让口播行失去弧归属的保存 → 409 且不落盘。"""
    lines = _lines()
    doc = {"v3": {"lines": lines, "arc_issues": [], "arc_hints": [], "arcs": [
        _arc(arc_id="A1", no_start=1, no_end=5, narrative="甲"),
        _arc(arc_id="A2", no_start=7, no_end=11, narrative="乙")]}}
    _patch_router(monkeypatch, doc)
    monkeypatch.setattr(v3arcs, "_card_catalog", lambda bt: {"史蒂芬·柯维": "x"})
    from fastapi import HTTPException
    # 只发 A2 (想改它的选角) — 旧版会把 A1 当被并弧删掉, L1-L5 成无主行
    with pytest.raises(HTTPException) as ei:
        anim_v3.v3_concept_save("b", 1, anim_v3.ArcSaveBody(
            arcs=[{"arc_id": "A2", "cast": ["史蒂芬·柯维"]}]))
    assert ei.value.status_code == 409 and "保存被拒 (未落盘)" in ei.value.detail
    assert [a["arc_id"] for a in doc["v3"]["arcs"]] == ["A1", "A2"]      # 原样未动
    assert doc["v3"]["arcs"][0]["narrative"] == "甲"
    # 全量发回 (页面行为): 改 A2 选角, A1 原样带上 → 正常保存
    r = anim_v3.v3_concept_save("b", 1, anim_v3.ArcSaveBody(arcs=[
        {"arc_id": "A1", "no_start": 1, "no_end": 5},
        {"arc_id": "A2", "no_start": 7, "no_end": 11, "cast": ["史蒂芬·柯维"]}]))
    assert r["gate"] is True and doc["v3"]["arcs"][1]["cast"] == ["史蒂芬·柯维"]


def test_retranslate_endpoint_only_touches_english(monkeypatch):
    """④ 定点补译端点: 只调 retranslate (画面句/导演参数不动), 落盘, 回报镜号; 冻结戳不摘。"""
    import app.services.anim_pipeline.v3_pipeline.redo as v3redo
    doc = {"v3": {"lines": _lines(), "arcs": [_arc(case=False)],
                  "shots": [_shot("s10", [1]), _shot("s33", [3])],
                  "frozen_at": "2026-11-25T10:45:00"}}
    _patch_router(monkeypatch, doc)
    seen: list = []
    monkeypatch.setattr(v3redo, "retranslate",
                        lambda d, sids: seen.append(list(sids)) or len(sids))
    r = anim_v3.v3_direct_retranslate(
        "b", 1, anim_v3.RetranslateBody(sids=["s10", "s33", "s99"]))   # s99 不存在 → 剔除
    assert seen == [["s10", "s33"]] and r == {"sids": ["s10", "s33"], "translated": 2}
    assert doc["v3"]["frozen_at"] == "2026-11-25T10:45:00"
    with pytest.raises(Exception) as ei:
        anim_v3.v3_direct_retranslate("b", 1, anim_v3.RetranslateBody(sids=["s99"]))
    assert getattr(ei.value, "status_code", None) == 422
