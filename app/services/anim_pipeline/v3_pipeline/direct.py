# -*- coding: utf-8 -*-
"""v3 ④ 导演 (V4) — LLM 吐四元组枚举, 程序管执行参数.

分工 (1105 用户令「教会 LLM 规范用语, 程序判定步数」):
- LLM: 从封闭枚举选 cam{kind,dir,amp,speed} + 写 主体运动/光影; 规则前移进提示。
- 程序: 枚举校验 / 槽长闸 / 工位路由 / 步数表 / 英文句渲染 / 景别配额。

单一事实源 CAM_DEFS — 三个消费端同表: ④ 页预览 (API 下发) / H3 壳 /
校验器。LLM 永不写英文句 (模板活, 零漂移); 步数永不出 LLM (执行策略)。
"""
from __future__ import annotations

import logging
import time
from typing import Any

# 1125 v3 导演改造 D: 叙事弧的「戏」(② 立意产出, 此处只读 — 一把尺见 beats.py)
from .beats import (
    MOVE_BEATS,
    adjacent_dup_issue,
    dead_shot_issue,
    drama_cols,
    entity_ground_warnings,
    is_case_arc,
    mental_hits,
    offscreen_person_issue,
    person_subjects,
    shot_beat,
    turn_no,
)

# 1223 预研拍板: 警告级通道 — 进右栏黄条不拦闸 (区别于 镜级/弧级)
ADVISORY_KEY = "提示"


def has_blockers(issues: dict[str, list[str]]) -> bool:
    """镜级拦截判定 (唯一口径): 非 弧级/提示 才拦闸。"""
    return any(k not in ("弧级", ADVISORY_KEY) for k in issues)

logger = logging.getLogger(__name__)

# ── CAMERA_LAW 运镜律 (1107 立律 — 十二~十四轮全族实测法典化, 单一事实源) ──
# 证据 (docs/guides/h3_camera_language_guide.md 第十二~十四轮):
#   推 8/8 唯一 100% 可控 (幅速面宽); 摇 = 特写/近景域 2/2 + 方向控制 9/9 (1024
#   w1 句); 升降 0/3 / 弧 0/3 / 拉 0/2 / 摇@大场景 0/2 / 移 0/1 / 跟 0/2 → 出局。
#   附验: s8/s38 图级渗漏与运镜族无关 — 律管不了图, 图的病走 K2 重生图。
# 新证据 → 改律一处, 四消费端 (④SYS/④校验/clause 装配/⑧注入) 自动跟随。
# 字段: dirs 方向枚举 / static 固定镜 / en 官方动词 / v2 机位词投影 (608 预裁 +
#   三补丁链入口) / family 执行族 / amp_speed 幅速配方 ("free"=LLM 自由,
#   dict=强制稳定档) / domain 适用景别域 (空=全域) / close 构图收口 (四要素之四,
#   1024 w1 实测句尾; 方向型逐向给)。
CAMERA_LAW: dict[str, dict[str, Any]] = {
    "固定": {"dirs": [], "static": True, "en": "holds a static shot",
             "v2": "", "family": "", "amp_speed": None, "domain": [], "close": ""},
    "推":   {"dirs": [], "en": "pushes in", "v2": "拉近", "family": "push",
             "amp_speed": "free", "domain": [],
             "close": ("toward the center of the action; the whole scene keeps its "
                       "exact shape; no lateral panning, no orbit, no roll")},
    "摇":   {"dirs": ["左", "右", "上", "下"],
             "en": {"左": "pans left", "右": "pans right",
                    "上": "tilts up", "下": "tilts down"},
             "v2": {"左": "左摇", "右": "右摇", "上": "上摇", "下": "下摇"},
             "family": "pan",
             "amp_speed": {"amp": "大", "speed": "慢"}, "domain": ["特写", "近景"],
             "close": {
                 "左": ("the framing travels past the original left edge of "
                        "Picture 1 while the subjects stay where they are in the "
                        "world; the horizon stays level and straight lines stay "
                        "straight"),
                 "右": ("the framing travels past the original right edge of "
                        "Picture 1 while the subjects stay where they are in the "
                        "world; the horizon stays level and straight lines stay "
                        "straight"),
                 "上": ("the view lifts past the original top edge of Picture 1 "
                        "while the subjects stay where they are in the world; "
                        "vertical lines stay straight"),
                 "下": ("the view drops past the original bottom edge of Picture 1 "
                        "while the subjects stay where they are in the world; "
                        "vertical lines stay straight")}},
    # 升降: 官方词 pedestal 0/3 从未执行 → 律按实测投影 tilt (v2 同词); 模型
    # 升级有新证据改回 pedestal = 改一行。
    "升降": {"dirs": ["上", "下"],
             "en": {"上": "tilts up", "下": "tilts down"},
             "v2": {"上": "上摇", "下": "下摇"}, "family": "tilt",
             "amp_speed": {"amp": "大", "speed": "慢"}, "domain": ["特写", "近景"],
             "close": {
                 "上": ("the view lifts past the original top edge of Picture 1 "
                        "while the subjects stay where they are in the world; "
                        "vertical lines stay straight"),
                 "下": ("the view drops past the original bottom edge of Picture 1 "
                        "while the subjects stay where they are in the world; "
                        "vertical lines stay straight")}},
}
# 消费端只读视图 (词面 + 律档): ④ 页 API 下发 / 枚举注入 / 校验同表
CAM_DEFS: dict[str, dict[str, Any]] = {
    k: {"dirs": list(m.get("dirs") or []), "static": bool(m.get("static")),
        "en": m["en"], "amp_speed": m["amp_speed"], "domain": list(m["domain"] or [])}
    for k, m in CAMERA_LAW.items()
}
NO_MOVE = ("待定", "固定")
SIZES = ("大场景", "全景", "中景", "近景", "特写")
BIG_SIZES = ("大场景", "全景")
# 1125 v3 导演改造 D: 每镜的任务 (封闭枚举, 与 cam 同款「LLM 吐枚举, 程序执法」)
TASKS = ("改变情绪", "推进动作", "施加压力")

_known_family = {"push", "pan", "tilt", "track", "arc"}
# import 期穷尽执法 (1106 同则, 1107 扩律字段): 漂移当场崩, 不可能静默
for _k, _m in CAMERA_LAW.items():
    if _m.get("static"):
        assert not _m["v2"] and not isinstance(_m["en"], dict), f"{_k} 固定镜无执行位"
        continue
    assert _m["family"] in _known_family, f"{_k} 未知执行族: {_m['family']}"
    _dirs = _m.get("dirs") or []
    if isinstance(_m["v2"], dict):
        assert set(_m["v2"]) == set(_dirs), f"{_k} v2 词表与 dirs 不齐"
    else:
        assert _m["v2"], f"{_k} 缺 v2 机位词"
        assert not _dirs, f"{_k} 方向型必须给 dict 词表"
    assert _m["amp_speed"] in (None, "free") or (
        isinstance(_m["amp_speed"], dict)
        and _m["amp_speed"].get("amp") in ("小", "中", "大")
        and _m["amp_speed"].get("speed") in ("慢", "中", "快")), \
        f"{_k} 幅速配方非法"
    for _d in (_m.get("domain") or []):
        assert _d in SIZES, f"{_k} 适用域「{_d}」不在景别枚举"
    if isinstance(_m["close"], dict):
        assert set(_m["close"]) == set(_dirs), f"{_k} 构图收口与 dirs 不齐"
    else:
        assert _m["close"], f"{_k} 缺构图收口 (四要素之四)"


def v2_camera_word(cam: dict[str, Any] | None) -> str:
    """v3 四元组 → v2 机位词 (⑥ 盖章投影与 ⑧ 运镜注入共用, 单源)。
    固定/待定/未配/律外旧型 (拉/跟/弧… 存量迁移走批 5) → ""。"""
    c = cam or {}
    m = CAMERA_LAW.get(str(c.get("kind") or ""))
    if not m:
        return ""
    v2 = m["v2"]
    if isinstance(v2, dict):
        return str(v2.get(str(c.get("dir") or ""), ""))
    return str(v2)


def cam_family(cam: dict[str, Any] | None) -> str:
    """v3 四元组 → 执行族 (h3.py 对症句选择; 固定/律外 → "")。"""
    m = CAMERA_LAW.get(str((cam or {}).get("kind") or ""))
    return str(m["family"]) if m else ""


def law_cam(cam: dict[str, Any] | None) -> dict[str, Any]:
    """四元组归一 (律执法): 固定型幅速清空; dict 配方型幅速强制档; free 型原样。
    律外旧型原样透传 (存量数据不在此处擅改, 迁移走批 5)。"""
    c = dict(cam or {})
    m = CAMERA_LAW.get(str(c.get("kind") or ""))
    if not m:
        return c
    if m.get("static"):
        c["amp"] = c["speed"] = ""
    elif isinstance(m["amp_speed"], dict):
        c["amp"] = m["amp_speed"]["amp"]
        c["speed"] = m["amp_speed"]["speed"]
    return c

MIN_MOVE_SLOT_S = 6.0    # 运镜镜槽长下限 (1024 ep6 s12 三连: 幅度天花板=槽长)
MAX_MOVE_PER_ARC = 2     # 每弧运镜镜上限 (运镜是叙事工具, 不是默认)

_AMP_EN = {"小": "small", "大": "large"}
_SPD_EN = {"慢": "slow", "快": "fast"}


def cam_clause(cam: dict[str, Any] | None, motion_en: str = "") -> str:
    """四元组 (+事件句) → 官方四要素运镜句 (④ 预览/⑥ 拼合/⑧ 注入三端单源):
    ① 三维句法 verb+幅+速 ② 嵌动作流 as-从句 ③ 视点消歧 ④ 构图收口。
    motion_en 在场 → "As {motion_en}, the camera …" (官方嵌动作流形态, ⑥ 拼
    beats 行用); 缺 → "as the scene's own action continues" (1024 w1 实测形态)。
    幅速: dict 配方型装配即执法 (一律渲染律档); free 型 中=省略 (官方无词)。
    固定/律外旧型 → "" (固定镜无镜头句)。"""
    c = law_cam(cam)
    kind = str(c.get("kind") or "待定")
    m = CAMERA_LAW.get(kind)
    if not m or m.get("static"):
        return ""
    en = m["en"]
    head = en[str(c.get("dir"))] if isinstance(en, dict) else en
    verb = head
    if str(c.get("amp") or "") in _AMP_EN:
        verb += f" with {_AMP_EN[str(c['amp'])]} amplitude"
    if str(c.get("speed") or "") in _SPD_EN:
        verb += f" at {_SPD_EN[str(c['speed'])]} speed"
    close = m["close"]
    if isinstance(close, dict):
        close = str(close.get(str(c.get("dir") or ""), ""))
    mv = str(motion_en or "").strip().rstrip(".")
    if mv:
        return (f"As {mv}, the camera {verb} — one continuous viewpoint move, "
                f"not subject motion: {close}.")
    return (f"The camera {verb} as the scene's own action continues — one "
            f"continuous viewpoint move, not subject motion: {close}.")


# ── 执行参数 (程序独占, LLM 无感) ──────────────────────────────────────

def steps_for(shot: dict[str, Any]) -> int:
    """步数档: 素材参考镜 12 (1024 R2 定稿: 步数买细节保真), 其余 8
    (1016 实测 6 步大动态拖影→8 修好; 10/12 无感 — h3 步数与运镜无关)。"""
    if (shot.get("asset_ref") or {}).get("image"):
        return 12
    return 8


def station_for(cam: dict[str, Any] | None) -> str:
    """工位路由: 运镜镜锁 h3 — r2v 是 4 步弹匣+无 608/无补丁, 运镜词进去=裸奔 (挂账在案)。"""
    kind = str((cam or {}).get("kind") or "")
    return "h3" if kind and kind not in NO_MOVE else "auto"


# ── 校验 (确定性; 生成时执法 + 人闸复核同尺) ───────────────────────────

def validate(direct: dict[str, dict[str, Any]], shots: list[dict[str, Any]],
             arcs: list[dict[str, Any]] | None = None,
             live: bool = False) -> dict[str, list[str]]:
    """导演层校验: 枚举/槽长/固定镜纪律/相邻景别/配额。返回 {sid: [issue…]}。

    arcs (1125 D): 案例弧镜另查三条戏律 — task 枚举 / motion 禁心理词 / 运镜只给
    主体状态改变的节拍; 弧级查「每弧转折镜存在」。不传 arcs 或弧无 beats =
    存量口径 (零扰动)。
    live (1125 废镜闸): 新规则下产出的数据才查 — 事件槽必须有主体主动做的动作
    (眼神/站姿/风吹衣摆/细微肌肉/运镜都不算), 且相邻镜事件槽不许雷同。
    存量条目 (无 task 的旧数据) 不传 live = 零扰动。"""
    arc_of = {str(a.get("arc_id") or ""): a for a in (arcs or [])}
    _names = sorted({str(n) for a in (arcs or []) for n in (a.get("cast") or []) if n},
                    key=len, reverse=True)
    out: dict[str, list[str]] = {}
    by_arc: dict[str, list[dict]] = {}
    prev_size = ""
    _prev: dict[str, Any] | None = None
    for s in shots:
        sid = str(s["sid"])
        d = direct.get(sid) or {}
        cam = d.get("cam") or {}
        kind = str(cam.get("kind") or "待定")
        size = str(d.get("size") or "中景")
        iss: list[str] = []
        if kind not in CAMERA_LAW and kind != "待定":
            iss.append(f"运镜型「{kind}」不在枚举内 — 只准 {'/'.join(CAMERA_LAW)}")
        if kind in CAMERA_LAW:
            m = CAMERA_LAW[kind]
            dirs = m["dirs"]
            if dirs and cam.get("dir") not in dirs:
                iss.append(f"运镜「{kind}」方向只准 {'/'.join(dirs)} (现: {cam.get('dir')})")
            if not dirs and str(cam.get("dir") or "") not in ("", "无"):
                iss.append(f"运镜「{kind}」无方向 (现: {cam.get('dir')})")
            if m.get("static") and (cam.get("amp") or cam.get("speed")):
                iss.append("固定镜不带幅速 (官方口径)")
            if isinstance(m["amp_speed"], dict):
                w = m["amp_speed"]
                if (cam.get("amp"), cam.get("speed")) != (w["amp"], w["speed"]):
                    iss.append(f"运镜「{kind}」幅速只准 {w['amp']}+{w['speed']} "
                               f"(模型稳定档; 现 {cam.get('amp') or '空'}+{cam.get('speed') or '空'})")
            if m["domain"] and size not in m["domain"]:
                iss.append(f"运镜「{kind}」只准 {'/'.join(m['domain'])} — 大场景复杂图"
                           f"实测零命中 (现 {size}); 换景别或改固定")
        if float(s.get("est_s") or 0) > 15.0:      # 槽位硬上限 (1106 用户令: 导演层必须有概念)
            iss.append(f"槽长 {s.get('est_s')}s 超 H3 15s 上限 — 拆行或拆镜 (K2/TTS/H3 共同槽位轴)")
        if kind not in NO_MOVE and float(s.get("est_s") or 0) < MIN_MOVE_SLOT_S:
            iss.append(f"运镜镜槽长 {s.get('est_s')}s < {MIN_MOVE_SLOT_S:g}s — "
                       "幅度天花板=槽长, 只准固定")
        if kind not in NO_MOVE and float(s.get("est_s") or 0) > 10.0:
            # 1107 批量审计实锤: 运镜镜锁 h3 工位=模型 10s 硬上限, 槽>10s 装配
            # 只能截前段 → 尾部事件陪葬 (0916 生成时长=语音长度铁律被物理违背)。
            # 固定镜不受限 (auto 启发式可落 r2v, 时长>10 可)。
            iss.append(f"运镜镜槽长 {s.get('est_s')}s 超 h3 工位 10s 硬上限 — "
                       "拆行/拆镜/改固定 (固定镜走 r2v 可超 10s)")
        if size not in SIZES:
            iss.append(f"景别「{size}」不在枚举内")
        if size == prev_size:
            iss.append(f"与相邻镜景别相同 ({size}) — 至少换一档")
        prev_size = size
        # 1125 D: 案例弧镜的三条戏律 (没有节拍的镜 = 非案例/存量, 跳过)
        beat = shot_beat(s.get("line_refs"), arc_of.get(str(s.get("arc_id") or "")))
        if beat:
            if str(d.get("task") or "") not in TASKS:
                iss.append(f"task「{d.get('task') or '空'}」不在枚举内 — "
                           f"只准 {'/'.join(TASKS)}")
            _mh = mental_hits(d.get("motion"))
            if _mh:
                iss.append(f"motion 含心理/结果词 ({'/'.join(_mh[:3])}) — "
                           "翻成手/眼/肩/嘴的可见动作 (人物闭口)")
            if kind not in NO_MOVE and beat not in MOVE_BEATS:
                iss.append(f"节拍「{beat}」镜只准固定 — 运镜只给 {'/'.join(MOVE_BEATS)} "
                           "镜 (主体状态改变才动)")
        # 1125 废镜闸 + 相邻镜雷同闸 (用户看片判词: 只有衣服动 = 废镜; s40/s41 扶梯仰望两遍)
        # 品牌镜豁免 (冻结资产直通, 事件槽不进渲染 — 同空事件槽闸/案例闸口径; ep4 s13/s50
        # 品牌镜被误报废镜实锤)
        if live and not s.get("brand_card"):
            _arc_cast = (arc_of.get(str(s.get("arc_id") or "")) or {}).get("cast") or []
            _dead = dead_shot_issue(d.get("motion"), person_subjects(
                s.get("keyframe_zh"), _arc_cast))
            if _dead:
                iss.append(_dead)
            # 1223 空镜添人闸 (ep6 s37 实锤): 画面句无人, motion 写「他拿起滴管」
            _ep = offscreen_person_issue(d.get("motion"), s.get("keyframe_zh"), _arc_cast)
            if _ep:
                iss.append(_ep)
            # 1223 实体同构 (警告级, 预研拍板): motion 实体 ⊆ 画面句实体 — 不拦闸
            _eg = entity_ground_warnings(d.get("motion"), s.get("keyframe_zh"), _arc_cast)
            if _eg:
                out.setdefault(ADVISORY_KEY, []).append(f"{sid}: {_eg[0]}")
            if (_prev is not None and not _prev.get("brand_card")
                    and str(_prev.get("arc_id") or "") == str(s.get("arc_id") or "")
                    and not s.get("audio_muted") and not _prev.get("audio_muted")):
                _dup = adjacent_dup_issue(
                    (direct.get(str(_prev["sid"])) or {}).get("motion"),
                    d.get("motion"), _names)
                if _dup:
                    iss.append(_dup)
        _prev = s
        if iss:
            out[sid] = iss
        by_arc.setdefault(str(s.get("arc_id") or ""), []).append(
            {"sid": sid, "size": size, "kind": kind})
    # 配额 (全集口径, 与 final_gate 同尺)
    n = len(shots) or 1
    big = sum(1 for s in shots
              if str((direct.get(str(s["sid"])) or {}).get("size")) in BIG_SIZES)
    need_big = max(1, -(-n // 4))
    if big < need_big:
        out.setdefault("弧级", []).append(
            f"景深配额: 大场景+全景 {big}/{n} (需≥{need_big})")
    micro = sum(1 for s in shots
                if str((direct.get(str(s["sid"])) or {}).get("size")) == "特写")
    max_micro = max(2, -(-n // 2))
    if micro > max_micro:
        out.setdefault("弧级", []).append(f"特写配额: {micro}/{n} 超上限 {max_micro}")
    # 1213 近景系下限 (用户拍板「治本第二段」): 大场景有下限而特写/近景没有 → LLM 往广里切
    # 无护栏 (ep4 实锤: 大场景+全景 20/44=45% 且特写 0 — 固定远景=幻灯片感, 且摇/升降被
    # 特写/近景限定 → 运镜无处落)。与大场景下限对称, 同为弧级策略提醒不拦闸。
    # 仅 1125 D 全输入模式生效 — 本文件零扰动惯例「不传 arcs 或弧无 beats = 存量口径」。
    if any(is_case_arc(a) and a.get("beats") for a in (arcs or [])):
        close_n = sum(1 for s in shots
                      if str((direct.get(str(s["sid"])) or {}).get("size")) in ("近景", "特写"))
        need_close = max(1, -(-n // 4))
        if close_n < need_close:
            out.setdefault("弧级", []).append(
                f"景别配额: 近景+特写 {close_n}/{n} (需≥{need_close}) — 全是远景系=幻灯片感, "
                "摇/升降也只准落特写/近景 (运镜无处可用)")
    for aid, ss in by_arc.items():
        n_move = sum(1 for x in ss if x["kind"] not in NO_MOVE)
        if n_move > MAX_MOVE_PER_ARC:
            out.setdefault("弧级", []).append(
                f"弧 {aid} 运镜镜 {n_move} 个 > {MAX_MOVE_PER_ARC} (运镜是叙事工具不是默认)")
    # 1125 D: 每弧转折镜存在 — 案例弧标了转折行, 就该有一镜节拍是转折
    for aid, a in arc_of.items():
        tn = turn_no(a)
        if tn is None or not is_case_arc(a):
            continue
        _tsid = next((str(s["sid"]) for s in shots
                      if str(s.get("arc_id") or "") == aid and not s.get("audio_muted")
                      and tn in (s.get("line_refs") or [])), None)
        if _tsid is None:
            out.setdefault("弧级", []).append(f"弧 {aid} 有转折行 L{tn} 但无转折镜 — 戏没有拐点")
            continue
        # 1213 转折镜优先吃运镜配额 (用户拍板): 转折=全弧戏眼。运行层已确定性升「推」
        # (_upgrade_turn_moves), 此处兜人改稿面 — 转折镜被手改回固定且配额有余即提醒。
        _dk = str(((direct.get(_tsid) or {}).get("cam") or {}).get("kind") or "待定")
        _mv = sum(1 for x in by_arc.get(aid, []) if x["kind"] not in NO_MOVE)
        if _dk in NO_MOVE and _mv < MAX_MOVE_PER_ARC:
            out.setdefault("弧级", []).append(
                f"弧 {aid} 转折镜 {_tsid} 固定且运镜配额有余 ({_mv}/{MAX_MOVE_PER_ARC}) — "
                "转折=戏眼优先吃运镜; 槽长不足 6s 时回 ③ 拆行")
    return out


# ── LLM: 四元组 + 运动光影 (规范用语前移; 枚举/档位/域由 CAMERA_LAW 派生) ─

SIZES_STR = "/".join(SIZES)


def _law_lines() -> list[str]:
    """律条提示行 (派生自 CAMERA_LAW — 改律一处, ④ 提示自动跟随)。"""
    out = []
    for k, m in CAMERA_LAW.items():
        if m.get("static"):
            continue
        bits = []
        if m.get("dirs"):
            bits.append("方向 " + "/".join(m["dirs"]))
        if isinstance(m["amp_speed"], dict):
            bits.append(f"幅速固定 {m['amp_speed']['amp']}+{m['amp_speed']['speed']}"
                        " (模型稳定档, 不准选其他)")
        elif m["amp_speed"] == "free":
            bits.append("幅速自由")
        if m.get("domain"):
            bits.append("只准 " + "/".join(m["domain"]) + " (大场景复杂图实测零命中)")
        out.append(f"- {k}: {'; '.join(bits)}")
    return out


_LAW_BLOCK = "\n".join(_law_lines())

_SYS = f"""你是短视频的动画导演。输入镜清单 (镜号|槽长秒|景别预填|视觉世界|本弧讲什么|
画面句|口播原文|本镜节拍|转折行|站位|观众先知),
为每镜定: 景别 / 运镜 / 主体运动 / 光影, 并先想清这镜的任务与表演。

运镜律 (封闭枚举 + 实测档位, 只准从中选): {'/'.join(CAMERA_LAW)}
{_LAW_BLOCK}
幅度: 小|中|大; 速度: 慢|中|快 (中=官方无词, 程序自动省略; 固定镜幅速给空)。

创作铁律 (违反即打回):
1. **固定是默认** — 运镜是叙事工具: 场景揭示/规模呈现/跟随主体才用。
2. 槽长 <{MIN_MOVE_SLOT_S:g}s 的镜只准 固定 (短槽物理上折成小幅, 写了也白写); 运镜镜槽长 >10s 改固定 (h3 工位 10s 硬上限, 槽长超了必截尾)。
3. 摇/升降 幅速只准律档 (大+慢 — 模型稳定档); 推幅速自由; **每弧运镜镜至多 2 个**。
4. 景别**封闭枚举, 只准从中选**: {SIZES_STR} — 不准自创词 (大全景/中近景/远景 都非法)。
5. 景别节奏: 大场景+全景 约每 4 镜 1 镜; 近景+特写 ≥ 每 4 镜 1 镜 (1213 下限 — 全远景=幻灯片感, 摇/升降也只准落特写/近景); 特写不过半; **相邻镜景别必须换一档**。
6. 主体运动 = 事件槽唯一源, 一句结构化: **主体+动作+起承节奏** (动作怎么起、
   怎么收, 如: 技术员俯身检查主机指示灯, 随后直起身合上检修盖); 槽 ≥9s 可两短句。
   只动画面句里已有的实体, 禁添画面外动物/器物。
   **画面句没人的镜 motion 禁添人物** (人影晃过/剪影移动/路人走过 — 1109 s3
   实锤: 人物词上桌+人物锁全撤 = 视频自由发挥冒路人): 只动物体、光影与镜内已有实体。
7. 光影与相邻镜连续 (同一场光源方向/色温不变), 写一句 (如 窗光侧逆)。
8. **每镜先定任务 task** (封闭枚举, 只准一个): 改变情绪 / 推进动作 / 施加压力 —
   这镜对观众干什么, 画面必须真的在做这件事 (1125 用户令: 导演偏弱)。
9. **事件槽 = 主体主动做的、看得见的动作** (1125 用户看片判词: 什么都不动、只有衣服在动的镜
   是废镜)。人物镜的 motion 就是 performance — 一个身体动作怎么起、怎么收 (迈步走上前 /
   转过身 / 抬手指向 / 一把推开门 / 放下手里的东西 / 抬脚跨上 / 回头看身后);
   人物闭口 (不开口说话、不做口型)。**画面句里有人的镜, motion 必须以这个人为主语** (卡名或
   「他/她」) — 背景物件的事件 (列车进站/灯亮起) 不能替人交差。**以下都不算动作, 写了等于没写**:
   眼神 (望向/看向/目光落在)、站着坐着不动、风吹衣摆头发、随呼吸轻晃、
   手指收紧/喉结动/下颌绷住这类细微变化、镜头怎么动。画面是纯站姿时更要给一个明确的
   动作起点 (转身/迈步/抬手/回头)。**禁心理词和结果词** (怒/慌/愣住/转为同情/自卑/明白…)
   — 一律写成可见动作。画面句没人的镜 performance 留空, motion 写一个**正在发生的
   物件事件** (灯亮起/门被推开/纸页被风翻过/东西掉下去), 禁「静止」「一切不动」。
10. 「本镜节拍」列非空的镜 (案例弧): 运镜只给 转折/刺激/反应/落点 镜 (主体状态
    改变才动), 讲解/铺垫/概念 镜一律 固定; 节拍=转折 的镜要让人看清转折后的
    第一帧变化。「站位」列是事实, 表演不得与之矛盾; 「观众先知」列是观众应先于
    人物知道的信息 — 画面让观众先看见, 人物还没反应。
11. **相邻镜不许雷同** (实锤: 两镜都是「双手扶梯仰头望向墙顶」只换了景别):
    下一镜的动作、机位角度至少换一样 — 上一镜在看, 这一镜就动手; 上一镜在动手,
    这一镜就走开。只换景别不算换。
每镜一条 JSON: {{"shots":[{{"sid":"s1","size":"中景",
  "cam":{{"kind":"固定","dir":"","amp":"","speed":""}},
  "task":"推进动作","performance":"一句看得见的动作 (空镜留空)",
  "motion":"一句中文","light":"一句中文"}}]}}"""


def _norm_task(raw: Any) -> str:
    """LLM 的 task → 枚举 (含枚举词即收: 「主要是推进动作」→推进动作); 都不含 → ""。"""
    s = str(raw or "")
    return next((t for t in TASKS if t in s), "")


def _batch_prompt(batch: list[dict[str, Any]], arc_of: dict[str, dict],
                  guess_of: dict[str, str],
                  line_of: dict[int, dict] | None = None) -> str:
    """④ 输入 (1125 D 给全): 画面句全文 (旧版截 80 字) + 本镜口播原文 (旧版不给)
    + 本镜节拍/转折行/站位 + 观众先知 — 导演回答得了「画面该给这句旁白添什么」。

    非案例弧: 后四列留空 (列位固定, 提示词只有一种行格式)。"""
    rows = []
    for s in batch:
        a = arc_of.get(str(s.get("arc_id") or "")) or {}
        beat, turn, geo = drama_cols(s.get("line_refs"), a, line_of)
        rows.append(f'{s["sid"]}|{s.get("est_s")}s|{guess_of.get(s["sid"], "中景")}'
                    f'|{str(a.get("world") or "")[:20]}|{str(a.get("narrative") or "")[:60]}'
                    f'|{str(s.get("keyframe_zh") or "")[:400]}'
                    f'|{str(s.get("narration") or "")[:200]}'
                    f'|{beat}|{turn}|{geo}|{str(a.get("audience_first") or "")[:80]}')
    return ("镜号|槽长|景别预填|视觉世界|本弧讲什么|画面句|口播原文|本镜节拍|转折行|站位"
            "|观众先知\n" + "\n".join(rows))


def _llm_fill(shots: list[dict[str, Any]], arcs: list[dict[str, Any]],
              guess_of: dict[str, str], job: dict[str, Any] | None = None,
              line_of: dict[int, dict] | None = None) -> dict[str, dict[str, Any]]:
    """按批生成四元组; 批内自检 (枚举/槽长/相邻景别) 不达标整批补投一次。

    1125 D: 另产 task / performance / beat; 案例弧里运镜只给「主体状态改变」的
    节拍 (其余确定性降固定)。"""
    from app.services.llm_service import get_llm_service, _parse_json
    arc_of = {a["arc_id"]: a for a in arcs}
    _SIZE_FIX = {"大全景": "大场景", "远景": "大场景", "中近景": "近景",
                 "全远": "大场景", "特近": "特写"}
    direct: dict[str, dict[str, Any]] = {}
    total_b = -(-len(shots) // 8)
    for bi, i in enumerate(range(0, len(shots), 8)):
        batch = shots[i:i + 8]
        if job is not None:
            if job.get("cancel"):
                raise SystemExit("已取消")          # 批间生效 (面板 ⛔)
            job["progress"] = {"done": bi, "total": total_b,
                               "current": f"导演参数 {batch[0]['sid']}.."}
        prompt_b = _batch_prompt(batch, arc_of, guess_of, line_of)
        raw = get_llm_service().chat(_SYS, prompt_b, model="pro", temperature=0.4,
                                     response_format={"type": "json_object"},
                                     tag="v3_direct")
        got = {str(r.get("sid")): r for r in (_parse_json(raw).get("shots") or [])}

        def _bad(rows: dict[str, Any]) -> dict[str, list[str]]:
            # 1125 D: 生成时全批查 — 表演 (performance/motion) 禁心理词。校验器对存量
            # 只查案例弧 (零扰动); 这里是新产出的出口, 所有弧一样严。
            # live=True: 废镜闸 (事件槽必须有主体主动做的动作) + 批内相邻镜雷同闸。
            # 人物镜落库时事件槽 = performance — 闸也按「实际会存下去的那一句」查
            # (模型把动作写进表演、motion 留占位时, 查占位符 = 永远不过)。
            rows = {k: {**r, "motion": str(r.get("performance") or r.get("motion") or "")}
                    for k, r in rows.items()}
            b = validate(rows, batch, arcs, live=True)
            for _sid, _r in rows.items():
                _mh = list(dict.fromkeys(mental_hits(_r.get("performance"))
                                         + mental_hits(_r.get("motion"))))[:3]
                if _mh:
                    b.setdefault(_sid, []).insert(
                        0, f"表演含心理/结果词 ({'/'.join(_mh)}) — 翻成手/眼/肩/嘴的可见动作")
            return b

        bad = _bad(got)
        if has_blockers(bad):
            logger.info("[v3:direct] 批 %s 不达标, 补投一次", batch[0]["sid"])
            try:
                # 每镜最多带 2 条问题、每条 80 字 (废镜闸的解法在句子后半段, 截 40 字 = 只报病不给药)
                fb = "; ".join(f"{k}: {' / '.join(str(x)[:80] for x in v[:2])}"
                               for k, v in bad.items() if k not in ("弧级", ADVISORY_KEY))
                raw2 = get_llm_service().chat(
                    _SYS, prompt_b + f"\n【上一版不达标: {fb}。整批重写。】",
                    model="pro", temperature=0.3,
                    response_format={"type": "json_object"}, tag="v3_direct")
                got2 = {str(r.get("sid")): r
                        for r in (_parse_json(raw2).get("shots") or [])}
                if not has_blockers(_bad(got2)):
                    got = got2
            except Exception as exc:  # noqa: BLE001
                logger.warning("[v3:direct] 批补投失败 (沿用首版): %s", exc)
        for s in batch:
            r = got.get(s["sid"])
            if not r:
                continue
            cam = law_cam(r.get("cam") or {})     # 律归一: 固定清幅速/配方型锁档
            kind = str(cam.get("kind") or "固定")
            beat = shot_beat(s.get("line_refs"), arc_of.get(str(s.get("arc_id") or "")))
            if beat and beat not in MOVE_BEATS and kind not in NO_MOVE:
                # 1125 D: 案例弧里运镜只给「主体状态改变」的节拍 — LLM 不稳定遵守,
                # 程序确定性降固定 (与 clamp_move_slots 同款: prompt 只是减量)
                logger.info("[v3:direct] %s 节拍「%s」运镜降固定 (运镜只给 %s 镜)",
                            s["sid"], beat, "/".join(MOVE_BEATS))
                cam = {"kind": "固定", "dir": "", "amp": "", "speed": ""}
                kind = "固定"
            perf = str(r.get("performance") or "").strip()[:120]
            task = _norm_task(r.get("task"))
            if beat and not task:
                # 补投后仍无: 程序兜底最中性的一个 (④ 页没有 task 编辑面, 不留死闸)
                task = "推进动作"
            direct[s["sid"]] = {
                "size": _SIZE_FIX.get(str(r.get("size")), str(r.get("size") or "中景")),
                "cam": {"kind": kind,
                        "dir": str(cam.get("dir") or ""),
                        "amp": "" if kind in NO_MOVE else str(cam.get("amp") or ""),
                        "speed": "" if kind in NO_MOVE else str(cam.get("speed") or "")},
                "task": task,
                "performance": perf,
                "beat": beat,
                # 1125 D: 人物镜的事件槽 = performance (两者同源才是「闭口表演」;
                # 各写一句 = 事件层又回到旁白式描述); 空镜照旧用 motion
                "motion": perf or str(r.get("motion") or "")[:120],
                "light": str(r.get("light") or "")[:80],
            }
    # 1213 转折镜优先吃运镜配额 (用户拍板): 案例弧的转折镜是全弧戏眼 — 槽长合格
    # (6-10s) 而转折镜还是固定/待定时, 确定性升「推」(8/8 可控档)。跑在超额降级之前
    # = 转折镜的配额请求排在 LLM 自选之前; 降级侧同权 (转折镜排在保留序首位)。
    _turn_sid: dict[str, str] = _turn_sids(shots, arc_of)
    _upgrade_turn_moves(direct, shots, _turn_sid)
    # 每弧运镜 ≤MAX_MOVE_PER_ARC: 超额确定性降级为固定 (转折镜优先保留, 其余按镜序)
    per_arc: dict[str, list[str]] = {}
    for s in shots:
        sid = str(s["sid"])
        d = direct.get(sid)
        if not d:
            continue
        aid = str(s.get("arc_id") or "")
        if str((d.get("cam") or {}).get("kind")) not in NO_MOVE:
            per_arc.setdefault(aid, []).append(sid)
    for aid, sids in per_arc.items():
        keep = _turn_sid.get(aid)
        order = ([keep] + [x for x in sids if x != keep]) if keep in sids else sids
        for sid in order[MAX_MOVE_PER_ARC:]:
            direct[sid]["cam"] = {"kind": "固定", "dir": "", "amp": "", "speed": ""}
            logger.info("[v3:direct] 弧 %s 运镜超额, %s 降级固定", aid, sid)
    _fix_adjacency(direct, shots)
    return direct


def _fix_adjacency(direct: dict[str, dict[str, Any]], shots: list[dict[str, Any]]) -> int:
    """相邻镜景别相同 → 确定性换档 (挑与前后镜都不同的最近邻档)。

    批内自检看不见跨批边界 (s8/s9 相邻但不同批) — 整集终检在此修。
    """
    n = 0
    for i in range(1, len(shots)):
        sid = str(shots[i]["sid"])
        d = direct.get(sid)
        prev = direct.get(str(shots[i - 1]["sid"]))
        if not d or not prev:
            continue
        if d.get("size") != prev.get("size"):
            continue
        nxt = direct.get(str(shots[i + 1]["sid"])) if i + 1 < len(shots) else None
        cur = SIZES.index(d["size"])
        forbid = {prev.get("size"), (nxt or {}).get("size")}
        for delta in (1, -1, 2, -2):
            j = cur + delta
            if 0 <= j < len(SIZES) and SIZES[j] not in forbid:
                d["size"] = SIZES[j]
                n += 1
                break
    if n:
        logger.info("[v3:direct] 相邻同景别确定性换档 %d 处", n)
    return n


def _turn_sids(shots: list[dict[str, Any]],
               arc_of: dict[str, dict[str, Any]]) -> dict[str, str]:
    """案例弧 → 转折镜 sid (1213 戏眼优先吃运镜配额的基准表)。无转折行/非案例弧不进表。"""
    out: dict[str, str] = {}
    for aid, a in arc_of.items():
        tn = turn_no(a)
        if tn is None or not is_case_arc(a):
            continue
        for s in shots:
            if str(s.get("arc_id") or "") == aid and not s.get("audio_muted") \
                    and tn in (s.get("line_refs") or []):
                out[aid] = str(s["sid"])
                break
    return out


def _upgrade_turn_moves(direct: dict[str, dict[str, Any]], shots: list[dict[str, Any]],
                        turn_sid: dict[str, str]) -> int:
    """转折镜固定/待定且槽长合格 (MIN_MOVE_SLOT_S~10s) → 确定性升「推」(中幅慢速)。

    1213 用户拍板「转折镜优先吃运镜配额」: 运镜只给主体状态改变的节拍镜 (1125 D),
    而转折 = 全弧最强的状态改变 — 让它排配额第一位, LLM 忘了给也兜得住。槽长不合格
    不强升 (幅度天花板=槽长, 4s 的推看不见), 记日志指回 ③ 拆行。返回升级数。"""
    n = 0
    for aid, sid in turn_sid.items():
        d = direct.get(sid)
        if not d or str((d.get("cam") or {}).get("kind")) not in NO_MOVE:
            continue
        s = next((x for x in shots if str(x["sid"]) == sid), None)
        est = float((s or {}).get("est_s") or 0)
        if not (MIN_MOVE_SLOT_S <= est <= 10.0):
            logger.info("[v3:direct] 弧 %s 转折镜 %s 槽长 %.2fs 不在运镜窗 — 不强升"
                        "(回③拆行后可运)", aid, sid, est)
            continue
        d["cam"] = {"kind": "推", "dir": "", "amp": "中", "speed": "慢"}
        n += 1
        logger.info("[v3:direct] 弧 %s 转折镜 %s 升运镜推 (戏眼优先吃配额)", aid, sid)
    return n


def reroll_one(shots: list[dict[str, Any]], arcs: list[dict[str, Any]],
               sid: str, line_of: dict[int, dict] | None = None) -> dict[str, Any] | None:
    """单镜重掷 (④ 版, v2 cartRedo 对应位): 只重生成该镜四元组, 一镜一批 LLM。"""
    from app.services.llm_service import get_llm_service, _parse_json
    from app.services.anim_pipeline.v3_pipeline.shots import suggest_size
    s = next((x for x in shots if str(x["sid"]) == sid), None)
    if not s:
        return None
    arc_of = {a["arc_id"]: a for a in arcs}
    guess = {sid: suggest_size(s.get("keyframe_zh"))}
    got = _llm_fill([s], arcs, guess, line_of=line_of)
    return got.get(sid)


# ── 放行钩子 = 英文化批 (ID-131; 窗口唯一: ⑤要吃/放行前翻=改稿作废) ────

_EN_SYS = """You translate animation shot descriptions to English. Input lines:
sid|中文画面句|中文主体运动|中文光影|弧实体词表(zh=en对, 可空). Output strict JSON:
{"shots":[{"sid":"s1","keyframe_en":"...","motion_en":"...","light_en":"..."}]}
Rules: keyframe_en is the SAME composition in English (no text/words may appear
in the described image); motion_en describes the same subject motion in English,
never mentioning any on-screen words — one structured sentence (subject + action
+ how it begins and settles); light_en is the same lighting sentence in English,
kept short (lighting stays continuous across neighboring shots). Plain faithful
prose, no camera moves.
When a vocabulary list is given, translate those zh words to EXACTLY those en
words — never synonyms, never rewording; the same entity keeps one identical
English wording across all shots of the arc.
A character name beginning with 观众替身 is ONE stand-in person acting for the
viewer, not a crowd: render it as "the ... stand-in" and never use the words
audience / viewers / crowd for it."""


def _clean_en(text: str) -> str:
    """④ 英译出口归一 (1125): 替身卡名「观众替身」译名里的 audience 摘词 — LLM 译名
    不稳 (ep4 18 镜替身镜 11 镜带 audience, 其余译 the male stand-in), 规则只是减量,
    落盘前 deterministic 归一; finalize / redo.retranslate 两写盘点同尺 (渲染层
    k2.drop_audience 另有出口闸兜存量)。keyframe_en 进 K2 首帧、motion_en 进 H3
    视频, 同一个词两头都不许出现。"""
    from app.services.anim_pipeline.k2 import drop_audience
    return drop_audience(text)


# 英文画面句上限 (字符)。旧值 800: 中文上限 600 字的英译轻易超过, 尾部连半个单词被切
# (1125 ep4 s29 实锤: 「瑜伽垫/哑铃」写在句尾 → ⑥ 词表闸永远不过, 补译三次都卡;
# 盘账 ep1 11 镜 / ep4 7 镜触顶, 提示词里留着 "…halo on the gro" 这类半截词)。
EN_MAX = 1800


def _cap_en(text: str) -> str:
    """英文画面句封顶: 超限在句界落刀 (. ! ? ; 后接空白), 每个词都完整;
    前半段找不到句界 (超长单句) 才硬封顶。"""
    t = str(text or "").strip()
    if len(t) <= EN_MAX:
        return t
    head = t[:EN_MAX]
    cut = max(head.rfind(x) for x in (". ", "! ", "? ", "; "))
    return (head[:cut + 1] if cut >= EN_MAX // 2 else head).rstrip()


def finalize(doc: dict[str, Any]) -> dict[str, Any]:
    """④ 放行: 批量翻译 keyframe_en/motion_en + opening_desc(=keyframe_en) + 冻结戳。

    幂等: 已 frozen 直接返回。冻结后 ③④ 改稿即作废翻译 → 页面转只读 (前端按
    v3.frozen_at 判), 重放行须先解冻 (当前设计: 重跑 ③ 即清戳)。
    """
    import json as _json
    from app.services.llm_service import get_llm_service, _parse_json
    v3 = doc.setdefault("v3", {})
    if v3.get("frozen_at"):
        return {"frozen": True, "already": True,
                "translated": sum(1 for s in (v3.get("shots") or []) if s.get("keyframe_en"))}
    shots = v3.get("shots") or []
    direct = v3.get("direct") or {}
    issues = v3.get("direct_issues") or {}
    if has_blockers(issues) or len(direct) < len(shots):
        raise SystemExit("导演未达标 — 先清镜级问题并填满 34 镜再放行")
    # 批4 事件槽强闸: keyframe_en 缺 **或 motion_en 缺** (非品牌) → 入补译批,
    # 不再静默漏译 (motion_en = 事件槽唯一源, 空 = 渲染 JSON 残废)
    todo = [s for s in shots
            if not s.get("keyframe_en")
            or (not s.get("brand_card")
                and not str((direct.get(s["sid"]) or {}).get("motion_en") or "").strip())]
    # 批3 vocab: 弧词表 zh→en 映射随行注入 — 同实体跨镜同词 (漂移上游因收口)
    arc_vocab = {str(a.get("arc_id")): (a.get("vocab") or [])
                 for a in (v3.get("arcs") or [])}

    def _vocab_txt(s: dict[str, Any]) -> str:
        return "、".join(f'{v["zh"]}={v["en"]}'
                        for v in arc_vocab.get(str(s.get("arc_id") or "")) or [])

    rows = [f'{s["sid"]}|{str(s.get("keyframe_zh") or "")[:400]}'
            f'|{str((direct.get(s["sid"]) or {}).get("motion") or "")[:100]}'
            f'|{str((direct.get(s["sid"]) or {}).get("light") or "")[:60]}'
            f'|{_vocab_txt(s)}'
            for s in todo]
    done = 0
    for i in range(0, len(rows), 12):
        batch = rows[i:i + 12]
        raw = get_llm_service().chat(_EN_SYS, "\n".join(batch), model="pro",
                                     temperature=0.2,
                                     response_format={"type": "json_object"},
                                     tag="v3_en")
        got = {str(r.get("sid")): r for r in (_parse_json(raw).get("shots") or [])}
        for s in todo:
            r = got.get(s["sid"])
            if r:
                s["keyframe_en"] = _cap_en(_clean_en(str(r.get("keyframe_en") or "")))
                s["opening_desc"] = s["keyframe_en"]     # v2 锚定链: 逐字同构
                d = direct.get(s["sid"])
                if d is not None:
                    if r.get("motion_en"):
                        d["motion_en"] = _clean_en(str(r.get("motion_en")))[:400]
                    # 批4 光影槽: ④ light 从死档变消费 (h3 opening 行尾软接线)
                    if r.get("light_en"):
                        d["light_en"] = str(r.get("light_en"))[:200]
                done += 1
    # 批4 存在性强闸: 补译后仍缺 motion_en → 拒放行 (缺批重跑 finalize 自动再投;
    # 品牌镜豁免 — ⑧ 直通零渲染消费)
    miss = [str(s["sid"]) for s in shots if not s.get("brand_card")
            and not str((direct.get(s["sid"]) or {}).get("motion_en") or "").strip()]
    if miss:
        raise SystemExit(f"motion_en 缺失 {len(miss)} 镜 ({','.join(miss[:5])}) — "
                         "事件槽空槽拒放行; 重跑放行补译")
    v3["frozen_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    v3.setdefault("gates", {})["direct"] = True     # 放行=开闸 (轨/⑤ 的 direct 闸点亮)
    logger.info("[v3:direct] 放行英文化 %d/%d 镜, frozen_at=%s", done, len(todo), v3["frozen_at"])
    return {"frozen": True, "translated": done, "total": len(todo)}


def clamp_move_slots(direct: dict[str, dict[str, Any]],
                     shots: list[dict[str, Any]]) -> list[str]:
    """1109 确定性纠正 (⑤ 不亮两轮实锤): 运镜镜槽长 >10s 在 h3 工位物理不可能
    (必截尾) — prompt 规则 304 行早有但 LLM 不稳定遵守 (教义: prompt 只是减量,
    出口闸才是主防线)。程序层强制降固定, 返回纠正清单供日志/回执。

    拆行 (③ 页) 仍是保留运镜的正路 — 那里拆完重跑 ④ 即可恢复运镜。"""
    est = {str(s.get("sid")): float(s.get("est_s") or 0) for s in shots}
    fixed: list[str] = []
    for sid, d in direct.items():
        cam = d.get("cam") or {}
        kind = str(cam.get("kind") or "")
        if kind and kind not in NO_MOVE and est.get(str(sid), 0) > 10.0:
            d["cam"] = {"kind": "固定", "dir": "", "amp": "", "speed": ""}
            fixed.append(f"{sid}({kind}→固定, 槽{est[str(sid)]:.1f}s)")
    if fixed:
        logger.info("[v3:direct] 运镜槽>10s 确定性降固定: %s", ", ".join(fixed))
    return fixed


def run(job: dict[str, Any]) -> None:
    """v3_direct 相位本体: 读 v3.shots → LLM 四元组 → 校验 → v3.direct 落盘。"""
    from app.services.anim_pipeline import shots as shots_mod
    from app.services.anim_pipeline.v3_pipeline.shots import suggest_size

    doc = shots_mod.load_doc(job["book_title"], job["ep"])
    v3 = doc.setdefault("v3", {})
    shots = v3.get("shots") or []
    if not shots:
        raise SystemExit("未切镜 — 先跑 ③ 分镜文字")
    job["progress"] = {"done": 0, "total": 1, "current": "导演参数生成中"}
    guess_of = {s["sid"]: suggest_size(s.get("keyframe_zh")) for s in shots}
    direct = _llm_fill(shots, v3.get("arcs") or [], guess_of, job,
                       line_of={ln["no"]: ln for ln in (v3.get("lines") or [])})
    clamp_move_slots(direct, shots)   # 1109: 确定性纠正先于校验 (LLM 不稳定遵守)
    issues = validate(direct, shots, v3.get("arcs") or [], live=True)
    # 步数/工位/英文句是执行参数, 随镜固化 (H3 壳直接取, 不再判)
    for s in shots:
        d = direct.get(s["sid"])
        if d:
            d["steps"] = steps_for(s)
            d["station"] = station_for(d.get("cam"))
            d["clause"] = cam_clause(d.get("cam"), str(d.get("motion_en") or ""))
    v3["direct"] = direct
    v3["direct_issues"] = issues
    v3.setdefault("gates", {})["direct"] = False      # 人闸: 前端确认放行
    v3["direct_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    shots_mod.save(doc)
    job["result"] = {"shots": len(direct),
                     "issues": sum(len(v) for v in issues.values()),
                     "moves": sum(1 for d in direct.values()
                                  if str((d.get("cam") or {}).get("kind"))
                                  not in NO_MOVE),
                     # 1125 D: 案例弧镜数 (带节拍 = 走了「戏」的新路)
                     "case_shots": sum(1 for d in direct.values() if d.get("beat"))}
    logger.info("[v3:direct] %s ep%d: %d 镜导演参数 (问题 %d) → shots.json v3 ✓",
                job["book_title"], job["ep"], len(direct), job["result"]["issues"])
