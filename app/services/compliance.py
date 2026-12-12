# -*- coding: utf-8 -*-
"""全系统统一禁用词/限流词服务 (2026-08-22) — 拆书/新闻线/未来衍生系统共用.

唯一事实源: config/compliance_common.json (categories: 绝对化/医疗/迷信/金融/引流/承诺).
入口:
- load_common_rules()       读词库
- build_redline_prompt()    组装成生成提示词注入块 (源头规避, LLM 生成时就避开)
- check_text(text)          检测文本命中违禁词 (生成后检查兜底)

用法示例:
- 拆书: orchestrator.GateB / facing-units prompt 注入 build_redline_prompt()
- 新闻线: articles.rewrite 加载模板后注入
- 未来系统: 直接 import compliance 服务, 禁止词功能自动赋能
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

_COMMON_PATH = Path(__file__).resolve().parents[2] / "config" / "compliance_common.json"
_VISUAL_PATH = Path(__file__).resolve().parents[2] / "config" / "compliance_visual.json"
_LISTEN_PATH = Path(__file__).resolve().parents[2] / "config" / "listen_terms.json"

_cache: dict | None = None
_visual_cache: list[str] | None = None
_subs_cache: dict[str, str] | None = None
_listen_cache: dict | None = None


def load_listen_terms() -> dict:
    """读 config/listen_terms.json (带缓存, fail-open 空表).

    1019 用户令 (抖音精选纯听用户): terms=机械替换表, rewrite_only=仅报警表。
    """
    global _listen_cache
    if _listen_cache is None:
        try:
            _listen_cache = json.loads(_LISTEN_PATH.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("[compliance] 听感术语表加载失败: %s", exc)
            _listen_cache = {}
    return _listen_cache


def listen_substitute(text: str) -> tuple[str, list[str]]:
    """纯听听感术语出口闸 (1019): 高置信术语机械替换 — 与限流词主闸同位双闸.

    只替 terms 表 (无语境歧义); rewrite_only 表不替 (语境改写交给宪法源头+校验报警)。
    返回 (替换后文本, 命中词表); 上游凭命中表记日志, 不阻断。
    """
    if not text:
        return text, []
    terms = load_listen_terms().get("terms") or {}
    if not terms:
        return text, []
    hits = [w for w in terms if w in text]
    if not hits:
        return text, []
    out = text
    for w in sorted(hits, key=len, reverse=True):
        out = out.replace(w, terms[w])
    return out, hits


_JARGON_SUBS: tuple[tuple[str, str], ...] = (
    # 1019 B2: 注入层术语被模型回写进台词 (ep7 "下集预告/微行动"、ep3 "闲话层说一句"
    # 双实锤) — 确定性改写为观众话; 检查端 (creation_common._jargon_re) 仍是残留兜底
    ("闲话层说一句：", ""),
    ("闲话层说一句:", ""),
    ("闲话层", "插一句"),
    ("微行动：", "马上能做的一步："),
    ("微行动:", "马上能做的一步："),
    ("微行动", "小事一件"),
    ("下集预告：", "下一集，"),
    ("下集预告:", "下一集，"),
    # 1126: 受众两层规则的用语漏进台词 (ep3 新稿「本质同构」/ ep2 现稿「保护焦虑同构」实锤)
    ("本质同构", "是一回事"),
    ("机制同构", "是一个道理"),
)


def jargon_substitute(text: str) -> tuple[str, list[str]]:
    """管线黑话出口闸 (1019 B2): 只报不修的补位 — 卫生 pass 在 CTA/幽默之前跑,
    后注入的黑话它够不着; 本闸同位限流/听感闸, 终稿快照前执法。"""
    if not text:
        return text, []
    hits = [bad for bad, _ in _JARGON_SUBS if bad in text]
    if not hits:
        return text, []
    out = text
    for bad, good in _JARGON_SUBS:
        out = out.replace(bad, good)
    return out, hits


def series_noun_substitute(text: str, series_word: str | None) -> tuple[str, int]:
    """非钦定系列名词出口闸 (1019 B2): prompt 钦定只减量不根除 (ep2 冒烟: LLM 仍写
    五步转型×2) — 族全称确定性替换兜底; 泛型"第X步/分X步"不动 (工具内部步骤合法)。"""
    if not text or not series_word:
        return text, 0
    import re as _re
    if "件工具" in series_word:
        out, n = _re.subn(r"([一二三四五六七八九十\d])\s*步转型", r"\1件工具", text)
    elif "步转型" in series_word:
        out, n = _re.subn(r"([一二三四五六七八九十\d])\s*件工具", r"\1步转型", text)
    else:
        return text, 0
    return out, n


def load_common_rules() -> dict:
    """读 config/compliance_common.json (带缓存)."""
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_COMMON_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("[compliance] 公共限流词库加载失败: %s", exc)
            _cache = {"categories": {}}
    return _cache


def _all_banned(categories: list[str] | None = None) -> list[str]:
    """聚合指定类别(默认全部)的禁用词."""
    rules = load_common_rules().get("categories") or {}
    keys = categories or list(rules.keys())
    out: list[str] = []
    for k in keys:
        ban = (rules.get(k) or {}).get("ban") or []
        out.extend(str(w) for w in ban)
    return list(dict.fromkeys(out))  # 去重保序


def _all_replaces(categories: list[str] | None = None) -> dict[str, str]:
    """类别 → 替换建议."""
    rules = load_common_rules().get("categories") or {}
    keys = categories or list(rules.keys())
    return {k: (rules.get(k) or {}).get("replace", "") for k in keys}


def build_redline_prompt(categories: list[str] | None = None) -> str:
    """组装成生成提示词注入块 — LLM 生成时就规避 (源头).

    返回多行文本, 可直接拼到任何生成 prompt (拆书 facing/逐集、新闻线洗稿).
    """
    rules = load_common_rules().get("categories") or {}
    keys = categories or list(rules.keys())
    lines = ["【平台禁用词 · 全系统红线 · 生成时必规避, 出现即违规】"]
    for k in keys:
        cat = rules.get(k) or {}
        ban = "、".join(str(w) for w in (cat.get("ban") or [])[:12])
        repl = cat.get("replace", "")
        lines.append(f"- 禁{cat.get('label', k)}: {ban}（→ {repl}）")
    lines.append("- 全篇用'个人感受+参考建议'的温和表达, 禁绝对化/医疗承诺/迷信/金融收益/站外引流。")
    # 1019: 平台名缓冲词+暴力词书面化 (源头减量辅助 — 出口有 substitute_text 确定性主闸,
    # 这里只是让 LLM 少吐, 减少替换痕迹和日志噪音, 不担安全责任)
    subs = load_common_rules().get("substitutes") or {}
    plat = subs.get("platform") or {}
    if plat:
        rows = "/".join(f"{k}={v}" for k, v in list(plat.items())[:6])
        lines.append(f"- 平台名一律写缓冲词 ({rows}…); 暴力词书面化: 死=离世/杀=行凶/尸体=遗体/"
                     "自杀=轻生/毒品=违禁药物 — 口播字幕直接上抖音, 尺度按公开传播从严。")
    return "\n".join(lines)


def check_text(text: str, categories: list[str] | None = None) -> list[str]:
    """检测文本命中违禁词 (生成后检查兜底). 返回命中词列表."""
    if not text:
        return []
    banned = _all_banned(categories)
    hits = [w for w in banned if w and w in text]
    return hits


_subs_table_cache: dict | None = None

# 1126 口语夸张兜底: 封闭类程度词 + 死 + (了/我了/你/他了/她了)。类外的「死」(他死了/
# 老人死了/战死) 不匹配 — 本义仍走表内「死了→离世了」/单字万金油。
_INTENS_RE = re.compile(
    r"([累气笑吓饿烦困急愁冷热痛闷晕痒麻臭脏咸辣冻晒憋爽丑难贵吵挤堵卡忙湿烂醉撑呆"
    r"爱恨美哭])死(了|我了|你|他了|她了)")


def _subs_tables() -> tuple[dict, dict, dict, list]:
    """替换表四元组 (platform, phrase, single, protect) — compliance_common.json substitutes."""
    global _subs_table_cache
    if _subs_table_cache is None:
        subs = load_common_rules().get("substitutes") or {}
        _subs_table_cache = (
            {str(k): str(v) for k, v in (subs.get("platform") or {}).items()},
            {str(k): str(v) for k, v in (subs.get("violence_phrase") or {}).items()},
            {str(k): str(v) for k, v in (subs.get("single") or {}).items()},
            [str(w) for w in (subs.get("protect") or []) if w],
        )
    return _subs_table_cache


def substitute_text(text: str) -> tuple[str, list[str]]:
    """字幕限流词主闸 (1019 用户令: LLM 比抖音松, 出口确定性替换是唯一安全边界).

    四步防误伤: protect 整词占位 → 组合词按长度降序替换 (杀死 先于 杀; ≥3 字具体搭配
    → 口语夸张兜底 → ≤2 字通用搭配, 1126) → 剩余孤立单字万金油替换 → 还原 protect。
    返回 (替换后文本, 命中词表)。上游凭命中表记日志, 不阻断。
    """
    if not text:
        return text, []
    platform, phrase, single, protect = _subs_tables()
    if not (platform or phrase or single):
        return text, []
    hits: list[str] = []
    out = text
    # ① protect 占位 — / 私有区字符不会出现在正常文本 (血压/心血/死板 等整词安全)
    for i, w in enumerate(protect):
        if w in out:
            out = out.replace(w, f"{i}")
    # ② 长词优先 — 今日头条 先于 头条系残留, 杀死 先于 杀
    def _run(min_len: int, max_len: int) -> None:
        nonlocal out
        for table in (platform, phrase):
            for bad in sorted((k for k in table if min_len <= len(k) <= max_len),
                              key=len, reverse=True):
                if bad in out:
                    hits.append(bad)
                    out = out.replace(bad, table[bad])

    # 1126 拆两趟: ≥3 字的具体搭配 (累死了→累坏了 / 想死你了) 先走 → 口语夸张兜底 →
    # ≤2 字的通用搭配 (死了→离世了) 最后 — 不拆则「醉死了」被通用「死了」先吃成「醉离世了」
    _run(3, 99)
    # ②b 口语夸张兜底: 「程度词+死+了/我了/你」逐项枚举追不完 (「气死我了」「醉死了」
    # 实锤漏网→「气离世我了」)。只认封闭类程度词 — 本义「他死了/老人死了」的前一字
    # 不在类内, 不受影响 (仍走下面通用「死了→离世了」)。表内已有自然说法的在上一趟
    # 先吃掉, 这里只兜未列项, 统一换「坏」。
    _new, _n_sub = _INTENS_RE.subn(r"\1坏\2", out)
    if _n_sub:
        hits.append("死")
        out = _new
    _run(1, 2)
    # ③ 孤立单字万金油 (protect 已占位, 剩余即真孤立 — 如 反杀/染血)
    for bad, good in single.items():
        if bad in out:
            hits.append(bad)
            out = out.replace(bad, good)
    # ④ 还原 protect (未占位的 token 不存在, replace 无操作)
    for i, w in enumerate(protect):
        out = out.replace(f"{i}", w)
    return out, list(dict.fromkeys(hits))


def build_check_prompt(categories: list[str] | None = None) -> str:
    """组装成审计/检测 prompt — 供 LLM 或代码检查生成内容."""
    return build_redline_prompt(categories)


def visual_banned() -> list[str]:
    """画面禁区词库 (config/compliance_visual.json, 带缓存).

    0917 动画线用户令: 任何画面禁出现中国地图/国旗/国徽/国家领导人画像 —
    卡通/剪影/变形也不行。宪法提示/软警告/生成闸门/K2 防尾共用此单一事实源。
    """
    global _visual_cache
    if _visual_cache is None:
        try:
            data = json.loads(_VISUAL_PATH.read_text(encoding="utf-8"))
            _visual_cache = [str(w) for cat in (data.get("categories") or {}).values()
                             for w in (cat.get("ban") or []) if w]
        except Exception as exc:  # noqa: BLE001 — 词库坏不炸管线, 空表=只靠提示层
            logger.warning("[compliance] 画面禁区词库加载失败: %s", exc)
            _visual_cache = []
    return _visual_cache


def visual_substitutes() -> dict[str, str]:
    """国家指代表 (config/compliance_visual.json substitutes, 带缓存).

    0917 用户令: 表现国家概念禁旗徽地图, 用央视同款指代物 (美国=白头鹰/中东=骆驼)。
    表是宪法提示的拼装源 — 改表即 DIRECTOR_SYS 同步 (director2 模块加载时拼入)。
    """
    global _subs_cache
    if _subs_cache is None:
        try:
            data = json.loads(_VISUAL_PATH.read_text(encoding="utf-8"))
            raw = data.get("substitutes") or {}
            _subs_cache = {str(k): str(v) for k, v in raw.items() if not str(k).startswith("_")}
        except Exception as exc:  # noqa: BLE001
            logger.warning("[compliance] 国家指代表加载失败: %s", exc)
            _subs_cache = {}
    return _subs_cache


_platform_neg_cache: list[str] | None = None


def platform_bans_negative() -> list[str]:
    """K2 负面提示词注入表 (1008 规层 R2): 英文高频平台违禁词.

    零 LLM 成本 — cfg=2.0 负面提示词通道已有, 直接拼接.
    """
    global _platform_neg_cache
    if _platform_neg_cache is None:
        try:
            data = json.loads(_VISUAL_PATH.read_text(encoding="utf-8"))
            _platform_neg_cache = [str(w) for w in (data.get("platform_bans_negative_prompt") or []) if w]
        except Exception as exc:  # noqa: BLE001
            logger.warning("[compliance] 负面提示词表加载失败: %s", exc)
            _platform_neg_cache = []
    return _platform_neg_cache


# 1008 规层: 平台限流/禁止类目键 (compliance_visual.json v2 的 8 类 + 1019 新 4 类)
PLATFORM_CATEGORIES = ("tobacco_alcohol", "gambling", "violence_gore", "sexual_content",
                       "drug_content", "financial_risk", "minor_safety", "religious_symbols",
                       "disturbing_imagery", "horror_funeral", "dangerous_acts", "visual_diversion")


def visual_platform_labels() -> list[str]:
    """平台类目的中文标签 (道层 forbidden 行拼装用, 一行搞定不占注意力)."""
    try:
        data = json.loads(_VISUAL_PATH.read_text(encoding="utf-8"))
        cats = data.get("categories") or {}
        return [str((cats.get(k) or {}).get("label") or k) for k in PLATFORM_CATEGORIES]
    except Exception:  # noqa: BLE001
        return []


# 1008 规层: 画面文本安全替代表 (法/术出口覆写用, auto_fix_banned 同款思路)。
# 有安全替代词的覆写; 无替代的剔除该词 (剔除交给 sanitize_visual_text 兜底段)。
# 平台类物品没有"视觉孪生"可用 (孪生=换个花样违规), 只给叙事级替身。
_VISUAL_SOFT_FIX = {
    # 政治类 (与 director2.auto_fix_banned 同款, 孪生验证过)
    # 1015 口径修正: 裸「地图」除名 (禁的是中国地图; 藏宝图/示意地图合法 —
    # 裸词替换正是 s51 棋盘→赌博四连杀 saga 的起点)
    "招牌": "灯牌", "红旗": "旗座", "军装": "制服", "警服": "制服",
    "世界地图": "世界棋盘", "中国地图": "立体沙盘", "领导人": "主讲人", "政治人物": "人物",
    "标语牌": "信息板", "横幅": "装饰带", "告示牌": "指示板",
    # 烟酒 (平台限流): 饮酒→茶是成熟替身; 烟无安全孪生 → 剔除
    "喝酒": "喝茶", "饮酒": "饮茶", "酒精": "饮品", "啤酒": "麦茶",
    "白酒": "清茶", "酒瓶": "茶壶", "醉酒": "微醺",
    # 赌博 (平台禁止): 棋族替身
    "扑克牌": "棋牌", "骰子": "棋子", "老虎机": "弹珠机", "赌场": "游戏厅",
    "赌博": "对弈", "赌桌": "棋桌", "筹码": "棋子", "彩票": "奖券",
    # 1019 执法装备族 (用户清单: 非官方展示判违规): 手铐/对讲机给叙事替身
    "手铐": "布绳缠绕", "对讲机": "复古收音机", "警戒线": "围栏",
    # 1019 宗教 (用户清单分级: 客观文化展示低危, 但词面仍触发机器审 → 换中性说法)
    "佛珠": "木质手串", "符咒": "古信笺",
    # 1019 恐怖丧葬 (讲书悬疑重灾区): 蒙面怪影/哀悼意象替身
    "僵尸": "蒙面怪影", "丧尸": "蒙面怪影", "鬼怪": "雾中黑影", "恐怖玩偶": "旧布偶",
    "丧葬": "烛光白菊", "葬礼": "追思会", "灵堂": "烛光厅",
    # 1019 危险行为: 后果暗示空镜替身 (不给过程)
    "车祸": "事故现场", "火灾": "浓烟弥漫",
}


def sanitize_visual_text(text: str) -> tuple[str, list[str]]:
    """画面文本违禁词净化 (1008 规层 法/术出口共用, 零 LLM).

    命中: 有替代词的覆写 (吸烟场景变喝茶场景), 无替代的剔除该词。
    返回 (净化后文本, 命中词表); 上游凭命中表记日志/标记, 不阻断。
    """
    if not text:
        return text, []
    hits: list[str] = []
    out = text
    for bad, good in _VISUAL_SOFT_FIX.items():
        if bad in out:
            hits.append(bad)
            out = out.replace(bad, good)
    for w in visual_banned():
        if w and w in out:  # 已映射的词替换后不再出现; 未映射的剔除
            hits.append(w)
            out = out.replace(w, "")
    if hits and out != text:
        import re as _re
        out = _re.sub(r"[，,、；;]{2,}", "，", out)  # 剔除残留的双标点
        out = out.strip("，。、；; ")
    return out, hits


def check_visual(text: str) -> list[str]:
    """画面禁区检测: keyframe/motion/文字层等画面描述文本的命中词列表."""
    if not text:
        return []
    return [w for w in visual_banned() if w in text]


def visual_constitution_prompt() -> str:
    """画面宪法拼装块 (0923 用户令"宪法进每个角落"): 所有视觉生成 LLM 入口统一注入.

    源头规避 — 圣经角色卡/试镜镜/风格提案/重调/分镜规划产 prompt 时就带着禁区与指代物,
    下游 VLM/OCR 守门只是兜底。改 compliance_visual.json 即此处同步。"""
    bans = visual_banned()
    subs = visual_substitutes()
    if not bans:
        return ""
    lines = ["【画面宪法 · 硬性禁区 (生成任何画面描述/角色look/道具时必须规避, 违者抖音不给流量)】"]
    for cat_name, cat in ((_VISUAL_PATH and json.loads(_VISUAL_PATH.read_text(encoding="utf-8")).get("categories") or {}).items() if _VISUAL_PATH.exists() else []):
        note = (cat.get("note") or "")[:60]
        ban = "、".join((cat.get("ban") or [])[:12])
        if ban:
            lines.append(f"- {cat_name}: 禁 {ban}" + (f" ({note})" if note else ""))
    if subs:
        rows = "；".join(f"{k}＝{v}" for k, v in subs.items() if not str(k).startswith("_"))
        lines.append(f"- 国家/民族概念指代物 (禁旗徽地图, 用指代物): {rows}")
    return "\n".join(lines) + "\n"
