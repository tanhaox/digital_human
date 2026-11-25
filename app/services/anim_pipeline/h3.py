# -*- coding: utf-8 -*-
"""H3 批生视频 — 节拍式提示词壳 (用户最爱视频 f8050007 配方, 2026-09-11 用户画检认证).

图 = fl2va pruned int8 + v4_step600 turbo 4步 sigma, 1024 最长边, 无音频, 热 ~102s/10s.
提示词壳 = 用户终版胜出结构 (比我 0911 单拍实证版高一档):
  首帧对齐行 + Identity lock + 屏显例外 + Physical lock 全程段
  + 多拍时间轴 (每拍 "continuing from the previous beat" 衔接, 每拍句尾无人声否定)
  + soundscape 静音底噪 (不是 N/A) + music N/A
拍结构由规划器产出 (beats), 壳由代码拼 — LLM 只填内容不发明结构.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from . import brand as brand_mod
from . import (
    comfy,
)
from . import ledger as _ledger
from . import shots as shots_mod
from .config import load, resolve_style
from .law_blocks import MOVE_WORDS as _LAW_MOVE_WORDS  # 1101 U1 军规词表唯一源

logger = logging.getLogger(__name__)

# 全程生命条款 (0915 三层模型定稿: 第2层动画层 = 已有物品尽管动, 纹理稳定防抖)
# 旧版"无风无粒子"是吉普力水彩全屏抖动的补丁, 误伤赛璐璐物品动效 — 改为动效+纹理分离
# 1012 修: 旧尾句硬编码"flat cel-shaded / clean line art"赛璐璐质感 — 对流体/3D 等
# 非赛璐璐书反着说 (逼模型把流体帧拗成平涂), 改为 Picture 1 中性锚; 各书质感由
# h3_style (风格锚) + motion_style (动画律) 承担
# 1012 修2 (国旗实锤): 旧示例清单里的 "flags waving" 是教模型加旗的邀请函 —
# 城市场景中国旗/美国国旗全是它招来的 (0915 起每条视频都带); 换中性示例 + 禁新增物件
# 1016 修 (s02/s04/s06/s07 全员被框进家居环境实锤): 旧示例清单里 curtains
# swaying 等具象名词 = 画物邀请函 (同 1012 修2 flags waving 家族) — 模型为了
# "让窗帘摆" 会把外景隐喻场景重建成有窗帘的室内。改纯中性表述, 零示例枚举。
AMBIENT_LIFE = (
    "Objects already visible in Picture 1 may move naturally in place, consistent "
    "with what they are. Colors, shading and surface textures remain exactly as in "
    "Picture 1; no texture shimmer. The video adds NOTHING that is not visible in "
    "Picture 1: no new object, scenery element, decoration or written mark of any "
    "kind appears at any moment — only what is already visible in the first frame "
    "may move."
)
# (TEXT_POLICY 常量已删 1107 — 0915 起"动画中文字出场"的政策线全终: 1021 事件字
# 停渲 → 1107 图内字通道下线 (用户令: 所有视频零汉字), 渲字政策无任何消费者,
# 全镜恒走 NO_TEXT_POLICY。历史文本见 git。)
def _de_traditional(s: str) -> str:
    """traditional → hand-drawn (0919 隐形bug: 风格词被视频模型读成繁体中文)。

    1016 修3: 净化点从"拼装完的整段出口"上收到各动态注入行 — 出口全文扫曾误伤
    TEXT_POLICY 反繁体禁令本体 ("Traditional Chinese glyphs ... FORBIDDEN")。"""
    return re.sub(r"(?i)\btraditional\b", "hand-drawn", s)


# 1016 修 (ep4 全镜大量乱码中文实锤): 无上屏字的镜 (h3_text_event/in_image_text
# 皆无) 走整段硬禁字 — 旧版对这类镜也枚举 20~29 个动作散文汉字当
# "permitted glyphs, copied stroke-for-stroke", 等于请模型画字。
NO_TEXT_POLICY = (
    "Hard no-text rule: this video contains NO text of any kind — no Chinese "
    "characters, no letters, no digits, no logos, no captions, no subtitles, no "
    "UI, no writing-like marks on any surface. Surfaces that would normally "
    "carry text — signboards, door plates, billboards, screens, cards, "
    "newspapers, phone or computer displays — stay completely blank or purely "
    "pictorial, exactly as in Picture 1; never invent, add or fill in any "
    "glyph. If a text-like mark happens to exist in Picture 1 it stays "
    "pixel-frozen and unchanged for the whole video. The Chinese words in this "
    "description are scene directions only, never on-screen text."
)


SOUNDSCAPE = (
    "Silent video, ambient room tone only at a barely audible level. "
    "No human voice of any kind."
)


def style_h3(book_title: str = "", page: str = "") -> str:
    """H3 风格锚 — 从书级风格配方读 (风格随书变, 单一事实源同 K2).

    0919 隐形bug根治: "Traditional ... style" 会被模型读成 Traditional Chinese —
    中文文字出场漂成繁体, 繁体笔画动画易错 (用户实锤)。出口统一净化为 hand-drawn。
    1007 修 (s22 首帧跳+风格变实锤): page="k2" 时读 page_overrides 的 h3_style —
    旧版读 base "Abstract fluid neon" → H3 用抽象霓虹风格动画, K2 用卡通风格出图,
    两层风格割裂 = 视频完全跳离首帧。"""
    st = resolve_style(book_title)
    if page and isinstance(st.get("page_overrides"), dict):
        ov = st["page_overrides"].get(page) or {}
        if ov.get("h3_style"):
            return re.sub(r"(?i)\btraditional\b", "hand-drawn", str(ov["h3_style"]))
    s = st.get("h3_style") or (
        "1988 hand-drawn cel animation style, clean line art, flat vivid colors, sharp cel-shading")
    return re.sub(r"(?i)\btraditional\b", "hand-drawn", s)


def _ts(t: float) -> str:
    """秒 → [00:02.5] 节拍时间戳格式."""
    return f"[00:{t:04.1f}]"


_BIBLE_MOTION: dict[str, tuple[float, str]] = {}  # book_title → (圣经mtime, 动画律)
_BIBLE_ERA: dict[str, tuple[float, str]] = {}    # book_title → (圣经mtime, 时代锚)


def parse_era_anchor(raw: str, segment_after_colon: bool = False) -> str:
    """era_anchor 单一解析口 (1017 W2 归一)。

    默认整串截 300 (H3 场景时代锁语义); segment_after_colon=True 返回冒号后
    服饰段 (assembler 替身 look 派生语义 — 旧版 assembler 本地切, 两处解析
    语义并存实锤, 收口于此)。"""
    raw = str(raw or "").strip()
    if not segment_after_colon:
        return raw[:300]
    for sep in ("：", ":"):
        if sep in raw:
            return raw.split(sep, 1)[1].strip()
    return raw


def era_anchor(book_title: str = "") -> str:
    """圣经时代锚 (1012 场景时代锁): 圣经 era_anchor 字段直读, mtime 守卫。

    治 H3 场景漂移 (国风风格卡带 "ancient Chinese palace setting" → 当代职场书
    视频变古装宫殿+红旗实锤): 风格锚管画法, 时代锚管场景 — 两权分立。"""
    if not book_title:
        return ""
    try:
        from .director2 import _bible_cache_path
        p = _bible_cache_path(book_title)
        mt = p.stat().st_mtime
        hit = _BIBLE_ERA.get(book_title)
        if hit and hit[0] == mt:
            return hit[1]
        raw = str(json.loads(p.read_text(encoding="utf-8"))
                  .get("era_anchor") or "").strip()
        out = raw[:300]
        _BIBLE_ERA[book_title] = (mt, out)
        return out
    except Exception:  # noqa: BLE001 — 无圣经/无字段 = 不注入
        return ""


def motion_style(book_title: str = "") -> str:
    """圣经动画律 (1012 书级运动风格通道, 治 H3 运动随机 — 卓有实锤"液态/雾气"
    即 K2 首帧只锁长相、运动语言无锚, 模型自由发挥): 全程运动语言一句军规,
    进 h3/r2v 双工位提示词。无圣经/空字段 = 原行为零扰动。
    mtime 守卫 — 圣经手填/保存后免重启即生效 (同 k2.bible_negative 口径)。"""
    if not book_title:
        return ""
    try:
        from .director2 import _bible_cache_path
        p = _bible_cache_path(book_title)
        mt = p.stat().st_mtime
        hit = _BIBLE_MOTION.get(book_title)
        if hit and hit[0] == mt:
            return hit[1]
        raw = str(json.loads(p.read_text(encoding="utf-8"))
                  .get("motion_style") or "").strip()
        out = raw[:400]
        _BIBLE_MOTION[book_title] = (mt, out)
        return out
    except Exception:  # noqa: BLE001 — 无圣经/无字段 = 不注入
        return ""


# 1016 修 (s16/17/18/21【王冠宝石】+ s32 无意义中文实锤, 58/62 镜中招): fallback
# 模板把中文场景名写进英文首帧锚 ("scene: 王冠宝石 机械臂") — 视频模型当片头
# 大字/字幕画出来。组装时剥离中文标签段, 场景完全由 Picture 1 承担 (ID-095 军规)。
_SCENE_LABEL_RE = re.compile(r"scene:\s*[一-鿿][^,，]*")


def _strip_scene_label(s: str) -> str:
    return _SCENE_LABEL_RE.sub("scene: exactly as shown in Picture 1", s)


_BIBLE_POLICY: dict[str, tuple[float, str]] = {}  # book_title → (mtime, 角色纪律)


def character_policy(book_title: str = "") -> str:
    """圣经 character_policy 单读口 (1017 无脸根治: 旧版只喂规划 LLM 不进渲染链).

    mtime 守卫同 era_anchor/motion_style — 圣经手改保存即生效。"""
    if not book_title:
        return ""
    try:
        from .director2 import _bible_cache_path
        p = _bible_cache_path(book_title)
        mt = p.stat().st_mtime
        hit = _BIBLE_POLICY.get(book_title)
        if hit and hit[0] == mt:
            return hit[1]
        raw = str(json.loads(p.read_text(encoding="utf-8"))
                  .get("character_policy") or "").strip()
        out = raw[:400]
        _BIBLE_POLICY[book_title] = (mt, out)
        return out
    except Exception:  # noqa: BLE001 — 无圣经/无字段 = 不注入
        return ""


# 1107 批2 平权: 书写反律/面部新生物禁令 升单源常量 — h3 与 r2v 双工位一口径
# (s4 书写镜战役实锤: 药下错工位, s4 在 r2v 而 h3 侧三轮修改无效)。
WRITE_HIT_RE = re.compile(
    r"(?i)\b(pen|pens|pencil|nib|brush(es)?|chalk|marker|writes?|writing|"
    r"inscri\w+|signature|handwriting)\b")
WRITING_COUNTER_RULE = (
    "Writing counter-rule: THE WRITING NEVER HAPPENS. The pen, pencil, "
    "brush or chalk stays raised or hovering for the whole video — the "
    "hand never completes any stroke and never touches the writing "
    "surface; the gesture remains frozen at the moment just before "
    "writing. No letters, numbers, words or writing-like marks ever "
    "appear, accumulate or grow on any surface; every surface "
    "(whiteboard, paper, board, screen) stays exactly as blank as in "
    "Picture 1 for the whole video.")
FACE_IDENTITY_BAN = (
    "Face identity ban (this video previously grew new facial hair on a "
    "character — hard rule): every character's face stays pixel-identical to "
    "Picture 1 for the whole video — no beard, moustache, stubble or any new "
    "facial hair ever appears or grows; the jawline, skin, eyebrows and all "
    "facial features never morph, age or change in any frame.")

# 1108 批A-5 ①: character_policy 召唤句剥离 — policy 正向点名「名人靠…胡须、
# 眼镜…识别」把面部毛/眼镜词送上桌 (s25/31/33/35/s45 视频层长须实锤: 首帧净、
# 尾帧长须; policy 尾部"一律光洁"压不住 = 令41 串尾弱锚定律)。1024 铁律: 词
# 不上桌才是根治。确定性剥句: 含「识别」且含 名人/胡须/眼镜 的整句 (书级无关,
# 圣经数据源不动)。
_POLICY_SEG_RE = re.compile(r"[^。；;]*[。；;]?")

# 1125 第三类召唤句: 出场密度句 — 各书圣经 character_policy 同构开头, 是写给规划层的
# 选角方针 (「每集1-3个核心人物 (贯穿人物+情境角色)…协作场景渐增」「每镜保持2-4个
# 角色」)。进渲染提示词 = 读成「每镜再画两三个配角」。证据口径 (ep4 人眼): 汇总方向
# 一致 — s41 密度句在 2/14 单人 / 不在 8/12, 但隔着进程有混淆, 单因配对未测成 (1125
# 两次显卡驱动错误中断); 按定义规划层方针不该进渲染层, 先收 K2。只认选角结构词 —
# 「人物出场时必须露脸」这类渲染规则句不带这些词, 不在剥除面内。
_CAST_DENSITY_RE = re.compile(
    r"出场密度|出场策略|固定出场|每镜|每集|每场|核心人物|核心角色|情境角色|情境性配角|"
    r"贯穿人物|协作场景")

# 1108 批A-5 ②: 无人物镜 EN 种子词剥离 — s51 opening_desc "a man's hand…"
# 把 "man" 送上桌, 视频中途长出眼镜+领带男 (p0 HAND-ONLY / p50 PERSON 实锤);
# s54 全文零人物词仍冒 = 纯 per-seed 先验 (换 seed 重掷治, 不归文本通道)。
_HAND_SEED_RE = re.compile(
    r"(?i)\b(?:a|an)\s+(?:man|woman|male|female)'s\s+"
    r"(hand|hands|finger|fingers|arm|arms|fist|fists|palm|palms)\b")

# 1109 令53: 无人物镜 EN 人物残留词剥离 — s3 实锤 (beats "blurred figures
# flicker behind the frosted glass" → H3 把玻璃后剪影实体化成与全片 2.5D 冲突
# 的 2D 路人, 还按「笔在画=邀请」造人执笔书写): 人影/剪影不在人物词表 → 判了
# 无人物镜, 人物词就不该上桌 — 人物词在场 + 人物锁全撤 = 模型自由发挥。
# figure/silhouette 在此判据下无图表义; 同 _HAND_SEED_RE 先例只动拼装串不落盘。
_FIG_SEED_RE = re.compile(
    r"(?i)\b((?:blurred|faint|dim|dark|vague)\s+)?(figures?|silhouettes?)\b")
_FIG_SEED_SUB = r"\1shapes"


def strip_cast_density(cp: str) -> str:
    """只剥出场密度句 (1125) — **K2 文生图工位专用**。h3/r2v 不接: 视频侧未验证
    (1108 批A-4 人物镜两锁契约字节不动; 纪律只有密度一句时整行消失、密度与露脸规则
    同句时连露脸规则一起剥 — test_h3_hand_person_gate 两道守卫实锤拦下)。"""
    return _POLICY_SEG_RE.sub(
        lambda m: "" if _CAST_DENSITY_RE.search(m.group(0)) else m.group(0), cp or "").strip()


def _strip_policy_summon(cp: str) -> str:
    """剥 character_policy 的召唤句 (确定性, 零 LLM)。

    两类整句剥: ① 识别句 (含「识别」且含 名人/胡须/眼镜 — 正向点名);
    ② 任何框架下的面部毛词句 (无胡须/禁胡茬 这类否定句同样剥 — 1210 串旗
    机制: 禁句具象词被视频模型当正向提示; 视频层外观唯一事实源=Picture 1/
    参考图 + identity lock, 文本不上桌零信息损失)。
    (出场密度句不在此剥 — 见 strip_cast_density, 仅 K2。)"""
    _BEARD = ("胡须", "胡子", "胡茬", "络腮胡", "山羊胡", "八字胡")
    def _drop(m):
        seg = m.group(0)
        if any(w in seg for w in _BEARD):
            return ""
        if "识别" in seg and any(w in seg for w in ("名人", "眼镜")):
            return ""
        return seg
    return _POLICY_SEG_RE.sub(_drop, cp).strip()


def arc_thesis(doc: dict[str, Any], arc_id: str = "") -> str:
    """弧主旨单读口 (1017 W3, 立意单一源): doc.arcs 的 metaphor_core 优先,
    visual_metaphor 降级 — K2/H3/r2v 各拼一行主旨锚, 组装器不推导。"""
    if not arc_id:
        return ""
    for a in doc.get("arcs") or []:
        if str(a.get("arc_id") or "") == str(arc_id):
            return str(a.get("metaphor_core") or a.get("visual_metaphor") or "").strip()[:120]
    return ""


def build_prompt(anim: dict[str, Any], book_title: str = "", page: str = "",
                 text_event: dict | None = None, in_image_text: list | None = None,
                 thesis: str = "", zh_scene: str = "",
                 cast_names: "tuple[str, ...] | list[str]" = ()) -> str:
    # 1016 修2: text_event/in_image_text 从镜级直传 — 旧版读 anim.get(...) 永远为空
    # (两字段在镜级, 调用方却只传 shot["anim"]), 事件字/合成字从未真正进过提示词.
    beats = anim["beats"]
    # 批4 光影槽: ④ light_en 软接线 (空则跳过 — 存量镜/未补译镜零扰动)
    _light = str(anim.get("light_en") or "").strip()
    # 1108 批A-4: 无人物镜 (空镜/手部特写) 两锁收口 — 手=种子, character_policy
    # "角色固定出场/必须有脸/胡须眼镜识别词" + identity lock "characters' faces"
    # =放大器, 5/5 手部镜视频中途冒整人实锤 (s30/s51/s52/s54/s55); 纯空镜无
    # 种子不冒 (4/4 佐证)。判据同 K2 批A-3 (_scene_has_person, 手部剥词);
    # zh_scene 不传 (v2 路) = 字节不动。
    _no_person = False
    if str(zh_scene or "").strip():
        from .k2 import _scene_has_person
        _no_person = not _scene_has_person(zh_scene, book_title, cast_names)
    if _no_person:  # 1108 批A-5 ②: 无人物镜种子词剥离 — 只动拼装串不落盘
        # 1109 令53: 剥词面扩 figures/silhouettes (s3 空镜冒 2D 路人实锤)
        def _strip_person_seed(txt: str) -> str:
            return _FIG_SEED_RE.sub(
                _FIG_SEED_SUB, _HAND_SEED_RE.sub(r"the \1", txt))
        anim = dict(anim)
        anim["opening_desc"] = _strip_person_seed(
            str(anim.get("opening_desc") or ""))
        anim["beats"] = [
            {**b, "motion": _strip_person_seed(str(b.get("motion") or ""))}
            for b in (anim.get("beats") or [])]
        beats = anim["beats"]
    _ident = ("Identity lock: keep all characters' faces, hairstyles and "
              "outfits consistent with Picture 1 — outfit COLORS stay pixel-faithful to Picture 1 for "
              "every frame: no recoloring, no hue shift, no costume redesign.")
    if _no_person:  # 正向改写: 不断言 faces (1024 铁律, 不枚举禁物防反向召唤)
        _ident = ("Identity lock: everything visible in Picture 1 stays itself for "
                  "every frame — outfit and object COLORS stay pixel-faithful to "
                  "Picture 1: no recoloring, no hue shift, no costume redesign.")
    lines = [
        "integrated_multimodal_description:",
        f"[Shot 1] {style_h3(book_title, page=page)}. At 0.00 seconds the frame fully matches Picture 1: "
        f"{_strip_scene_label(_de_traditional(anim['opening_desc'].strip()))}. {_ident}"
        + (f" Lighting continuity: {_light}" if _light else ""),
        "",
        f"Physical lock for the whole video: {_de_traditional(anim['physical_lock'].strip())} — "
        "the camera viewpoint stays locked to Picture 1; only a very slight push-in or "
        "pull-back is allowed; strictly no lateral panning or tracking; no large-area "
        "repaint of the scene (no costumes or objects morphing into different shapes).",
        "",
    ]
    # 1017 W3: 弧主旨锚 (立意=圣经+弧主旨 单一源, 组装器只拼不推导)
    # 1107 s4 二/三轮实锤 (白板+笔+中文主旨「丑话清单」=最强写字邀请,
    # 0.5s 起笔, 行内免责压不住): 书写语义镜直接**不注主旨锚** — 词不上
    # 桌才是根治 (与 1016 中文场景标签剥除同构)。非书写镜保留主旨锚+免责
    # (任何载体面都可能画主旨词, 不只笔类镜)。
    # 1108 批A-5b: 扫描面扩 opening_desc — s52 实锤 (笔在画面句不在 beats,
    # 反律没开火, 视频照样在纸上写字); 书写语义对冲必须覆盖两载体。
    _beat_blob = " ".join(
        [str(anim.get("opening_desc") or "")]
        + [str(b.get("motion") or "") for b in anim.get("beats") or []])
    _write_hit = WRITE_HIT_RE.search(_beat_blob)
    if thesis and not _write_hit:
        lines.append(
            f"Narrative anchor: {thesis} — the scene, props and motion all serve "
            "this thesis. The anchor words are story direction ONLY, never content "
            "to write, say or display: no part of the anchor ever appears as text "
            "on any surface, board, screen or sign.")
        lines.append("")
    # 1017 无脸根治: 圣经角色纪律进渲染链 (逐字取书, 组装器不推导)
    _cp = _strip_policy_summon(character_policy(book_title))  # 批A-5 ①: 识别召唤句不上桌
    if _cp and not _no_person:  # 1108 批A-4: 无人物镜不注 — "角色固定出场/必须有脸"是冒人召唤
        lines.append(f"Character law (book bible, mandatory): {_cp}")
        lines.append("")
    # 1012 场景时代锁 (治风格卡场景越权): 风格锚只管画法, 场景/服饰/环境归时代锚
    # 与 Picture 1。**纯正向锚定** — 禁句里点名禁物 (红旗/灯笼/宫殿), 视频模型会把
    # 否定句里的具象词当正向提示用 (negation-induced hallucination, 串旗实锤:
    # 越禁越长)。只描述"该是什么", 永不枚举"不许出现什么"。
    _era = _de_traditional(era_anchor(book_title))
    if _era:
        lines.append(
            f"Scene era lock (book-level, overrides any style wording): {_era} "
            "— costumes, props and environments obey this and Picture 1. The art "
            "style governs rendering texture ONLY; it never re-stages the scene. "
            "Every part of Picture 1 stays itself for the whole video: the same "
            "setting, the same objects and the same background as the first "
            "frame; nothing new is added at any moment.")
        lines.append("")
    # 1012 书级动画律 (治运动随机): 全程运动语言锚, 优先级高于单拍措辞 —
    # 规划器 beats 逐镜具体动作不变, 但运动"气质" (液态/雾气/弹性/节奏) 由它钉死
    _motion = _de_traditional(motion_style(book_title))
    if _motion:
        lines.append(
            f"Motion style law for the whole video (book-level animation style): {_motion} "
            "— every beat obeys this motion language; when a beat's wording conflicts "
            "with this law, the law wins.")
        lines.append("")
    lines += [AMBIENT_LIFE, ""]
    # 1107 用户令 (所有视频零汉字): 文字政策终态 — 全镜恒走整段硬禁字
    # NO_TEXT_POLICY。旧三分支 (事件字 TEXT_POLICY 渲字 1021 停渲 / in_image_text
    # 合成字冻结 1107 图内字通道下线 / glyph lock 白名单 = 画字邀请函) 全部废除;
    # in_image_text 参数保留纯为调用方签名兼容, 逻辑恒忽略。存量 doc 若 K2 老图
    # 已合成字 (text_passed 史), NO_TEXT_POLICY 的 "text-like mark ... stays
    # pixel-frozen" 兜底冻结, 根治=重做图。
    lines.append(NO_TEXT_POLICY)
    lines.append("")
    # 1017 W2 S1 (K2/H3 视觉统一加强): 冻结瞬间军规 — 全镜通用锚, 不依赖
    # beats_enrich 覆盖。治 beats 与图冻结瞬间错位 (s09 实锤: 图里卡已举在
    # 手上, beats 写"伸手捏起" → 模型重排画面换构图)。
    lines.append(
        "Continuity law: all motion continues from the exact frozen pose of "
        "Picture 1 — never rewind the action, never pre-stage a pose or object "
        "that is not already visible in the first frame.")
    lines.append("")
    # 1021 (ep7 s14 实锤: NO_TEXT_POLICY 压不住"笔+纸"书写先验 — 红笔划记录单
    # → 模型自动画字/笔画): 书写语义确定性对冲 — beats 含笔/写类词即追加
    # 1107 s4 实锤升级: 旧版只禁"结果" (leaves NO marks) 压不住书写**动作**先验 —
    # "about to write" 8s 镜模型照样把字写出来。禁令升到动作层: 笔永不落下,
    # 手势冻结在书写前一刻 (首帧动势律同口径 — 起点帧即终点帧)。
    # (_beat_blob/_write_hit 已前移至主旨锚处 — 书写镜不注主旨锚)
    if _write_hit:
        lines.append(WRITING_COUNTER_RULE)
        lines.append("")
    for i, b in enumerate(beats):
        motion = _de_traditional(b["motion"].strip())
        ending = _de_traditional((anim.get("ending") or "").strip())
        if i == len(beats) - 1 and ending:
            # 规划器常把结尾复述进末拍, 已含则不重复追加
            if ending[:60].lower() not in motion.lower():
                motion = f"{motion} {ending}"
        chain = "" if i == 0 else "continuing from the previous beat — "
        lines.append(
            f"From {_ts(float(b['t_start']))} to {_ts(float(b['t_end']))}, "
            f"{chain}{motion} No human voice of any kind."
        )
    lines += [
        "",
        "overall_soundscape:",
        SOUNDSCAPE,
        "",
        "non_diegetic_music:",
        "N/A",
    ]
    # 1016 修3: traditional 净化已上收到各动态注入行 (_de_traditional) — 旧版出口
    # 全文扫误伤 TEXT_POLICY 本体 ("Traditional Chinese glyphs ... FORBIDDEN" 被改成
    # "hand-drawn ... FORBIDDEN", 反繁体禁令自废)
    return "\n".join(lines)


# ── 1024 B-CAM1 运镜镜 (依据 docs/guides/h3_camera_language_guide.md v2.3) ──
# 触发: 镜级 camera 含显式运镜词 (左摇/右摇/上摇/下摇/拉近/拉远) → 该镜走运镜
# 模式, 普通镜零变化。实证 (1024 十轮): ① 16:9 画布缩放落 1024x576 (双轴 %64=0)
# → 横摇每 24 帧顿跳 (Wan2GP#2279, okkazoo 24 renders), 预裁 1024:608 纵横比出
# 雷区; ② prompt 三暗坑对抗运镜 (军规句禁摇 / era lock 禁画外新内容 /
# locked-off camera); ③ 缺 I2VA 首行则与官方两段式不对齐。步数 8 不动 (已实证)。
# 1101 U1 单源化: 词面以 law_blocks.MOVE_WORDS 为准 (改词表只改 law_blocks);
# 本表只补英文 kind 映射 — law 新增词无映射会当场 KeyError, 漂移不可能静默。
_CAM_KIND_MAP = {"左摇": "pan_left", "右摇": "pan_right", "上摇": "tilt_up",
                 "下摇": "tilt_down", "拉近": "push_in", "拉远": "pull_back"}
_CAM_MOVE_KINDS = tuple((w, _CAM_KIND_MAP[w]) for w in _LAW_MOVE_WORDS)
_CAM_BAN = (
    "the camera viewpoint stays locked to Picture 1; only a very slight push-in or "
    "pull-back is allowed; strictly no lateral panning or tracking; no large-area "
    "repaint of the scene (no costumes or objects morphing into different shapes).")
_CAM_ERA_OLD = (
    "Every part of Picture 1 stays itself for the whole video: the same "
    "setting, the same objects and the same background as the first "
    "frame; nothing new is added at any moment.")
_CAM_ERA_NEW = (
    "Every part of Picture 1 stays itself while on screen; any content revealed "
    "beyond the original frame edges continues the same setting, the same "
    "lighting and the same art style seamlessly.")
_CAM_I2VA = "For the target video, at 0.00 seconds, Picture 1 is fully referenced.\n"
_CAM_PERMIT = {
    "pan_left": (
        "the camera pans left with large amplitude at slow speed as the scene's own "
        "action continues — one continuous viewpoint move, not subject motion: the "
        "framing travels past the original left edge of Picture 1 while the subjects "
        "stay where they are in the world; the horizon stays level and straight "
        "lines stay straight"),
    "pan_right": (
        "the camera pans right with large amplitude at slow speed as the scene's own "
        "action continues — one continuous viewpoint move, not subject motion: the "
        "framing travels past the original right edge of Picture 1 while the subjects "
        "stay where they are in the world; the horizon stays level and straight "
        "lines stay straight"),
    "tilt_up": (
        "the camera tilts upward with large amplitude at slow speed as the scene's "
        "own action continues — one continuous viewpoint move, not subject motion: "
        "the view lifts past the original top edge of Picture 1 while the subjects "
        "stay where they are in the world; vertical lines stay straight"),
    "tilt_down": (
        "the camera tilts downward with large amplitude at slow speed as the scene's "
        "own action continues — one continuous viewpoint move, not subject motion: "
        "the view drops past the original bottom edge of Picture 1 while the subjects "
        "stay where they are in the world; vertical lines stay straight"),
    "push_in": (
        "the camera pushes in with large amplitude at slow speed toward the center "
        "of the action — one continuous viewpoint move, not subject motion; the "
        "whole scene keeps its exact shape; no lateral panning, no orbit, no roll"),
    "pull_back": (
        "the camera pulls back with large amplitude at slow speed, revealing more "
        "of the scene around the original framing — one continuous viewpoint move, "
        "not subject motion; the whole scene keeps its exact shape; no lateral "
        "panning, no orbit, no roll"),
}


_CAM_SPEED_WORD = {"快": "fast", "中": "moderate", "慢": "slow"}
_CAM_AMP_WORD = {"大": "large", "中": "medium", "小": "small"}
_CAM_DIR_WORD = {"左": "left", "右": "right"}

# 1106 v3 实锤 (ep5 s2/s3 慢镜头): 圣经 motion_style 或含"相机固定仅极轻微缓推",
# 且 prompt 明文 "when a beat's wording conflicts with this law, the law wins" —
# 运镜镜不豁免则相机令被书律压回固定 → 内容动作拉满全槽长 = 慢镜头观感。
_CAM_LAW_WAIVER = (
    "Camera override for this shot: an explicit camera move is intended — "
    "any fixed-camera / slight-push-only default in the Motion style law below "
    "is suspended for this shot; the camera instruction in the opening line is "
    "the single authority.\n")
# 二次实锤 (重烧后仍慢, 抽帧 0.5s/6s 画面未动): 豁免句与书律 "law wins" 并存 =
# 矛盾 meta 指令, 模型选保守侧 → 书律尾句直接改写 (仅 v3 镜)。
_CAM_LAW_WINS_OLD = (
    "— every beat obeys this motion language; when a beat's wording conflicts "
    "with this law, the law wins.")
_CAM_LAW_WINS_NEW = (
    "— every beat obeys this motion language for character and object motion "
    "ONLY; camera movement follows the opening camera instruction, which "
    "overrides every camera default in this law.")

# 跟/弧 专属句 (1106 二次实锤): _CAM_PERMIT 是"摇"族句 — "not subject motion...
# subjects stay where they are" 把跟镜主体钉死; push_in 句 "no orbit" 又禁弧镜。
# v3 kind 在场时改用对症句, 主体随机位走 (跟) / 环绕机位 (弧)。
_CAM_TRACK_TPL = (
    "the camera tracks {dir}with {amp} amplitude at {speed} speed alongside the "
    "moving subject — a tracking shot: the camera and the main subject travel "
    "together through the world, the subject itself moves at its full natural "
    "pace (this is subject motion, not a static-viewpoint pan) while the road "
    "and landscape stream past the framing; the horizon stays level and "
    "straight lines stay straight")
_CAM_ARC_TPL = (
    "the camera arcs around the main subject with {amp} amplitude at {speed} "
    "speed — one continuous orbiting viewpoint move; the subject keeps its "
    "exact shape, identity and framing size while the background rotates "
    "around it")
# 跟镜主体要行进: AMBIENT_LIFE "move naturally in place" 的 in place 是第二道钉子
_AMBIENT_IN_PLACE_OLD = "Objects already visible in Picture 1 may move naturally in place, consistent "
_AMBIENT_IN_PLACE_NEW = ("Objects already visible in Picture 1 may move naturally — including "
                         "traveling through the world on a tracking shot — consistent ")


def _cam_track_sentence(v3_dir: str, speed: str, amp: str) -> str:
    _dw = _CAM_DIR_WORD.get(str(v3_dir or ""))
    _dir = (f"to the {_dw} " if _dw else "")
    return _CAM_TRACK_TPL.format(
        dir=_dir, speed=_CAM_SPEED_WORD.get(speed, "slow"),
        amp=_CAM_AMP_WORD.get(amp, "large"))


def _cam_arc_sentence(speed: str, amp: str) -> str:
    return _CAM_ARC_TPL.format(speed=_CAM_SPEED_WORD.get(speed, "slow"),
                               amp=_CAM_AMP_WORD.get(amp, "large"))


def _cam_permit_sentence(kind: str, speed: str = "", amp: str = "") -> str:
    """1106 v3: 运镜令幅/速按 ④导演四元组参数化 — 旧文案硬编码 "large amplitude
    at slow speed" (B-CAM1 防顿跳保守档), v3 speed=快 时与官方句打架, H3 折中
    取慢 → 慢镜头实锤。v2 镜无四元组 → 空参走原文, 零扰动。"""
    s = _CAM_PERMIT[kind]
    _sp = _CAM_SPEED_WORD.get(str(speed or ""))
    _am = _CAM_AMP_WORD.get(str(amp or ""))
    if _sp:
        s = s.replace("at slow speed", f"at {_sp} speed")
    if _am:
        s = s.replace("with large amplitude", f"with {_am} amplitude")
    return s


def cam_move_kind(camera: str) -> str:
    """镜级 camera 字段 → 运镜类别 (无运镜词返回 ""); 首词命中优先。"""
    for _w, _k in _CAM_MOVE_KINDS:
        if _w in (camera or ""):
            return _k
    return ""


def _cam_patch_prompt(prompt: str, kind: str, speed: str = "",
                      amp: str = "", v3_family: str = "",
                      v3_dir: str = "") -> str:
    """运镜镜 prompt 三补丁: 军规句→运镜令 + era 禁新内容→画外延续 + I2VA 首行.
    1106 v3 增补 (v3_family 在场才动, v2 零扰动):
    ① 幅/速按导演四元组参数化; ② track/arc 族对症句 (摇族句钉死主体/no orbit
    禁弧); ③ 书律豁免句 + law wins 尾句改写; ④ track 族 AMBIENT in place 松绑。
    v3_family 来自 direct.CAM_EXEC 单源表 (字符串判型已收口)。"""
    if _CAM_BAN not in prompt:
        raise ValueError("cam_move: 军规句未命中 (h3.py 文案漂移, 现场复核)")
    if v3_family == "track":
        prompt = prompt.replace(_CAM_BAN, _cam_track_sentence(v3_dir, speed, amp))
    elif v3_family == "arc":
        prompt = prompt.replace(_CAM_BAN, _cam_arc_sentence(speed, amp))
    else:
        prompt = prompt.replace(_CAM_BAN, _cam_permit_sentence(kind, speed, amp))
    if _CAM_ERA_OLD in prompt:
        prompt = prompt.replace(_CAM_ERA_OLD, _CAM_ERA_NEW)
    if v3_family:
        # v3 镜: 书律相机豁免 + law wins 改写 (二次实锤: 豁免句与 law wins 并存
        # 模型选保守侧) + track 族 AMBIENT 钉子松绑
        prompt = _CAM_LAW_WAIVER + prompt
        if _CAM_LAW_WINS_OLD in prompt:
            prompt = prompt.replace(_CAM_LAW_WINS_OLD, _CAM_LAW_WINS_NEW)
        if v3_family == "track" and _AMBIENT_IN_PLACE_OLD in prompt:
            prompt = prompt.replace(_AMBIENT_IN_PLACE_OLD, _AMBIENT_IN_PLACE_NEW)
    return _CAM_I2VA + prompt


def _cam_strip_locked(desc: str) -> str:
    """剥 opening_desc 尾部 locked-off camera (与运镜令直接冲突)。"""
    out = re.sub(r",?\s*locked-off camera\.?", "", desc).rstrip()
    return out + "." if out and not out.endswith((".", "!", "?")) else out


def _cam_pre_crop_608(src: Path, sid: str) -> Path:
    """16:9 族底图中心裁 1024:608 纵横比 (防 24 帧抖); 其他比例原样返回。"""
    from PIL import Image as _Img
    with _Img.open(src) as _im:
        w, h = _im.size
    if abs(w / h - 1024 / 608) < 0.02:
        return src
    if abs(w / h - 16 / 9) >= 0.02:
        return src
    nw = int(round(h * 1024 / 608))
    x0 = (w - nw) // 2
    out = Path(".tmp/cam608") / f"{sid}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    _Img.open(src).convert("RGB").crop((x0, 0, x0 + nw, h)).save(out)
    return out


def build_workflow(image_name: str, anim: dict[str, Any], seed: int, prefix: str,
                   book_title: str = "", qc_history: list | None = None,
                   text_event: dict | None = None, in_image_text: list | None = None,
                   thesis: str = "", cam_move: str = "",
                   cam_speed: str = "",
                   cam_amp: str = "", cam_v3_family: str = "",
                   cam_v3_dir: str = "", zh_scene: str = "",
                   cast_names: "tuple[str, ...] | list[str]" = ()) -> dict[str, Any]:
    """H3 I2V 工作流 (API 格式), 节点 ID 对齐最爱视频真相图 (102.4s/10s).

    qc_history (1004 修): 该镜既往机检判决 (乱码/崩坏史) → 重 roll 时注入
    对症禁令锚 (glyph lock 之上的第二道伪字防线 — 判决回流防复发)。"""
    _prompt = build_prompt(anim, book_title, page="k2",  # 1007: H3 与 K2 同风格 (page 隔离)
                           text_event=text_event, in_image_text=in_image_text,  # 1016 修2: 镜级直传
                           thesis=thesis,  # 1017 W3: 弧主旨锚
                           zh_scene=zh_scene,  # 1108 批A-4: 无人物镜两锁收口
                           cast_names=cast_names)  # 1109 令53: v3 cast+背影进判定
    if qc_history:
        _kinds = {str(r.get("kind") or r.get("what") or "") for r in qc_history}
        if any("乱码" in k for k in _kinds):
            _prompt += (
                "\n\nPseudo-text ban (this shot previously generated garbled pseudo-glyphs — "
                "hard rule): the frame must contain NO "
                "writing-like marks: no invented characters, no smeared or broken glyph shapes, "
                "no unreadable script on any sign, board, screen, or surface. Render every "
                "sign/board/book/screen as a blank or purely pictorial surface.")
        if any("崩坏" in k for k in _kinds):
            _prompt += (
                "\n\nCorruption ban (this shot previously produced corrupted frames — hard rule): "
                "keep every frame fully coherent; no black screens, no noise mosaics, no torn or "
                "smeared regions, no melted limbs; hold the exact art style of Picture 1.")
        if any("胡须" in k or "面部" in k for k in _kinds):
            # 1107 s4 实锤 (第5秒人物脸突然长胡须): 面部新生物专项 — AMBIENT_LIFE
            # 的 "adds NOTHING" 压不住面部级 morph, 需点名五官零变化。
            _prompt += "\n\n" + FACE_IDENTITY_BAN
        if any("红旗" in k for k in _kinds):
            _prompt += (
                "\n\nObject ban (this video previously added objects that do not exist in the first frame — hard rule): "
                "rooftops, buildings, windows and skylines contain NO flags, NO banners, NO red "
                "streamers or pennants of any kind; they stay exactly as in Picture 1. "
                "Character clothing colors are not flags and stay as Picture 1.")
        if any("衣色" in k or "漂移" in k for k in _kinds):
            _prompt += (
                "\n\nCostume color lock (this video previously recolored the protagonist's "
                "clothes — hard rule): every character's outfit color stays pixel-faithful to "
                "Picture 1 for every frame; no recoloring, no hue shift, no redesign.")
    if cam_move:  # B-CAM1: 运镜镜 prompt 三补丁 (军规/era/I2VA)
        _prompt = _cam_patch_prompt(_prompt, cam_move, cam_speed, cam_amp,
                                    cam_v3_family, cam_v3_dir)
    # 1107 批2: v3 运镜句已由 ⑥ 拼合嵌进 beats 事件行 (stamp.render_fields 融合行,
    # 官方嵌动作流形态) — 旧 instruction 顶孤立前置句 (官方证伪形态) 退役。
    return {
        "129": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "minimax_it2v\\minimax_h3_fl2va_pruned_int8_convrot.safetensors",
            "weight_dtype": "default"}},
        "348": {"class_type": "ModelAttentionBackend", "inputs": {
            "attention": "comfy kitchen attention", "model": ["129", 0]}},
        "244": {"class_type": "MiniMaxLowVRAMAttention", "inputs": {
            "head_chunks": 10, "model": ["348", 0]}},
        "243": {"class_type": "MiniMaxChunkFeedForward", "inputs": {
            "chunks": 2, "seq_threshold": 4096, "model": ["244", 0]}},
        "341": {"class_type": "Power Lora Loader (rgthree)", "inputs": {
            "PowerLoraLoaderHeaderWidget": {"type": "PowerLoraLoaderHeaderWidget"},
            "lora_1": {"on": False, "lora": "H3\\minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", "strength": 1},
            "lora_2": {"on": False, "lora": "H3\\NaughtyTimes_pruned_r128_v2.safetensors", "strength": 0.8},
            "lora_3": {"on": True, "lora": "H3\\minimax_h3_turbo_v4_step600_ema_pruned_comfyui.safetensors", "strength": 1},
            "lora_4": {"on": False, "lora": "H3\\MiniMax H3  AI Girl Fictional Women Series30.safetensors", "strength": 1},
            "lora_5": {"on": False, "lora": "H3\\H3_Motion_Booster.safetensors", "strength": 0.2},
            "lora_6": {"on": False, "lora": "H3\\HMNSFW_AIO_V2.safetensors", "strength": 0.3},
            "lora_7": {"on": False, "lora": "H3\\VBVR_H3_attn_only.safetensors", "strength": 0.5},
            "➕ Add Lora": "", "model": ["243", 0]}},
        "130": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "minimax\\qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
            "type": "minimax", "device": "default"}},
        "121": {"class_type": "VAELoader", "inputs": {
            "vae_name": "minimax\\minimax_h3_video_vae_fp16.safetensors"}},
        "122": {"class_type": "VAELoader", "inputs": {
            "vae_name": "minimax\\minimax_h3_audio_vae_fp32.safetensors"}},
        "114": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "136": {"class_type": "LayerUtility: ImageScaleByAspectRatio V2", "inputs": {
            "aspect_ratio": "original", "proportional_width": 1, "proportional_height": 1,
            "fit": "crop", "method": "lanczos", "round_to_multiple": "32",
            "scale_to_side": "longest", "scale_to_length": 1024,
            "background_color": "#000000", "image": ["114", 0]}},
        "187": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": _prompt}},
        "135": {"class_type": "PrimitiveFloat", "inputs": {"value": float(anim["duration_s"])}},
        "134": {"class_type": "ComfyMathExpression", "inputs": {
            "expression": "max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17",
            "values.a": ["135", 0]}},
        "133": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {
            "clip": ["130", 0], "vae": ["121", 0], "prompt": ["187", 0],
            "first_frame": ["136", 0], "width": ["136", 3], "height": ["136", 4],
            "length": ["134", 1]}},
        "128": {"class_type": "BasicGuider", "inputs": {
            "model": ["341", 0], "conditioning": ["133", 0]}},
        "131": {"class_type": "RandomNoise", "inputs": {
            "noise_seed": seed, "control_after_generate": "fixed"}},
        "221": {"class_type": "MiniMaxH3TurboSampler", "inputs": {}},
        # 1016 修 (s17 中段漂移+抖动实锤): v4-600 turbo 官方步档 4-8, 低步+大动态
        # 产拖影/鬼影 (Larryvrh README: "Using 6-8 steps largely removes it") —
        # 旧 7 条目手写表实为 6 步, 机械臂高速旋转镜中段漂移+高频抖动实锤。
        # 换 BasicScheduler simple 8 步 (官方推荐档), 时长 +~30%/镜。
        "361": {"class_type": "BasicScheduler", "inputs": {
            "model": ["341", 0], "scheduler": "simple", "steps": 8,
            "denoise": 1.0}},  # 本机 ComfyUI 必填 (漏参 HTTP 400 实锤)
        "127": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["131", 0], "guider": ["128", 0], "sampler": ["221", 0],
            "sigmas": ["361", 0], "latent_image": ["133", 1]}},
        "124": {"class_type": "VAEDecode", "inputs": {"samples": ["127", 0], "vae": ["121", 0]}},
        "138": {"class_type": "VHS_VideoCombine", "inputs": {
            "images": ["124", 0], "frame_rate": 24, "loop_count": 0,
            "filename_prefix": prefix, "format": "video/h264-mp4", "pix_fmt": "yuv420p",
            "crf": 19, "save_metadata": True, "trim_to_audio": False,
            "pingpong": False, "save_output": True}},
    }


def run_shot(shot: dict[str, Any], doc: dict[str, Any]) -> Path:
    """跑单镜 H3: 上传 K2 图 → I2V → mp4 move 到 anim/{shot_id}.mp4, 状态 → anim_done.

    0916 生成时长=语音长度铁律 (用户实锤: 旧 beats 出长片 → 装配截前段 →
    尾部文字/视觉事件陪葬 + 白烧 GPU): 开跑前强制 beats=槽 (漂移自动拉齐).
    1007 用户令(首帧压不住): shot.skip_first_frame=True 时跳 K2 图锚定,
    H3 纯 t2v 从 motion 描述自由生成 — 适用于 opening_desc 与 K2 图严重
    失配的镜 (s24 金球 vs 书籍实锤)。"""
    import time as _t
    _t0 = _t.monotonic()
    base_dir = shots_mod.ep_dir(doc["book_title"], doc["ep"])
    _span = float(shot["t_end"]) - float(shot["t_start"])
    _anim = shot.get("anim") or {}
    if isinstance(_anim, dict) and _span > 0 and abs(
            float(_anim.get("duration_s") or 0) - _span) > 0.05:
        shots_mod.stretch_beats(shot, min(round(_span, 2), 10.0))
        logger.warning("[h3] %s beats 漂移已拉齐到槽 %.2fs (生成时长=语音长度)",
                       shot["shot_id"], min(round(_span, 2), 10.0))
    dest = base_dir / "anim" / f"{shot['shot_id']}.mp4"
    prefix = f"video/anim/{shots_mod._safe(doc['book_title'])}/ep{doc['ep']}/{shot['shot_id']}"
    _cmove = cam_move_kind(str(shot.get("camera") or ""))
    from .k2 import _v3_person_extras   # 1109 令53: v3 cast+背影 (v2 doc → ())
    _extras = _v3_person_extras(doc)
    _h3_anim = shot["anim"]
    if _cmove:  # B-CAM1 运镜镜: anim 浅拷贝 (剥 locked-off camera, 不落盘)
        _h3_anim = dict(_h3_anim)
        _h3_anim["opening_desc"] = _cam_strip_locked(
            str(_h3_anim.get("opening_desc") or ""))
        logger.info("[h3] %s 运镜镜 (%s): 608 画布 + prompt 三补丁",
                    shot["shot_id"], _cmove)

    if shot.get("skip_first_frame"):
        # t2v 模式: 生成中性灰底图代替 K2 图 — i2v 管线兼容, H3 从 prompt 自由生成
        from PIL import Image as _PILImage
        _placeholder = base_dir / "img" / f"{shot['shot_id']}_t2v_anchor.png"
        if not _placeholder.exists():
            _PILImage.new("RGB", (1280, 720), (64, 64, 72)).save(_placeholder)
        image_name = comfy.upload_image(_placeholder)
        logger.info("[h3] %s 跳首帧锚定 (中性底图, H3 从 prompt 自生成)", shot["shot_id"])
        # 批4 立意摘除 (v3-scoped): v3 镜 (⑥ 投影带 v3_cam_clause 键) 不注
        # Narrative anchor — 立意是设计层资产不进渲染层; v2 镜维持 (补遗 1)
        _thesis = "" if "v3_cam_clause" in shot else arc_thesis(
            doc, str(shot.get("arc_id") or ""))
        wf = build_workflow(image_name, _h3_anim, shot["h3_seed"], prefix,
                             cam_speed=str(shot.get("v3_cam_speed") or ""),
                             cam_amp=str(shot.get("v3_cam_amp") or ""),
                             cam_v3_family=str(shot.get("v3_cam_family") or ""),
                             cam_v3_dir=str(shot.get("v3_cam_dir") or ""),
                            book_title=doc["book_title"],
                            qc_history=(shot.get("qc_rejects") or None),
                            text_event=shot.get("h3_text_event"),
                            in_image_text=shot.get("in_image_text"), thesis=_thesis,
                            cam_move=_cmove,
                            zh_scene=str(shot.get("keyframe_zh") or ""),  # 批A-4
                            cast_names=_extras)  # 1109 令53
    else:
        src_img = base_dir / shot["image_file"]
        if not src_img.exists():
            raise comfy.ComfyRunError(f"首帧图不存在: {src_img}")
        if _cmove:  # B-CAM1: 运镜镜预裁 1024:608 (防 24 帧抖)
            src_img = _cam_pre_crop_608(src_img, shot["shot_id"])
        image_name = comfy.upload_image(src_img)
        # 批4 立意摘除 (v3-scoped): v3 镜 (⑥ 投影带 v3_cam_clause 键) 不注
        # Narrative anchor — 立意是设计层资产不进渲染层; v2 镜维持 (补遗 1)
        _thesis = "" if "v3_cam_clause" in shot else arc_thesis(
            doc, str(shot.get("arc_id") or ""))
        wf = build_workflow(image_name, _h3_anim, shot["h3_seed"], prefix,
                             cam_speed=str(shot.get("v3_cam_speed") or ""),
                             cam_amp=str(shot.get("v3_cam_amp") or ""),
                             cam_v3_family=str(shot.get("v3_cam_family") or ""),
                             cam_v3_dir=str(shot.get("v3_cam_dir") or ""),
                            book_title=doc["book_title"],
                            qc_history=(shot.get("qc_rejects") or None),
                            text_event=shot.get("h3_text_event"),
                            in_image_text=shot.get("in_image_text"), thesis=_thesis,
                            cam_move=_cmove,
                            zh_scene=str(shot.get("keyframe_zh") or ""),  # 批A-4
                            cast_names=_extras)  # 1109 令53
    # 10s 热机 ~102s, 冷机翻倍, 留余量; 0919 实锤: 长镜 (6.9-8.8s) 在低显存节点
    # 帧数放大超线性, 600s 定额连杀 s11/s12/s21 两轮 (ComfyUI 实际都跑完了,
    # 产物躺 output 成孤儿) — 超时按时长伸缩
    # 0920 ep5 s41 实锤: 同尺寸 latent 一次显存布局病爬到 29min (1740s) 后自愈,
    # 后续同尺寸 52s — 爬行是暂态不是固有; 90/s 系数 (1069s) 必杀暂态爬行,
    # 提到 240/s (5.2s 镜 → 1852s) 让一次性爬行能自完成, 少一轮重试孤儿
    _cfg = load()
    # 0926 修: 软超时按时长伸缩 — 硬超时 0920 起 240/s 伸缩, 软超时漏同款; 长镜 (6.5s
    # ≈150+帧) 合法生成即超 180s, 被平额软超时当"卡住"掐了 (ep2 s15/s38 二连败实锤,
    # 3.5min 处 execution_interrupted); 短镜仍守 180s 判卡看门狗 (0921 用户令不弱化)
    comfy.run_workflow(wf, dest=dest, timeout_sec=600 + int(240 * min(_span, 10.0)),
                       label=f"h3 {shot['shot_id']}",
                       soft_timeout_sec=max(_cfg.comfy.soft_timeout_sec,
                                            int(90 * min(_span, 10.0)) + 120),
                       interrupt_grace_sec=_cfg.comfy.interrupt_grace_sec)
    shot["video_file"] = f"anim/{shot['shot_id']}.mp4"
    # 0916 错配溯源: 生成时文案指纹 (归真/重规划改写 narration 后, 旧视频=内容错配
    # — 拆镜父镜继承实锤; 草稿装配对不上指纹即亮灯)
    import hashlib as _h
    shot["gen_narr_sha"] = _h.md5(
        shots_mod.norm_for_match(shot.get("narration") or "").encode("utf-8")).hexdigest()[:10]
    # 1108 用户令 (令51): 视频机检撤除 — 出片直出, ⑧ 页人检 = 唯一检
    shot["attempts"]["h3"] += 1
    shot["error"] = None
    shots_mod.transition(shot, "anim_done")
    _ledger.record(doc["book_title"], doc["ep"], "h3", shot["shot_id"],
                   trigger=str(doc.get("_ledger_trigger") or ""),
                   ms=int((_t.monotonic() - _t0) * 1000))
    return dest


# 1108 用户令 (令51: AI 图检废除): qc_video 视频抽帧机检撤除 — 抽 3 帧 × VLM
# 三查 (崩坏/文字残留/首帧漂移) 每镜烧 token 且精度不如人眼; ⑧ 页人检 = 唯一检。
# (历史: 0927 P1-B 立闸 / 1103 Y3 后置成批 — git 可考)


def _pick_video_station(shot: dict[str, Any]) -> str:
    """路由: 按镜选 r2v 或 h3 (1009 工位矩阵路由表).

    1107 批2 (⑥ 拼合收口): **⑥ 定稿工位执法优先** — v3 镜带 station 字段
    (⑥ 盖章写入 ④ 声明: 运镜镜锁 h3 / 固定镜 auto)。旧态实锤: 运镜镜按画面
    内容路由 (keyframe 含角色名 → 落 r2v) → clause/608 预裁/三补丁全失效,
    ④ station 声明只写不读。v2 镜无此字段 → 启发式原路 (零扰动):
    人物镜 (keyframe 含圣经角色名) → r2v (身份零漂+成片率高+中文稳)
    人形道具镜 (keyframe 含雕塑/人偶/画像) → h3 (r2v会赋活)
    空镜 → h3 (身份无关, h3快)
    """
    from . import r2v
    _st = str(shot.get("station") or "")
    if _st in ("h3", "r2v"):
        return _st          # ⑥ 定稿工位 (auto → 启发式)
    kf = str(shot.get("keyframe_zh") or "")

    # 1024 B-ASSET1: 素材参考镜 → r2v (Object reference 通道; h3 i2v 节点无
    # ref_images 入参)。显式镜级意图优先于道具判死/角色匹配, 置 char_map 读取前
    # (测试无需圣经缓存); 若同时命中人形道具词 → 告警 (r2v 有赋活前科, 人验留意)。
    if (shot.get("asset_ref") or {}).get("image"):
        if any(w in kf for w in ("雕塑", "人偶", "画像", "雕像", "模型人", "镜中影")):
            logger.warning("[h3] %s asset_ref 与人形道具词并存 → 仍走 r2v (赋活风险, 人验留意)",
                           shot.get("shot_id"))
        return "r2v"

    # 人形道具优先判死 → h3
    if any(w in kf for w in ("雕塑", "人偶", "画像", "雕像", "模型人", "镜中影")):
        return "h3"

    # 人物镜: keyframe 命中圣经角色名
    char_map = r2v._char_sheet_map(shot.get("_book_title") or "")
    if any(name in kf for name in char_map):
        return "r2v"

    return "h3"


def run_batch(doc: dict[str, Any], only: set[str] | None = None, retry_failed: bool = False,
              on_shot_done: Any = None, stop_check: Any = None) -> dict[str, int]:
    """批跑 approved 镜 (--retry-failed 连 anim_fail 一起重试, 换 h3_seed).

    on_shot_done/stop_check 同 k2.run_batch (服务层进度 + 协作取消).
    品牌卡镜零 GPU 直通: video_file=定稿品牌卡 mp4, 状态直接 anim_done.
    """
    ok = fail = 0
    pending = sum(
        1 for s in doc["shots"]
        if (only is None or s["shot_id"] in only)
        and (s["status"] == "approved" or (retry_failed and s["status"] == "anim_fail"))
    )
    done = 0
    for shot in doc["shots"]:
        if only is not None and shot["shot_id"] not in only:
            continue
        runnable = shot["status"] == "approved" or (retry_failed and shot["status"] == "anim_fail")
        if not runnable:
            continue
        if stop_check and stop_check():
            logger.info("[h3] 协作取消: 已处理 %d/%d, 停止", done, pending)
            break
        if shot["status"] == "anim_fail":
            shots_mod.audit_reroll(doc, shot, "anim_fail重试")
            shots_mod.retry_anim(shot)
        try:
            if shot.get("brand_card"):
                # 0920 定稿: 品牌卡镜一律零 GPU 直通插定稿资产 (用户令修"品牌卡
                # 被对齐冲掉"死循环). 旧 0916 山脊骨架例外 (骨架注入→逐镜生成) 已废:
                # 槽长差额由草稿端仪式句锚定+首尾定格吸收, 品牌镜不再烧 GPU.
                shot["video_file"] = brand_mod.resolve(doc["book_title"], doc["ep"], "video")
                shot["error"] = None
                shots_mod.transition(shot, "anim_done")
                logger.info("[h3] %s 品牌卡直通 (零 GPU, 插定稿卡)", shot["shot_id"])
            else:
                # 1009 工位路由: 人物镜→r2v(身份零漂), 空镜/道具镜→h3
                from . import r2v as _r2v_mod
                for s in doc["shots"]:
                    s["_book_title"] = doc["book_title"]
                station = _pick_video_station(shot)
                # 1101 U6 事件字出口戳 (1107 ID-138 后仅作工位审计留痕):
                # 金字已无条件覆盖双工位 (r2v 停渲), 此戳不再参与装配判渲
                shot["video_station"] = station
                if station == "r2v":
                    _dest = _r2v_mod.run_shot(shot, doc)
                    logger.info("[r2v] %s done (工位路由→r2v)", shot["shot_id"])
                else:
                    _dest = run_shot(shot, doc)
                    logger.info("[h3] %s done (工位路由→h3)", shot["shot_id"])
                # 1006 用户令(爬行根治): 镜间释放显存 — H3 模型栈 ~46GB/49GB,
                # 连跑 2-3 镜后碎片化 → 换页爬行(70s/步 vs 正常10s/步);
                # 镜间 /free 清干净再重载(~60s), 每镜总时 ~3min vs 爬行 ~12min = 4x 提速
                from . import comfy as _comfy_mod
                _comfy_mod.free_memory()
                logger.info("[h3] %s 镜间显存已清 (防碎片爬行)", shot["shot_id"])
            ok += 1
        except Exception as exc:  # noqa: BLE001 — 单镜失败不断批, 降级=静态图已在位
            fail += 1
            shot["error"] = f"h3: {exc}"[:500]
            shots_mod.transition(shot, "anim_fail")
            logger.error("[h3] %s 失败(降级用静态图): %s", shot["shot_id"], exc)
        shots_mod.save(doc)
        done += 1
        if on_shot_done:
            try:
                on_shot_done(shot["shot_id"], done, pending)
            except Exception:
                logger.warning("[h3] 进度回调异常", exc_info=True)
    return {"ok": ok, "fail": fail}
