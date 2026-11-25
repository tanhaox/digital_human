# -*- coding: utf-8 -*-
"""k2_lang — K2 产线纯英化 (1017 W7, 用户令).

语言架构定案: K2 生图 = 纯英文正/负提示词 (零中文, 含花字禁入); 二段式
第二段 (face_fix/erase/text_pass 图编辑) 可中文; H3 = 中文正 + 英文负。

本模块: ZH→EN 翻译层 (LLM 一次, 镜级缓存 image_prompt_en + 源串 sha 失效),
K2 组装层消费 EN 缓存 — 单一插入点, 圣经/风格卡/器层中文事实源不动
(单一源字段保持中文主权, 英文是渲染投影)。"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_SYS = """You are a prompt translator for an image-generation pipeline. Translate
the Chinese scene description into ONE fluent English prompt segment. Rules:
1. Keep every visual element, position, lighting and mood — nothing added, nothing lost.
2. OMIT any text/writing/glyph/lettering instructions entirely (this pipeline draws no
   text; if the source mentions text on signs/labels, translate it as a blank surface).
3. No style words, no quality words, no camera jargon beyond what the source says.
4. Respond in json: {"en": "<English translation>"} — the en value is plain text,
   no quotes inside, no explanation. (json key fixed as "en")
5. A character name beginning with 观众替身 is ONE stand-in person acting for the
   viewer (not a crowd): render it as "the ... stand-in" and never use the words
   audience / viewers / crowd for it."""

_BOOK_HEAD: dict[str, tuple[str, str]] = {}   # book → (style_head_sha, en)
_BOOK_HEAD_EMPTY: dict[str, tuple[str, str]] = {}  # book → (empty_head_sha, en) 1108 批A-3
_BOOK_TAIL: dict[str, tuple[str, str]] = {}   # book → (style_tail_sha, en)
_ARC_THESIS: dict[tuple[str, str], str] = {}  # (book, thesis_sha) → en
_BOOK_POLICY: dict[str, tuple[float, str]] = {}  # book → (bible_mtime, policy_en)
_STANDIN_EN: dict[str, str] = {}  # zh_look sha → en (替身 look 英译, 零身份镜 EN 路兜底)
_LOOK_EN: dict[tuple[str, str], tuple[str, str]] = {}  # (name_sha, look_sha) → (name_en, look_en)

# ── 1125 书级 EN 串落盘缓存 (用户令) ───────────────────────────────────
# 此前只有上面这些进程内 dict: 后端每次重启都让 LLM 把 look 锚/风格头尾/纪律/弧隐喻
# 重译一遍 (≈15 次调用), 措辞每次不同 — 同粒种子跨重启不是同一张图, 跨重启的提示词
# A/B 也因此全废 (1125 实锤: 同一替身锚名一次 "Audience Stand-in Male" 一次 "Male
# Audience Stand-in")。dict 退为热层, 冷层 = 每书一个 JSON (与圣经缓存同目录;
# look/替身 look 只取决于文本, 进通用文件)。键 = sha(中文源): 源文一改自动失译重翻。
# _CACHE_VER = 翻译提示词版本盐 — 改 _SYS 或 char_look_en 的提示词法必须升盐,
# 否则旧措辞一直命中 (定妆照指纹版本盐同纪律)。只落成功的译文: 失败兜底 (退中文/
# 占位) 不进缓存, 下次再试。多进程同写 = 后写覆盖, 丢的条目下次重译, 无害。
_CACHE_VER = 2
_DISK: dict[str, dict[str, Any]] = {}      # book("" = 通用) → {key: en | [name_en, look_en]}
_DISK_LOCK = threading.RLock()


def _disk_path(book_title: str) -> Path:
    from .shots import _safe, anim_output_root
    name = _safe(book_title) if book_title else "通用"
    return anim_output_root() / "_资产" / f"k2_en_{name}.json"


def _disk_all(book_title: str) -> dict[str, Any]:
    """冷层读入 (每文件每进程一次; 无文件/坏 JSON/版本不符 = 空, fail-open 回纯热层)。"""
    with _DISK_LOCK:
        if book_title not in _DISK:
            data: dict[str, Any] = {}
            try:
                raw = json.loads(_disk_path(book_title).read_text(encoding="utf-8"))
                if (isinstance(raw, dict) and raw.get("v") == _CACHE_VER
                        and isinstance(raw.get("en"), dict)):
                    data = dict(raw["en"])
            except Exception:  # noqa: BLE001 — 读不了 = 空, 不挡出图
                data = {}
            _DISK[book_title] = data
        return _DISK[book_title]


def _disk_get(book_title: str, key: str) -> Any:
    return _disk_all(book_title).get(key)


def _disk_put(book_title: str, key: str, val: Any) -> None:
    with _DISK_LOCK:
        data = _disk_all(book_title)
        data[key] = val
        try:
            p = _disk_path(book_title)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(json.dumps({"v": _CACHE_VER, "en": data}, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001 — 落盘失败不影响出图 (热层已在)
            logger.warning("[k2-en] 落盘缓存写失败 (忽略): %s", book_title or "通用")


def standin_look_en(zh_look: str) -> str:
    """观众替身 look 英译 (1026: fallback 镜 keyframe_en 模板零身份 → 随机人群;
    EN 路不跑 zh 注入, 需英译前置。sha 进程缓存, fail-open 退中文原串)。"""
    if not zh_look:
        return ""
    sha = _sha(zh_look)
    hit = _STANDIN_EN.get(sha)
    if hit:
        return hit
    cached = _disk_get("", f"standin:{sha}")
    if isinstance(cached, str) and len(cached) >= 8:
        _STANDIN_EN[sha] = cached
        return cached
    try:
        en = _chat(zh_look)
        if len(en) < 8:
            raise ValueError("empty")
    except Exception:  # noqa: BLE001 — 翻译失败退中文 (名词串混排仍有效)
        return zh_look
    _STANDIN_EN[sha] = en
    _persist("", f"standin:{sha}", en)
    return en


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")   # 译文里还有汉字 = 没译成


def _persist(book_title: str, key: str, *texts: str) -> None:
    """只把译成了的串落盘 (兜底回显的中文不进冷层 — 进了就一次失败永久命中)。"""
    if all(t and not _CJK_RE.search(t) for t in texts):
        _disk_put(book_title, key, texts[0] if len(texts) == 1 else list(texts))


def _sha(s: str) -> str:
    return hashlib.md5(str(s).encode("utf-8")).hexdigest()[:10]


def char_look_en(name: str, zh_look: str) -> tuple[str, str]:
    """圣经角色 look 英译 (1108 批A: K2 EN 路 look 前置用 — v3 writer keyframe_en
    实测零外观词, EN 路"look 已内联"假设断裂 = K2 图层面部漂移根因 s6 胡茬实锤)。

    返回 (name_en, look_en); sha 缓存 per 角色 (改一卡只重翻一卡);
    fail-open 退 (中文名, 中文 look) — 混排仍比零注入强。"""
    if not name or not zh_look:
        return (name, zh_look)
    key = (_sha(name), _sha(zh_look))
    hit = _LOOK_EN.get(key)
    if hit:
        return hit
    cached = _disk_get("", f"look:{key[0]}:{key[1]}")
    if (isinstance(cached, list) and len(cached) == 2
            and all(isinstance(x, str) and x for x in cached)):
        _LOOK_EN[key] = (cached[0], cached[1])
        return _LOOK_EN[key]
    try:
        from .llm import chat_json
        from .config import load as _anim_load
        out = chat_json(
            _anim_load().llm, _SYS,
            "Translate for an image-generation prompt. Output JSON "
            '{"name_en": "<pinyin or standard English name>", '
            '"look_en": "<the look description in English, keep ALL visual '
            'details including hair, glasses presence, clean-shaven face, '
            'outfit colors>"}. A name beginning with 观众替身 is ONE stand-in '
            'person acting for the viewer: render it as "... stand-in" and never '
            'use the words audience / viewers / crowd for it. Input:\n'
            f"Name: {name}\nLook: {zh_look}")
        ne = str(out.get("name_en") or "").strip() or name
        le = str(out.get("look_en") or "").strip() or zh_look
    except Exception:  # noqa: BLE001 — 翻译失败退中文 (名词串混排仍有效)
        return (name, zh_look)
    # 1125 出口归一 (LLM 译名不稳: 同集替身锚名时有时无 audience) — 前置锚是主体权重
    # 最高的位置, "Audience Stand-in" 在这里 = 点名画观众 (k2.drop_audience 同尺)
    from .k2 import drop_audience
    ne = drop_audience(ne)
    _LOOK_EN[key] = (ne, le)
    _persist("", f"look:{key[0]}:{key[1]}", ne, le)
    return (ne, le)


def _chat(user: str) -> str:
    from .config import load as _anim_load
    from .llm import chat_json
    out = chat_json(_anim_load().llm, _SYS,
                    f"Translate to English:\n{user}")
    # chat_json 强制 JSON — 约定 {"en": "..."}; 兜底拼回
    if isinstance(out, dict):
        return str(out.get("en") or " ".join(str(v) for v in out.values() if v)).strip()
    return str(out).strip()


def ensure_en_prompt(shot: dict[str, Any], zh_scene: str) -> str:
    """镜级 EN 提示词缓存 (image_prompt_en, 源串 sha 失效; LLM fail-open 退中文原串).

    1103 Y2 (用户令: 规划原生英文, 翻译层只做残镜兜底): keyframe_en 非空 →
    _scene_eff 走 EN 路, 入参已是英文 — 直存缓存零 LLM。旧实现把英文串再过一遍
    "翻译" (ep2 s09 实锤: 出入仅个别冠词, 纯英→英 round-trip: 烧配额+拖 GPU 间隙
    +重述漂移风险, s37/s39 的"翻译失败"也是它自造)。"""
    sha = _sha(zh_scene)
    cached = shot.get("image_prompt_en")
    if isinstance(cached, dict) and cached.get("sha") == sha and cached.get("en"):
        return str(cached["en"])
    if str(shot.get("keyframe_en") or "").strip():
        shot["image_prompt_en"] = {"sha": sha, "en": zh_scene, "native": True}
        logger.info("[k2-en] %s native ✓ 规划英文直用 (%d chars)",
                    shot.get("shot_id"), len(zh_scene))
        return zh_scene
    try:
        en = _chat(zh_scene)
        if not en or len(en) < 20:
            raise ValueError(f"translation too short: {len(en)}")
    except Exception as exc:  # noqa: BLE001 — 翻译失败退中文 (fail-open, 记日志)
        logger.warning("[k2-en] %s 翻译失败 (退中文原串): %s",
                       shot.get("shot_id"), str(exc)[:80])
        return zh_scene
    shot["image_prompt_en"] = {"sha": sha, "en": en}
    logger.info("[k2-en] %s ✓ %d chars", shot.get("shot_id"), len(en))
    return en


# ── 1103 Y1 批前预翻译 (用户令: 批量压上, GPU 零等待 — 出一张停一下再 llm 的
# 串行排布废除; 每次调用带一小批, 坏的走单发补一次) ─────────────────────
_BATCH_SYS = (
    "你是图像提示词批量翻译器。输入 {\"items\":[{\"id\":\"镜号\",\"zh\":\"中文提示词\"}]}, "
    "输出严格 JSON {\"t\":[{\"id\":\"镜号\",\"en\":\"完整英译\"}]} — 每条都要完整翻译, "
    "不省略不截断不加注释, 风格词/镜头语言/人物 look 原样保留。"
)


def translate_batch(items: list[tuple[dict, str]], group: int = 5) -> dict:
    """批翻译未缓存镜 [(shot, zh_source)] → 写 image_prompt_en 缓存。

    每组一次 LLM 调用 (group 镜/调); 组内漏译/组失败的单发补一次
    (ensure_en_prompt 单条通道); 单发也坏 → 留空, 渲染循环内退中文兜底 (现状行为)。"""
    import json as _json
    from .config import load as _anim_load
    ok = 0
    retry: list[tuple[dict, str]] = []
    for i in range(0, len(items), group):
        chunk = items[i:i + group]
        got: dict[str, str] = {}
        try:
            from .llm import chat_json
            raw = chat_json(_anim_load().llm, _BATCH_SYS,
                            _json.dumps({"items": [{"id": s["shot_id"], "zh": zh}
                                                   for s, zh in chunk]}, ensure_ascii=False))
            got = {str(t.get("id")): str(t.get("en") or "")
                   for t in ((raw or {}).get("t") or [])}
        except Exception as exc:  # noqa: BLE001 — 组失败进单发补
            logger.warning("[k2-en] 批翻译组失败 (%s 组%d镜): %s",
                           chunk[0][0].get("shot_id"), len(chunk), str(exc)[:80])
        for s, zh in chunk:
            en = got.get(s["shot_id"], "")
            if en and len(en) >= 20:
                s["image_prompt_en"] = {"sha": _sha(zh), "en": en}
                ok += 1
            else:
                retry.append((s, zh))
    fail = 0
    rescued = 0
    for s, zh in retry:  # 坏的单发补一次 (有需要的才走一次)
        before = s.get("image_prompt_en")
        ensure_en_prompt(s, zh)
        after = s.get("image_prompt_en")
        if after and after != before:
            rescued += 1
        else:
            fail += 1
    ok += rescued
    logger.info("[k2-en] 预翻译批: ✓%d (批%d+单发补%d) / 退中文%d (共%d)",
                ok, ok - rescued, rescued, fail, len(items))
    return {"pending": len(items), "ok": ok, "fail": fail}


def style_head_en(book_title: str) -> str:
    """风格头 EN 投影 (进程缓存 + sha 失效; 圣经/风格卡中文主权不动)."""
    from .config import resolve_style
    head = str(resolve_style(book_title).get("style_prompt_head") or "")
    if not head:
        return ""
    sha = _sha(head)
    hit = _BOOK_HEAD.get(book_title)
    if hit and hit[0] == sha:
        return hit[1]
    cached = _disk_get(book_title, f"head:{sha}")
    if isinstance(cached, str) and len(cached) >= 10:
        _BOOK_HEAD[book_title] = (sha, cached)
        return cached
    try:
        en = _chat(head)
        if len(en) < 10:
            raise ValueError("empty")
    except Exception:  # noqa: BLE001
        return head
    _BOOK_HEAD[book_title] = (sha, en)
    _persist(book_title, f"head:{sha}", en)
    return en


def style_head_empty_en(book_title: str) -> str:
    """空镜变体风格头 EN 投影 (1108 批A-3; 镜像 style_head_en, 进程缓存+sha 失效)."""
    from .config import resolve_style
    head = str(resolve_style(book_title).get("style_prompt_head_empty") or "")
    if not head:
        return ""
    sha = _sha(head)
    hit = _BOOK_HEAD_EMPTY.get(book_title)
    if hit and hit[0] == sha:
        return hit[1]
    cached = _disk_get(book_title, f"head_empty:{sha}")
    if isinstance(cached, str) and len(cached) >= 10:
        _BOOK_HEAD_EMPTY[book_title] = (sha, cached)
        return cached
    try:
        en = _chat(head)
        if len(en) < 10:
            raise ValueError("empty")
    except Exception:  # noqa: BLE001
        return head
    _BOOK_HEAD_EMPTY[book_title] = (sha, en)
    _persist(book_title, f"head_empty:{sha}", en)
    return en


def style_tail_en(book_title: str) -> str:
    """风格尾 EN 投影 (进程缓存 + sha 失效)。"""
    from .config import resolve_style
    tail = str(resolve_style(book_title).get("style_prompt_tail") or "")
    if not tail:
        return ""
    sha = _sha(tail)
    hit = _BOOK_TAIL.get(book_title)
    if hit and hit[0] == sha:
        return hit[1]
    cached = _disk_get(book_title, f"tail:{sha}")
    if isinstance(cached, str) and len(cached) >= 5:
        _BOOK_TAIL[book_title] = (sha, cached)
        return cached
    try:
        en = _chat(tail)
        if len(en) < 5:
            raise ValueError("empty")
    except Exception:  # noqa: BLE001
        return tail
    _BOOK_TAIL[book_title] = (sha, en)
    _persist(book_title, f"tail:{sha}", en)
    return en


def thesis_en(book_title: str, thesis: str) -> str:
    """弧主旨 EN 投影 (sha 缓存; 空串直通)。"""
    if not thesis:
        return ""
    key = (book_title, _sha(thesis))
    if key in _ARC_THESIS:
        return _ARC_THESIS[key]
    cached = _disk_get(book_title, f"thesis:{key[1]}")
    if isinstance(cached, str) and cached:
        _ARC_THESIS[key] = cached
        return cached
    try:
        en = _chat(thesis)
    except Exception:  # noqa: BLE001 — 翻译失败退英文占位 (不引中文进 K2)
        return "the scene serves the episode thesis"
    _ARC_THESIS[key] = en
    _persist(book_title, f"thesis:{key[1]}", en)
    return en


def character_policy_en(book_title: str) -> str:
    """圣经角色纪律 EN 投影 (mtime 守卫, 同 h3.character_policy 的英文化)."""
    from .h3 import character_policy, strip_cast_density
    # 1125: 出场密度句 (规划层选角方针) 不进 K2 — 与 h3/r2v 同一类剥除
    zh = strip_cast_density(character_policy(book_title))
    if not zh:
        return ""
    try:
        from .director2 import _bible_cache_path
        mt = _bible_cache_path(book_title).stat().st_mtime
    except Exception:  # noqa: BLE001
        mt = 0.0
    hit = _BOOK_POLICY.get(book_title)
    if hit and hit[0] == mt:
        return hit[1]
    psha = _sha(zh)
    cached = _disk_get(book_title, f"policy:{psha}")
    if isinstance(cached, str) and cached:
        _BOOK_POLICY[book_title] = (mt, cached)
        return cached
    try:
        en = _chat(zh)
    except Exception:  # noqa: BLE001
        return ""
    _BOOK_POLICY[book_title] = (mt, en)
    _persist(book_title, f"policy:{psha}", en)
    return en


# ── K2 军规常量 EN 版 (与中文版语义逐条对齐; 中文版保留给 H3/编辑 pass) ──
SKIN_HAIR_LAW_EN = (
    ". Character skin is solid matte cartoon skin (opaque, no mirror highlights); "
    "hair is styled in large defined sections with sharp tapered tips, a clean "
    "windswept direction and crisp edges, a few flyaway strands, matte finish "
    "(no dreadlocks, no braids or beaded hair strands, no smooth plastic shell, "
    "no mirror highlights, no soft fluffy velvet fuzz-ball, no solid sculpted "
    "helmet, no mushy detail-less hair)")
FACE_LAW_EN = (
    ". Every character's facial features are complete and clear: distinct eyes, "
    "nose and mouth with a readable expression (never blank, featureless, missing "
    "mouth or eyes); the face is turned toward the camera (frontal or three-quarter "
    "view — never a pure back view or back silhouette); the full figure stays in "
    "frame with the head uncropped")
# 1109 双老谭根修 (ep7 s11/s13/s23/s26/s27/s28/s31 实锤): FACE_LAW 的"正面+全身+
# 头顶不裁"与 ③ 局部在场语法 (袖口探入/背影贴塔/塔尖小点) 正面冲突, 模型两边都
# 画 = 同角色双入境。形态律按在场形态替换 FACE_LAW (正向指定, 1024 铁律)。
PRESENCE_LAW_EN = {
    "partial": (
        ". Presence form (mandatory): every character appears in the frame "
        "exactly once, rendered exactly as described — a character described "
        "only by a body part (forearm, cuff, fingertips, hands) appears only "
        "as that described part entering the frame; the rest of the frame "
        "keeps to the described environment and props"),
    "back": (
        ". Presence form (mandatory): figures described as seen from behind "
        "are painted from behind, with identity carried by the outfit and "
        "silhouette exactly as defined; every character appears in the frame "
        "exactly once"),
    "distant": (
        ". Presence form (mandatory): the distant figure is painted exactly "
        "once at the described small scale, with identity carried by the "
        "defined outfit colors; the rest of the frame keeps to the described "
        "landscape"),
}
# look 锚句尾的形态限定 (1109 同因: 全身 look 锚「表情沉稳自信」vs 只写袖口 →
# 锚的全身人 + 句的局部人 = 双入境; 限定后锚只管服装身份不管在场形态)
PRESENCE_ANCHOR_EN = {
    "partial": "; presence: this character appears only as the described body parts",
    "back": "; presence: this character is seen from behind, face not shown",
    "distant": "; presence: this character is a small distant figure",
}
# 1109 演员列表感知: 人物镜选角律 — 演员来自 prompt 已锚定的圣经卡
# (防画面句未描写的背景自由造人, ep7 s11 背景小人影实锤)
CASTING_LAW_EN = (
    ". Casting: the frame contains no people beyond the characters described "
    "in the scene — everyone in frame is one of the anchored bible cast above")
PROTECT_TAIL_EN = (
    ". The image contains no text, no numbers, no logos; screens show only clean "
    "blank graphic areas; signs and plaques are blank. Buildings, objects and "
    "clothing are everyday civilian styles")
COMPOSITION_BOOST_EN = (
    ". The frame shows a complete environmental space; the subject occupies a "
    "fitting proportion; the background extends into the distance; foreground, "
    "midground and background layers are clearly separated; light comes from deep "
    "in the scene; the overall composition is open and expansive")
CHAR_POLICY_PREFIX_EN = "Character law (book bible, mandatory): "
