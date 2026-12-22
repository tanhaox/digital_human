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


def dead_shot_issue(motion: Any, person_names: Any = ()) -> str | None:
    """事件槽废镜判定 (④ motion / ♻️ redo motion 共用)。有动作 → None; 否则给问题文案。

    person_names (1125 补漏): 画面里有的人 (person_subjects)。传了就要求动作出自这个人 —
    物件事件 (列车进站/灯亮起) 只给没有人物的空镜; 不传 = 只查「有没有动作」(旧口径)。"""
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
            if person_names and not _person_named(m, person_names):
                return PERSON_SUBJECT_MSG      # 有动作, 但不是画面里那个人做的
            return None                        # 有一个看得见的动作就够
    return DEAD_SHOT_MSG


# 1125 补漏 (ep4 s9 重出后抽看实锤): 人物在画的镜, ④ 重掷写「列车车头灯亮起…缓缓减速停稳」
# 过了废镜闸 — 画面主角替身照样站着不动。闸此前分不清「人物在画」与「空镜」, 物件事件
# 谁都能用。补: 画面句里有卡名 → 事件槽必须出现这个人 (卡名或其名段 / 人称 / 替身)。
PERSON_SUBJECT_MSG = ("人物在画的镜: 事件槽必须以画面里的人为主语 (卡名或「他/她」做动作) — "
                      "背景物件的事件 (列车进站/灯亮起) 只给没有人物的空镜 (用户判词: "
                      "人什么都不动 = 废镜; ep4 s9 列车进站、替身站着不动实锤)")
_PERSON_PRON_RE = re.compile(r"他|她|自己|替身")
# 中文事件槽常省主语 (「转过身正对前方, 双手撑住身后桌沿」) — 身体部位 / 姿态词做主语也是
# 「这个人」; 眼神类词 (目光/眼神/镜片) 故意不收, 它们本身不算动作 (见 _ACTION_RE 口径)。
_PERSON_BODY_RE = re.compile(
    r"身体|上身|下身|背脊|脊背|肩背|肩线|双肩|肩膀|侧身|转身|起身|俯身|弯腰|屈身|挺直|"
    r"双臂|单臂|手臂|前臂|手肘|双手|单手|一只手|两手|右手|左手|五指|手指|指尖|掌心|手掌|"
    r"手腕|双膝|单膝|膝盖|双腿|双脚|脚步|抬脚|迈步|侧脸|转脸|转头|回头|低头|抬头|下颌|嘴角")


def person_subjects(keyframe_zh: Any, cast: Any = ()) -> list[str]:
    """画面里出场的卡名 (「人物在画」的判据): 弧选角里, 卡名原词出现在画面句的那些。"""
    kf = str(keyframe_zh or "")
    return [str(n) for n in (cast or []) if n and str(n) in kf]


def _person_named(m: str, names: Any) -> bool:
    if _PERSON_PRON_RE.search(m) or _PERSON_BODY_RE.search(m):
        return True
    for n in names:
        n = str(n)
        segs = [p for p in n.split("·") if len(p) >= 2]
        if "·" not in n and len(n) >= 4:
            segs.append(n[-2:])               # 石油公司总裁 → 总裁
        if any(seg in m for seg in segs):
            return True
    return False


# 1223 补 (ep6 s37 实锤: 空镜掷后 motion 写「他拿起滴管」— 废镜闸只查「有没有动作」,
# 添人动作也是动作 → 漏网; 视频将自由发挥冒路人, 1109 同律)。判据与选角卡无关
# (s26 的「父亲」/s52 的「一只手」都不在 cast 里): 画面句无人体词而运动句有 → 添人。
_KF_PERSON_RE = re.compile(
    r"人|人影|身影|剪影|背影|手|腕|臂|掌|拳|肘|肩|胸|腰|腿|脚|膝|脸|头发|袖|他|她|替身")
_MOTION_PERSON_RE = re.compile(
    r"他|她|人影|路人|身影|剪影|手|腕|臂|掌|拳|肘|肩|胸|腰|腿|脚|膝|脸|替身|男子|女子|男人|女人")
_MOTION_OBJ_PART_RE = re.compile(r"机械臂|机械手|机器人|手机|椅脚|桌腿|车头|车尾|摇头|回头")

EMPTY_SHOT_PERSON_MSG = ("空镜添人: 画面句没有人物, 运动句不得出现人/人体 (他/她/一只手探入…) — "
                         "视频会自由发挥冒出路人 (1109 实锤); 写画面内已有实体的物件事件, "
                         "或回 ③ 改画面句把人写上桌")


def offscreen_person_issue(motion: Any, keyframe_zh: Any,
                           cast: Any = ()) -> str | None:
    """空镜添人闸 (④ validate / 重掷 / 生成 _bad 同闸): 画面句无人物而运动句有 → 问题文案。

    「画面句有人」= 人体词 (含局部: 一只手/背影/人物只露一截手腕) 或 cast 卡名上桌
    (全词或名段 — 卡名常无人体词: 柯维/老谭, 画面句也常只写短名)。
    物件部件 (椅脚/桌腿/机械臂/手机) 先挖掉再判, 不当人体词误伤。"""
    kf = str(keyframe_zh or "")
    if _KF_PERSON_RE.search(kf) or _person_named(kf, cast):
        return None
    m = _MOTION_OBJ_PART_RE.sub("◇", str(motion or ""))
    return EMPTY_SHOT_PERSON_MSG if _MOTION_PERSON_RE.search(m) else None


# ── 实体同构 (1223 预研拍板: 警告级, 不拦闸) ────────────────────────────
# motion 实体 ⊆ 画面句实体 ∪ 白名单 — 统摄「物件添类」盲区 (ep6 s1 实锤: 画面句没有
# 稿纸, motion 凭空推一叠; 添人/废镜/雷同三闸全盲)。判定 = 去停用层后剩 ≥2 字名词性
# 残片 (◇ 当分隔符, 防跨词切片), 宽松落地 (任一单字命中画面句即算同源)。预研:
# ep1-6 262 句实测, 白名单补齐后净误伤 3/262≈1.1% (全为场景上下文微添, 警告级可忍)。
_EG_BODY_RE = re.compile(
    r"身体|上身|下身|背脊|脊背|肩|胸|背|腰|手臂|前臂|双臂|单臂|手肘|双手|单手|一只手|两手|右手|左手|"
    r"五指|手指|指尖|指间|掌心|手掌|手腕|手|双膝|单膝|膝盖|双腿|双脚|脚步|抬脚|脚|腿|侧脸|转脸|转头|回头|"
    r"低头|抬头|下颌|嘴角|嘴|唇|目光|眼神|视线|眼睫|眼|眉|喉|替身|他|她|它|卡名|自己|"
    r"后脑|太阳穴|胸口|前胸|肩膀|衣领|衣摆|衣角|鞋尖|头顶|额头|额|身子|脖|颈|鬓|发|衣|衫|袖|领|摆|巾|帽|"
    r"拳|掌|指|腕|臂|肘|腰|肚|腹|臀|髋|踝|趾|步伐|视线|低下头")
_EG_VERB_RE = re.compile(
    r"静立|站稳|收拢|接住|点头|开口|停步|仰望|流转|收紧|颔首|放下|前倾|踉跄|滑落|鼓掌|致意|"
    r"倾听|停稳|颤动|回落|拉齐|平架|待发|挥棒|吐出|吸气|停顿|挪动|滚动|滑动|滑向|游动|游过|"
    r"摆尾|折回|迈步|跨出|踏上|站起|起身|坐下|蹲|趴|躺|弯|仰|甩|抛|落|停|走|跑|跳|拎|握|扶|"
    r"挎|扛|举|抬|推|拉|挥|抡|扔|掷|递|摸|擦|拧|摘|脱|戴|按|压|摇|翻|合|掀|咬|吞|卷|漾|荡|坠|"
    r"悬|搭|撑|靠|盘|架|立|坐|望|看|盯|锁|凝|说|讲|问|答|听|想|记|露出|穿|裹|缠|垂|伸|"
    r"收回|回摆|回正|下压|亮起|熄灭|下沉|升起|点亮|翘起|触地|掠过|擦过|划过|越过|穿过|冲出|涌出|"
    r"抓住|浮起|晃动|不动|静止|缓步|抱住|抵住|顶住|压住|靠住|背靠|贴着|沿着|顺着|迈出|进站|回握|"
    r"低垂|平视|对坐|对视|分为|分成|朝向|背对|前伸|俯冲|驶入|驶来|攥|定住|扫过|松开|抱|抓起|示意|"
    r"启动|抚平|掂|争辩|稳住|平移|退后|暗下|变暗|绷紧|半站|交叠|搁|拍|拦|碰|迎|延|掀|冒|积|裂|颤|"
    r"消|凝|化|扣|嵌|卡|贴|顶|堵|塞|蒙|罩|打|喝|点|蹲|转|呼|数|对齐|保持|渗|持续|腾|探|吹|散|抵|落|定|抬|伏|趴|蹦|踮|捧|起来")
_EG_ADV_RE = re.compile(
    r"猛地|重新|随即|立刻|应声|沉沉|几乎|陡然|蓦地|霍然|戛|似在|像是|仿佛|重重|坚定地|果断|"
    r"袅袅|长长|稳稳|淡淡|深深|悄悄|朗朗|一下|一阵|高高|远远|久久|狠狠|紧紧|连连|徐徐|缓缓|轻轻|微微|慢慢")
_EG_ABSTRACT_RE = re.compile(r"力道|劲|惯性|半空|空中|余地|全身|整个人|本体|自身")
_EG_STATE_RE = re.compile(
    r"姿态|微笑|神情|状态|静止|稳定|平静|安静|沉稳|专注|拘谨|腼腆|轮廓|纵深|层次|比例|景深|氛围|"
    r"倾斜|水平|笑意|凝神|回应|介绍|起伏")
_EG_ATTR_RE = re.compile(
    r"胶木|铸铁|黄铜|青铜|帆布|皮质|木质|金属|布面|精装|砖砌|石砌|塑料|橡胶|陶瓷")
_EG_COLOR_RE = re.compile(
    r"淡绿|深绿|浅绿|暖金|银白|深色|浅色|金色|银色|白|黑|红|蓝|黄|绿|灰|棕|橙|紫|粉|暖|冷|清|浊")
_EG_GRAM_RE = re.compile(
    r"一口气|一声|一句|什么|片刻|半拍|一瞬|瞬间|顿时|渐渐|逐渐|缓缓|轻轻|微微|慢慢|弧线|轨迹|"
    r"一端|另一端|两端|一侧|另一侧|一截|一段|一级|两级|三级|底层|中段|顶端|顶部|底部|前端|尾端|"
    r"高度|长度|宽度|距离|位置|方向|角度|半寸|半步|一步|两步|几步|数步|级|寸|几粒|几丝|依次|左右|"
    r"咔哒|咔嚓|滴答|哗|轰隆|叮|地时|一头|另一头")
_EG_DERIVED_RE = re.compile(
    # 衍生微实体: 画面实体的自然视觉后果 (砖落必有缝, 杯凉必有汽) — 不报
    r"影子|阴影|缝隙|缝|水痕|水珠|水花|尘|雾|热气|光斑|光晕|波纹|倒影|气息")
_EG_DIR_RE = re.compile(
    r"画面外|画框外|画外|画面|镜头|左前|右前|左后|右后|左侧|右侧|前方|后方|上方|下方|前面|后面|"
    r"中央|中间|中心|旁边|对面|深处|边缘|一侧|另一侧|两侧|沿|旁|内|外|"
    r"向下|向上|向前|向后|往左|往右|朝前|朝后|朝上|朝下|往上|往下|往|朝")
_EG_FUNC_RE = re.compile(
    r"随之|随后|接着|然后|渐渐|缓缓|轻轻|微微|慢慢|用力|刚刚|突然|几乎|约|似乎|宛如|如同|"
    r"一只|一个|一枚|一张|一条|一截|一段|一叠|一串|一圈|一部|一台|一把|一滴|一层|一道|一片|一缕|半圈|"
    r"的|了|着|把|将|从|向|至|到|在|并|又|同|而|即|再|才|便|刚|正|已|还|被|给|让|使|拿|用|以|之|其|各|每|整|全|余|另|随|里")
_EG_WIND_RE = re.compile(r"微风|晚风|狂风|风|掀起|掀动|飘动|轻晃|簌簌|呼啸|飘")
_EG_PERSON_GENERIC_RE = re.compile(r"少年|男子|男人|女人|女子|孩子|小孩|大人|父亲|母亲|爸爸|妈妈|儿子|女儿|教授|师傅")

ENTITY_GROUND_MSG = ("实体同构: motion 提到「{ents}」画面句没有 — 新实体先回 ③ 画面句写上桌, "
                     "或 ✏️ 改运动只动已有实体 (警告级不拦闸)")


def entity_ground_warnings(motion: Any, keyframe_zh: Any,
                           cast: Any = ()) -> list[str]:
    """实体同构警告 (警告级不拦闸): motion 提到画面句没有的实体 → 文案; 干净 → []。

    停用层顺序: 动作动词(既有表)→本层动词→副词→抽象→状态→材质→颜色→语法→身体→
    风→方位→功能词→衍生微实体; ◇ 一律当分隔符 (防跨词切片拼出假残片)。"""
    kf = str(keyframe_zh or "")
    mo = str(motion or "")
    if not mo.strip() or not kf.strip():
        return []
    kf_person = bool(_KF_PERSON_RE.search(kf) or _person_named(kf, cast))
    miss: list[str] = []
    for cl in re.split(r"[，,。；;、\n]", mo):
        cl = cl.strip()
        if not cl or _CAM_CLAUSE_RE.search(cl) or _WIND_RE.search(cl):
            continue                      # 运镜句 / 风句: 不是实体句
        t = _ACTION_RE.sub("◇", cl)
        # BODY 先于动词单字层: 单字动词会吃进双字身体词 (扶住头顶 → 顶 被抢 → 残片「住头」)
        for layer in (_EG_BODY_RE, _EG_VERB_RE, _EG_ADV_RE, _EG_ABSTRACT_RE,
                      _EG_STATE_RE, _EG_ATTR_RE, _EG_COLOR_RE, _EG_GRAM_RE,
                      _EG_WIND_RE, _EG_DIR_RE, _EG_FUNC_RE, _EG_DERIVED_RE):
            t = layer.sub("◇", t)
        for run in re.split(r"[\s◇]+", t):
            run = run.strip()
            if len(run) < 2:
                continue
            if _EG_PERSON_GENERIC_RE.fullmatch(run) and kf_person:
                continue                  # 画面有人: 泛称=指代画面人, 措辞漂移不报
            if run in kf or any(ch in kf for ch in run):
                continue                  # 宽松落地: 任一单字命中 = 同源
            miss.append(run)
    if not miss:
        return []
    shown = "、".join(dict.fromkeys(miss[:3]))
    return [ENTITY_GROUND_MSG.format(ents=shown) + (f" 等{len(miss)}处" if len(miss) > 3 else "")]


# ── 相邻镜雷同闸 (1125 实锤 ep4: s40/s41 两镜「双手扶梯仰头望向墙顶」只换景别;
# s9/s10「静立于黄线之后」) — 事件槽的公共片段含眼神/站姿类动词且 ≥6 字 = 同一个动作演两遍。
_DUP_VERB_RE = re.compile(r"望|看|目光|眼神|立|坐|站|停|靠|扶")
_DUP_MOVE_RE = re.compile(
    r"迈出|迈步|跨出|跨过|跨上|踏上|踩上|踩住|踩在|伸向|伸入|抬起|推开|拉住|转身|转过身|"
    r"回头|放下|举起|举至|爬上|爬向|挥下|砍断|按住|指向|弯腰|俯身|点头|摇头|撑住|撑在|"
    r"抓住|抓起|握住|递给|递向|接住|翻过|翻开|合上|戴上|摘下|脱下|扣上|打开")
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
    # 1125 补漏 (ep4 s9/s10 重掷后实锤: 「抬脚向前迈出半步又停住」vs「抬脚向前迈出半步,
    # 鞋尖压近黄线」— 眼神/站姿词表一个不沾, 同一个动作演两遍却放行): 公共片段里带
    # 位移/关节动词同样算雷同。动词表只收「整个动作」的写法 (迈出/推开/转过身…),
    # 「握刀的手」这类名词短语不收, 防「总裁握刀的手垂在身侧 / 举至肩高」误伤。
    if len(common) >= 6 and (_DUP_VERB_RE.search(common) or _DUP_MOVE_RE.search(common)):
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


# ── 人物指代闸 (1125 ep5 首批审图实锤): 画面句里的人不是卡名原词 → 没有外观锚。
# 「闺蜜站在她右侧」(该弧选角=桑德拉+观众替身·女) → 生图照桑德拉复制, s21 一张四个桑德拉;
# 「模糊人影在隔间内晃动」(s19, 同弧绑的 观众替身·女 没用上) → 一圈人影。
# 判据要准 (首版「卡名以外的人一概拦」把 ep3 地铁案例「吵闹的孩子」也拦了 — 匿名刺激源
# 没卡可绑, 案例弧规则 C1 还要求它入画): **本弧有绑了却没用上的卡** + **画面句里出现
# 卡名以外的人物指代** 才拦 — 这种时候那个人就该是这张卡。
_UNCARDED_PERSON_RE = re.compile(
    r"人影|人群|路人|行人|围观|旁观|闺蜜|好友|朋友|同事|邻居|顾客|乘客|职员|员工|店员|"
    r"上班族|白领|职场人|老板|经理|撰稿员|上司|下属|孩子|男孩|女孩|老人|老者|青年|少年|"
    r"男子|女子|男士|女士|先生|太太|大叔|大妈|有人|别人|旁人|观众(?!替身)|人物|剪影|人形|"
    r"[一两三四几多名个位](?:穿|戴|位|名|个)?[^，。；、]{0,10}?(?:人|男|女)(?!替身)")
UNCARDED_PERSON_MSG = ("画面句出现卡名以外的人物指代「{w}」, 而本弧选角里的 {unused} 没用上 — "
                       "这个人就是这张卡, 用卡名原词指代 (如 闺蜜→观众替身·女); "
                       "不该上镜的人改成物件或环境暗示")


def uncarded_person_issue(keyframe_zh: Any, cast: Any = ()) -> str | None:
    """画面句里的人该不该是本弧某张没用上的卡 (③ 出口闸 / ♻️ redo 质检共用)。
    cast = 本弧选角卡名; 有闲置绑定卡 + 句中出现卡名以外的人物指代 → 问题文案; 否则 None。"""
    kf = str(keyframe_zh or "")
    names = [str(n) for n in (cast or ()) if n]
    if not kf:
        return None
    unused = [n for n in names if n not in kf]
    if not unused:
        return None
    zh = kf
    for n in sorted(names, key=len, reverse=True):
        zh = zh.replace(n, "◇")
    m = _UNCARDED_PERSON_RE.search(zh)
    return UNCARDED_PERSON_MSG.format(w=m.group(0), unused="/".join(unused)) if m else None


# ── 倒影闸 (1125 ep4/ep5 审图实锤): 「玻璃上隐约映出他紧绷的半张脸」(ep5 s4) → 半透明人影;
# 「隔板反射出她面部侧脸轮廓」(s20) / 「两人身影在隔板上形成重叠倒影」(s23) → 第二个桑德拉。
# 图像模型把「人物的倒影/镜像/映出的脸」画成第二个人 — 删掉这一句, 用人物本体的姿态代替。
_REFLECTION_RE = re.compile(
    r"(?:映出|反射出|映照出|折射出)[^，。；、]{0,8}(?:脸|面容|身影|身形|人影|她|他)|"
    r"(?:玻璃|镜面|隔板|水面|金属面)[^，。；、]{0,12}(?:映|反射)[^，。；、]{0,12}(?:脸|面容|身影|身形|人影|她|他)|"
    r"(?:◇|脸|面容|身影|身形|人影|她|他)[^，。；、]{0,16}(?:倒影|镜像)|"
    r"(?:倒影|镜像)[^，。；、]{0,4}(?:◇|脸|面容|身影|身形|人影|她|他)")
REFLECTION_MSG = ("画面句写了人物的倒影/镜像/映出的脸「{w}」— 图像模型会把倒影画成第二个人; "
                  "删掉这一句, 用人物本体的姿态代替")


def reflection_issue(keyframe_zh: Any, cast: Any = ()) -> str | None:
    """画面句里的人物倒影判定 (③ 出口闸 / ♻️ redo 质检共用)。撞上 → 问题文案; 否则 None。
    只认和人物沾边的倒影 (脸/身影/他她/卡名) — 物件的映照 (「桌面反光里映出波形轮廓」)
    不算。cast = 本弧选角卡名, 卡名换成了人物标记再判。"""
    zh = str(keyframe_zh or "")
    for n in sorted((str(n) for n in (cast or ()) if n), key=len, reverse=True):
        zh = zh.replace(n, "◇")
    m = _REFLECTION_RE.search(zh)
    return REFLECTION_MSG.format(w=m.group(0)) if m else None
