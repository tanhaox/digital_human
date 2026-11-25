# -*- coding: utf-8 -*-
"""v3 叙事弧的「戏」— 节拍枚举与确定性派生 (1125 v3 导演改造 B/C/D 共用尺).

立意层 (②) 给叙事弧标节拍: beats {行号: 节拍} + turn_no 转折行 + geography 站位
+ audience_first 观众先知 + cast_wanted 建议建卡 (LLM 创作, 本模块归一执法)。
下游只读:
- ③ 写手: 案例弧的镜带节拍/转折行/站位三列 + 案例弧规则 + 心理词出口闸;
- ④ 导演: 全输入 + task/performance + 运镜只给「主体状态改变」的节拍。
没有 beats 的弧 = 非案例弧 (或存量集), 下游一切照旧 (零扰动)。
"""
from __future__ import annotations

import re
from typing import Any

BEATS = ("讲解", "铺垫", "刺激", "反应", "转折", "落点", "概念")
# 镜节拍 = 槽内各行节拍里最有戏的一个 (s6 = 讲解+刺激 → 刺激镜)
BEAT_RANK = {b: i for i, b in enumerate(
    ("转折", "刺激", "落点", "反应", "铺垫", "概念", "讲解"))}
# 运镜只给「主体状态改变」的节拍 (④ 规则; 其余节拍的运镜确定性降固定)
MOVE_BEATS = ("转折", "刺激", "反应", "落点")

# 心理词/结果词 (③ 画面句与 ④ motion 的出口闸): 写了 = 没翻成手/眼/肩/嘴的可见动作。
# 只收「不可能是纯外观描述」的词 — 怒视/睁大眼/落泪/嘴角上扬 是可见动作, 不收。
MENTAL_WORDS = (
    # 怒 / 怕 / 愣
    "愤怒", "怒气", "恼怒", "怒火", "怒容", "气恼", "气愤", "气得",
    "慌张", "慌乱", "惊慌", "心慌", "恐慌", "恐惧", "害怕", "惧怕", "畏惧", "吓得",
    "愣住", "愣了", "怔住", "怔了", "呆住", "呆了", "震惊", "惊讶", "诧异",
    "愕然", "错愕", "吃惊",
    # 羞 / 愧
    "羞愧", "羞耻", "自卑", "自责", "内疚", "愧疚", "后悔", "悔恨",
    # 同情 / 失望 / 忧
    "同情", "怜悯", "恻隐",
    "失望", "绝望", "沮丧", "颓丧", "气馁", "无助",
    "焦虑", "不安", "担忧", "担心", "忧虑", "紧张", "尴尬",
    # 傲 / 释
    "得意", "骄傲", "傲慢", "自负", "轻蔑", "鄙夷",
    "释然", "释怀", "宽慰",
    # 悟 / 想
    "顿悟", "醒悟", "觉悟", "恍然", "明白了", "意识到", "想起", "回忆起",
    "思考", "沉思", "思索", "琢磨",
    # 悲 / 喜
    "悲伤", "悲哀", "悲痛", "哀伤", "伤心", "难过", "痛苦", "心碎",
    "高兴", "喜悦", "开心", "快乐", "欣喜", "兴奋", "激动", "感动",
    # 其他
    "犹豫", "迟疑", "纠结", "无奈", "委屈", "决心",
    "感到", "觉得", "以为",
)
_MENTAL_RE = re.compile("|".join(re.escape(w) for w in MENTAL_WORDS))


def is_case_arc(arc: dict[str, Any] | None) -> bool:
    """案例弧 = 立意层标了节拍的叙事弧 (没有 beats 键/空 = 非案例或存量)。"""
    return bool((arc or {}).get("beats"))


def arc_beats(arc: dict[str, Any] | None) -> dict[int, str]:
    """弧的 beats → {行号(int): 节拍}; 非法/缺省 → {}。"""
    out: dict[int, str] = {}
    if not isinstance((arc or {}).get("beats"), dict):
        return out
    for k, v in (arc.get("beats") or {}).items():
        try:
            out[int(k)] = str(v)
        except (TypeError, ValueError):
            continue
    return out


def turn_no(arc: dict[str, Any] | None) -> int | None:
    try:
        return int((arc or {}).get("turn_no"))
    except (TypeError, ValueError):
        return None


def norm_beats(raw: Any, valid_nos: set[int]) -> dict[int, str]:
    """LLM beats → {行号: 节拍} (确定性归一).

    只收本弧有效行; 节拍值归一到枚举 (含枚举词即收: 「转折点」→转折);
    「转折」至多 1 行 (取行号最小者, 其余降「反应」)。空 = 非案例弧。"""
    if not isinstance(raw, dict):
        return {}
    out: dict[int, str] = {}
    for k, v in raw.items():
        try:
            no = int(str(k).strip())
        except (TypeError, ValueError):
            continue
        if no not in valid_nos:
            continue
        val = str(v or "")
        hit = next((b for b in BEAT_RANK if b in val), "")
        if hit:
            out[no] = hit
    turns = sorted(no for no, b in out.items() if b == "转折")
    for no in turns[1:]:
        out[no] = "反应"
    return out


def norm_turn(raw: Any, beats: dict[int, str]) -> int | None:
    """turn_no 归一: 必须是本弧有节拍的有效行; 该行没标「转折」而别处也没有 →
    信 LLM 的 turn_no, 把这一行升为转折 (补投成本 > 一次归一)。"""
    try:
        no = int(raw)
    except (TypeError, ValueError):
        return None
    if no not in beats:
        return None
    if beats.get(no) != "转折" and "转折" not in beats.values():
        beats[no] = "转折"
    return no if beats.get(no) == "转折" else None


def dump_beats(beats: dict[int, str]) -> dict[str, str]:
    """落盘形态: 键为字符串 (JSON 往返稳定), 行号升序。"""
    return {str(k): beats[k] for k in sorted(beats)}


def shot_beat(line_refs: Any, arc: dict[str, Any] | None) -> str:
    """镜的节拍 = 槽内各行节拍里最有戏的一个; 无节拍 → ""。"""
    b = arc_beats(arc)
    hits = [b[n] for n in (line_refs or []) if n in b]
    return min(hits, key=lambda x: BEAT_RANK.get(x, 99)) if hits else ""


def mental_hits(text: Any) -> list[str]:
    """文本里的心理词/结果词 (按出现序去重)。"""
    return list(dict.fromkeys(_MENTAL_RE.findall(str(text or ""))))


def remap_beats_on_split(arc: dict[str, Any], targets: dict[int, Any]) -> None:
    """③ 拆行后行号漂移 → beats/turn_no 同步 (在 lines 重编号之前, 按原行号调).

    targets = {被拆的原行号: …}; 拆后 = 原行号留前半, 后半占下一号, 之后的行
    整体后移。原行节拍两半同承; 若原行是「转折」→ 前半降「铺垫」、转折落后半
    (拆点在标点: 先给条件后给反转是口播常态), turn_no 跟到后半。"""
    beats = arc_beats(arc)
    if not beats or not targets:
        return
    new: dict[int, str] = {}
    for no, b in beats.items():
        before = sum(1 for t in targets if t < no)       # 前方被拆的行: 整体平移
        if no in targets:
            new[no + before] = "铺垫" if b == "转折" else b
            new[no + before + 1] = b
        else:
            new[no + before] = b
    arc["beats"] = dump_beats(new)
    tn = turn_no(arc)
    if tn is not None:
        arc["turn_no"] = tn + sum(1 for t in targets if t < tn) + (1 if tn in targets else 0)


def drama_cols(line_refs: Any, arc: dict[str, Any] | None,
               line_of: dict[int, dict] | None = None) -> tuple[str, str, str]:
    """(本镜节拍, 本弧转折行, 站位) — ③ 写手 / ♻️ 重做 / ④ 导演 三处同列同尺。

    转折行 = 「L26 后来他才知道…」(行号 + 口播原文前 40 字, 无行文本只给行号)。"""
    if not is_case_arc(arc):
        return "", "", ""
    beat = shot_beat(line_refs, arc)
    tn = turn_no(arc)
    turn = ""
    if tn is not None:
        txt = str((line_of or {}).get(tn, {}).get("text") or "").strip()
        turn = f"L{tn} {txt[:40]}".strip()
    return beat, turn, str(arc.get("geography") or "")[:80]
