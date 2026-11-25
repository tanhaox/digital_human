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


# ── 废镜闸 (1125 用户看片判词: 「什么都不动、只有衣服动的镜 = 废镜」) ─────────────
# 事件槽必须有主体主动做的、看得见的动作。不算动作:
#   眼神 (望/看/目光/凝视)、站坐姿 (静立/坐在)、风带动的衣物头发 (风吹衣摆/随呼吸轻晃)、
#   细微肌肉变化 (手指收紧/喉结动/下颌绷住/手腕微微转动)、运镜 (镜头缓缓推向…)。
# 实锤 (高效能 ep4 ④ 首版 48 镜 24 镜中招): s9「静立于黄线之后, 衣角被风掀动」/
#   s27「一切静止」/ s28 事件槽只写了运镜 / s40·41「扶梯仰头望向墙顶」不爬。
_STILL_RE = re.compile(r"静止|一动不动|纹丝不动|一切不动")
_CAM_CLAUSE_RE = re.compile(
    r"^(镜头|画面|取景|视角|运镜)|镜头(缓缓|慢慢|轻轻|逐渐|徐徐|微微)?.{0,3}(推|拉|摇|移|升|降|凑|压|追)")
_WIND_RE = re.compile(r"随风|被风|风掀|风吹|风拂|山风|晨风|隧道风|的风|风轻轻|风持续|风掀起|"
                      r"随呼吸|随车身|轻晃|轻摆|微晃|拂动|飘动|轻颤|微颤")
_MICRO_RE = re.compile(r"(?:微微|轻轻)(?:转动|抬起|张开|晃动|摆动|侧|偏)")
# 名词里带动作字 (跑步机的「跑」/ 拉杆的「拉」) — 先挖掉再匹配
_DEAD_NOUN_RE = re.compile(r"跑步机|拉杆|推车|流水线|滑轨|转盘|弹簧|指南|拉链|推杆|拨盘|流苏|滚筒|"
                           r"摇篮|拉手|流派")
_ACTION_RE = re.compile(
    r"(?<![不没未无])(?:走(?!廊)|跑|迈|跨出|跨过|跨进|跨上|跨下|跨向|跨步|踏上|踏进|踏出|踩|蹲|跪|趴|躺|爬|攀|跳|扑|躲|闪身|闪过"
    r"|弯腰|俯身|俯下|起身|站起|坐下|直起身|挺直|挺起"
    r"|转身|转过身|转过|回头|转头|侧头|扭头|偏头|点头|摇头|歪头"
    r"|抬手|抬起手|举手|抬臂|伸手|伸出|伸向|探身|探手|下探|挥"
    r"|推开|推倒|推门|推回|推去|推了|推动|推走"
    r"|拉住|拉开|拉起|拉回|拉下|拉上|拉过|拉了|拉动|拽"
    r"|按下|按住|按在|按了|按上|按回"
    r"|拍下|拍在|拍了|拍桌|轻拍|敲|砸|扔|掷|抛|递出|递给|递了|接住|接过|捡|拾起|拎起"
    r"|提起|举起|举至|举到|举过|举向|扛"
    r"|放下|放到|放回|轻放|搁下|搁到"
    r"|打开|关上|掀开|翻开|翻动|合上|撕|擦过|擦去|擦了|擦拭|擦掉|指向|指着|戳"
    r"|捂|撑住|撑着|撑开|撑起|撑在|拨|拧|摘下|摘掉|脱下|脱掉|戴上"
    r"|皱眉|咬牙|张嘴|咧嘴|抿|咬|舔|眨|睁大|眯起|叹|深吸|呼气|吸气"
    r"|压下|斜压|压低|压向"
    r"|落下|掉下|升起|滑落|滑下|滑向|滑过|滚动|滚落|转动|旋转|亮起|熄灭|滴|流|涌|喷|裂|碎"
    r"|弹开|弹出|弹起|燃烧|融化|点了一下|点了点|点了下|抬起)")
_PART_RE = re.compile(r"手(?!机)|臂|腕|掌|拳|肘")   # 「抬起」的手部语境 (手机不算)
_BODY_OPEN_RE = re.compile(r"肩|胸|臂|手|腿|脚|步|姿势|身")   # 「双肩打开」≠「打开门」

DEAD_SHOT_MSG = ("废镜风险: 事件槽里没有主体主动做的动作 (眼神/站姿/风吹衣摆/细微肌肉变化/运镜都不算) — "
                 "写一个看得见的动作: 身体位移或关节动作 (迈步/转身/抬手/爬/推开门/放下…), "
                 "空镜写一个正在发生的物件事件 (灯亮起/门被推开/纸页翻过)")


def dead_shot_issue(motion: Any) -> str | None:
    """事件槽废镜判定 (④ motion / ♻️ redo motion 共用)。有动作 → None; 否则给问题文案。"""
    m = _DEAD_NOUN_RE.sub("◇", str(motion or ""))
    if _STILL_RE.search(m):
        return DEAD_SHOT_MSG
    for raw in re.split(r"[，,。；;、]", m):
        cl = raw.strip()
        if not cl or _CAM_CLAUSE_RE.search(cl) or _WIND_RE.search(cl):
            continue                          # 运镜句 / 风与呼吸带动的句: 不是主体的动作
        cl = _MICRO_RE.sub("◇", cl)
        for mm in _ACTION_RE.finditer(cl):
            w = mm.group(0)
            if w == "抬起" and not _PART_RE.search(cl):
                continue                       # 眼睑/目光抬起 = 眼神
            if w == "打开" and _BODY_OPEN_RE.search(cl):
                continue                       # 双肩打开 = 坐直, 不是打开门
            return None                        # 有一个看得见的动作就够
    return DEAD_SHOT_MSG


# ── 相邻镜雷同闸 (1125 实锤 ep4: s40/s41 两镜「双手扶梯仰头望向墙顶」只换景别;
# s9/s10「静立于黄线之后」) — 事件槽的公共片段含眼神/站姿类动词且 ≥6 字 = 同一个动作演两遍。
_DUP_VERB_RE = re.compile(r"望|看|目光|眼神|立|坐|站|停|靠|扶")
_DUP_STRIP_RE = re.compile(r"[，,。；;、\s]")


def _longest_common(a: str, b: str) -> str:
    best = ""
    for i in range(len(a)):
        k = i + len(best) + 1
        while k <= len(a) and a[i:k] in b:
            best, k = a[i:k], k + 1
    return best


def adjacent_dup_issue(prev_motion: Any, motion: Any, names: Any = ()) -> str | None:
    """相邻两镜事件槽雷同 → 问题文案; 不雷同 → None。names = 要先挖掉的卡名。"""
    def _norm(x: Any) -> str:
        t = str(x or "")
        for n in sorted((str(n) for n in (names or ()) if n), key=len, reverse=True):
            t = t.replace(n, "◇")
        return _DUP_STRIP_RE.sub("", t)
    a, b = _norm(prev_motion), _norm(motion)
    if not a or not b:
        return None
    common = _longest_common(a, b)
    if len(common) >= 6 and _DUP_VERB_RE.search(common):
        return (f"与上一镜动作雷同「{common}」— 相邻镜必须换动作或换角度, "
                "只换景别 = 同一个动作演两遍")
    return None


# ── 背影近景闸 (1125 配对实锤 ep4: 「近景…背对轨道而立」跨 6 个进程 26 张只有 2 张单人 —
# 模型画成「背影全身 + 无头大半身」两个; 同弧背影全景 s9 各臂张张单人)。近景档 + 背对 +
# 外观锚要脸 三者互斥, 渲染层清洗救不了, 只能在句子层拦: 背影词 + 句首近景档。
_BACK_RE = re.compile(r"背影|背对|背向|后脑勺")
_CLOSE_FRAMING_RE = re.compile(r"\s*(?:近景|特写|中近景)")
BACK_CLOSE_MSG = ("背影镜标了近景档 (近景+背对+外观锚要脸 = 同角色画成两个; 背影中景/全景张张单人) — "
                  "背影镜改中景或全景; 要近景就改三分之四侧脸露脸")


def back_close_issue(keyframe_zh: Any) -> str | None:
    """画面句背影近景判定 (③ 出口闸 / ♻️ redo 质检共用)。撞上 → 问题文案; 否则 None。"""
    zh = str(keyframe_zh or "")
    if _BACK_RE.search(zh) and _CLOSE_FRAMING_RE.match(zh):
        return BACK_CLOSE_MSG
    return None
