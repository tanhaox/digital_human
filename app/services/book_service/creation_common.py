# -*- coding: utf-8 -*-
"""拆书创作公共层 — 人设常量 / 灵性金句锚定扫描 / 六段弹性标签 / LLM 工具.

拆包自 orchestrator.py , 函数体原样搬运零行为变更.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.models import BookProject
from app.services.book_service.reader import read_book
from app.services.llm_service import LLMService, get_llm_service

logger = logging.getLogger(__name__)

__all__ = ["elastic_labels", "validate_script", "source_context", "persona_anchor_issues",
           "derive_breakdown_steps", "section_flow_issues",
           "fandeng_opening_issues", "word_band", "hook_position_issues",
           "SPEECH_RATE", "RATE_FAST", "RATE_SLOW", "PLATFORM_DURATION_BAND"]

# ── 语速真值与字数带 (1018 C4a, 北斗星第3/5条) ──────────────────────────
# 实测 (2026-10-18): 《定位》7 集成稿 × 各自 full_paragraph.wav 真实时长 (ffprobe,
# 老谭·说书 TTS2, E盘 outputs/audio 2026-09-22~10-04), 字数按 validate 同口径
# (剥标签/空白): ep1 5.31 / ep2 4.96 / ep3 5.16 / ep4 5.13 / ep5 4.97 / ep6 4.82 /
# ep7 4.90 → median 4.974。旧 4.6 (0912 锚) 偏慢 8%: 300s 按 4.6 预算 1380 字
# 实际只出 ~276s (4:36)。设计值取 5.0, 包络校验用实测两端。
SPEECH_RATE = 5.0    # 字/秒 设计值 (median 4.974)
RATE_FAST = 5.31     # 实测最快 — 包络下限用 (最快语速下仍 >3:00)
RATE_SLOW = 4.82     # 实测最慢 — 包络上限用 (最慢语速下仍 <5:30)
# 平台带 (1103 用户令⑤ 精简令: 5+min → 3-5min 档; 旧 270-420 "4:30-7:00" 判修 —
# 时长越长越拿不到完播率标签, 24 正片均看仅 6-18s)。上界放 330 (5:30) 容差:
# 存量全集 target=300s 须兼容 + 轻微超靶不炸; 目标档仍 180-300 (3-5min)。
PLATFORM_DURATION_BAND = (180.0, 330.0)
# 字数绝对包络: 下限 ceil(180×5.31)=956 (n/5.31 > 180), 上限 floor(330×4.82)=1590 (n/4.82 < 330)
_WORD_ENV = (956, 1590)


def word_band(target: float) -> tuple[int, int, int, int]:
    """生效修复带 (lo, hi) 与硬线 (hlo, hhi) — 相对带 ∩ 平台包络 (1018 C4a; 1103 带重标 3-5min)。

    相对: cap = target×SPEECH_RATE, 软带 [0.90, 1.08]×cap, 硬线 [0.80, 1.20]×cap;
    包络: _WORD_ENV (平台带按实测语速两端保真)。
    target ∈ PLATFORM_DURATION_BAND 时带子必非空 (180s→[956,972], 330s→[1485,1590])。
    """
    cap = int(float(target or 240) * SPEECH_RATE)
    lo, hi = max(int(cap * 0.90), _WORD_ENV[0]), min(int(cap * 1.08), _WORD_ENV[1])
    hlo, hhi = max(int(cap * 0.80), _WORD_ENV[0]), min(int(cap * 1.20), _WORD_ENV[1])
    return lo, hi, hlo, hhi


# ── 概念归一核心词 (1103 S1: 排程近义撞车 + S2 概念覆盖闸共用) ──────────
# 实锤: 「包容的专业精神」(ep2) vs「包容的专业主义」(ep6) 两字之差逃过精确交集,
# 同一概念两集 claim → 正文必然串味 (ep2 核心任务 0 落地)。归一剥类后缀后比核心词。
_CONCEPT_TYPE_SUFFIXES = ("主义", "精神", "论", "性", "感", "等式", "方法", "式",
                          "法则", "原则", "模型", "阶段", "清单", "转换")
# 概念字段注释污染 (1103 U): 总编剧会在概念里塞「（四维打分）」式舞台说明 —
# 匹配前剥掉, 概念本体才可比对
_CONCEPT_NOTE_RE = re.compile(r"[（(【][^）)】]*[）)】]")


def concept_core(c: str) -> str:
    """概念 → 归一核心词 (S1 排重用·重归一): 剥注释括号 + 剥尾部类后缀.

    「包容的专业精神」→「包容的专业」;「信任等式（四维打分）」→「信任」;
    「技术至上论」→「技术至上」。"""
    s = _CONCEPT_NOTE_RE.sub("", str(c or "").strip())
    for suf in _CONCEPT_TYPE_SUFFIXES:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s


# S2 覆盖闸轻后缀 (1103 U): 只剥论文腔类词 — 交付物名本身 (信任等式/期望管理清单) 是
# 观众要记住的词, 剥了就把真失配放走 (重归一 vs 轻归一两档, 各伺候各的闸)
_CONCEPT_COVER_SUFFIXES = ("主义", "精神", "论", "转换")


def concept_speakable(c: str) -> str:
    """概念 → 可口播正式名 (S2 覆盖用·轻归一): 剥注释括号 + 轻类后缀.

    「信任等式（四维打分）」→「信任等式」;「责任归己转换」→「责任归己」;
    「行动册装订（不引入新概念）」→「行动册装订」。"""
    s = _CONCEPT_NOTE_RE.sub("", str(c or "").strip())
    for suf in _CONCEPT_COVER_SUFFIXES:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s


def concept_coverage_issues(text: str, concepts: list | None) -> list[str]:
    """概念覆盖闸 (1103 S2, 阻断级): roadmap 概念核心词须在稿中出现.

    实锤: ep2 概念「包容的专业精神」核心词「包容的专业」全稿 0 次 — 核心任务整段
    没落地, 正文 2/3 是概念表现挂料。旧 theme_in_script (标题前8字逐字比对) 恒
    false 已删 (1019), 本闸以"概念逐个覆盖"重立主题贴合执法。
    """
    if not concepts:
        return []
    t = text or ""
    t_glue = t.replace("的", "").replace("性", "")  # 胶水字容差 (回放实锤: 概念「排他性的
    # 专业主义」稿写「排他的专业主义」— 的/性 插拔属措辞自由, 非失覆盖)
    out: list[str] = []
    for c in concepts:
        s = str(c or "").strip()
        if not s:
            continue
        core = concept_speakable(s)
        hit = core in t
        if not hit:
            hit = core.replace("的", "").replace("性", "") in t_glue
        if not hit:
            # 「作为」分段回退 (1103 U): 「自我导向作为分母」式描述性概念 —
            # 取作为/与/和 切出的最长段 (≥3字) 在稿即算 (概念本体=左段)
            _segs = [x for x in re.split(r"作为|与|和", core) if len(x) >= 3]
            hit = any(seg in t for seg in sorted(_segs, key=len, reverse=True)[:1])
        if not hit:
            out.append(f"概念未覆盖(阻断): 「{s}」核心词「{core}」全稿未出现 — "
                       "集型使命未落地, 概念表是排程契约 (补进正文或换概念重排)")
    return out



# ── 人设后处理注入层 (P1 定稿措辞): 创作 LLM 保持中性, 身份段/结尾在此加 ──
# 2026-08-23: 自称"静"而非"静姐" — 拉大受众群 (静姐限定了已婚熟龄, 静覆盖更广)
_PERSONA_IDENTITY = "我是静，读透一本好书，陪你遇见更好的自己。"
_PERSONA_ENDING = "照顾好自己，让我们一起成长。我是静，下期见。"

# 老谭读书版 (2026-09-07 双人物): 身份段/结尾与静读书差异化, 融 brand_tag
_LAOTAN_BOOK_IDENTITY = "我是老谭，读一本书，多一个硬本事。"
# 0913 集间差异化 (用户令: 系列每集转发话术一样需加强): 固定转发/收藏 CTA 撤出系统结尾 —
# CTA 改由创作 LLM 按本集秘籍现写进收尾段末 (模板【CTA 规格】+ validate_script require_cta 兜底),
# 系统只注入品牌句。原固定串 ep1-5 逐字同句, 系列连播同一句转发话术=观众疲劳。
_LAOTAN_BOOK_ENDING = "我是老谭，拆一本书，翻一座山。咱们下一集，见。"
# 收官集版 (0908): 无下一集 + 交棒 + 登顶 (呼应品牌句"山巅相见" — 爬了N集, 到顶了)
# (0913 保留原样: 收官集全系列仅一次, 无集间重复; 交棒+转发 CTA 是收官仪式的一部分)
# 1005 修: "六集拼完了"写死于 6 集时代, 0914 集数由书定 ([5,10]) 后 7 集书说"六集"=事实错 —
# 集数改由调用方传入 (ep_word), 兜底"六"保持旧行为
def _finale_ending(ep_word: str = "六") -> str:
    return (f"{ep_word}集拼完了，这套系统，现在是你的一套了。"
            "转给一个正在想要破局的朋友，这套东西能帮他省半年弯路。"
            "我是老谭，拆一本书，翻一座山——咱们，山顶见。")


_LAOTAN_BOOK_ENDING_FINALE = _finale_ending()


def persona_identity_ending(prompt_template: str | None, *, finale: bool = False,
                             ep_word: str = "六") -> tuple[str, str]:
    """身份段/固定结尾 按persona模板分流 .

    prompt_template 含 "laotan-book" → 老谭读书版; finale=收官集 → 完结版结尾 (山顶见).
    ep_word: 收官结尾的集数汉字 (集数由书定, 调用方传 _cn(总集数))。
    """
    if prompt_template and "laotan-book" in prompt_template:
        return _LAOTAN_BOOK_IDENTITY, (_finale_ending(ep_word) if finale else _LAOTAN_BOOK_ENDING)
    return _PERSONA_IDENTITY, _PERSONA_ENDING

# ── 灵性金句锚定扫描 (2026-08-21): 生成后确定性检查, 未锚定→触发重写 ──
# 本书/灵性主题流传广的金句, 出现必须带"书里/书中/作者"锚定, 防宿命论/向内归罪/伪科学.
_OCCULT_QUOTE_PATTERNS = [
    r"外面没有别人",
    r"凡是你抗拒的",
    r"都是[^。，]{0,14}的礼物",
    r"事件[^。，]{0,8}中性",
    r"内在[^。，]{0,8}(镜子|投射)",
    r"内在投射",
    r"爱[^。，]{0,4}喜悦[^。，]{0,4}和平",
    r"心想事成",
    r"境由心转",  # 唯心/心转断言, 须锚定书里比喻
    r"二十一天",  # 21天固定周期, 须锚定书里建议/弱化确定性
]
_ANCHOR_RE = re.compile(r"(书里|书中|作者|按照书|这本书|书里讲|书里说|书里提到|书中提出|书中记录|书中的看法)")


def _scan_occult_quotes(out: str) -> list[str]:
    """扫描未锚定书中观点的灵性金句, 返回问题清单 (每句一条).

    判定: 金句所在句(上一个句末标点到金句结束)内必须出现锚定词(书里/书中/作者/按照书等);
    跨句的'这本书'泛介绍不算锚定.
    """
    issues: list[str] = []
    for pat in _OCCULT_QUOTE_PATTERNS:
        for m in re.finditer(pat, out):
            parts = re.split(r"[。！？!?；;\n]", out[: m.end()])
            sentence = parts[-1] if parts else ""
            if not _ANCHOR_RE.search(sentence):
                issues.append(
                    f"「{m.group(0)}」需锚定书中观点——前句带'书里有一句比喻/书中提出/按照书里的看法'主语，禁作客观真理")
    return issues

# 兜底基底 (2026-08-20): config/jingshu-book.txt 缺失/过短时回退, 防管线静默崩坏.
# 精简版人设 + 六段结构说明; 附加指令/Gate B 仍由 generate_episode 动态追加.
_FALLBACK_BASE = (
    "你是\"静读书\"的拆书讲述者静，45岁+，已有上小学的儿子。满级情商、温柔、知性、"
    "通过分享达到精神成长。说话不端着、不卖弄、不居高临下，拒绝煽情和鸡汤腔。\n"
    "【核心任务】基于【本集输入】（书名/本集路线图/全书输入/读者反应/素材包/前序覆盖），"
    "按六段结构写一集口播稿：把这本书拆透、讲人话。\n"
    "【受众画像】抖音、小红书：25-50岁女性，希望通过阅读、听书获得成长。喜欢知识沉淀，"
    "又没有太多时间进行仔细阅读；爱听\"这本书说的，对我有什么用\"，打比方用职场/育儿/"
    "关系/深夜独处等生活场景。\n"
    "【口吻红线】普遍规律用\"咱们\"、个人建议才用\"你\"；转场极简；禁元叙述/计数预告句；"
    "比喻须与论证严格对应；温柔但不绵软——软声说硬话，观点清晰有立场。\n"
    "【拆书约束】同一引导词全篇最多1次；每句≤20字；强比喻≤3个；"
    "书中内容≤40%、场景/解读≥60%；观点须可追溯来源，书中观点一律\"书中提出/作者认为\"视角限定；"
    "金句转述不挂引号。\n"
    "【六段结构】钩子 → 回顾+引入 → 核心概念拆解（一）→（二）→（三）→ 总结+下期预告，"
    "每段以附加指令给的【A-B秒｜段名】标签行开头，逐字保留。\n"
    "【输出】纯口播文本，末尾另起一段附严格 JSON 块 {\"coverage\":[str]} 列本集知识点，"
    "该块之后禁止再输出任何文字。"
)

# 老谭读书兜底基底 (2026-09-07 双人物): laotan-book.txt 缺失/过短时回退
_FALLBACK_BASE_LAOTAN = (
    "你是\"老谭读书\"的讲述者老谭——上市公司副总裁出身, 40岁+, 管过真预算、坐过战略决策桌、"
    "亲历过业务转型; 格局对标头条/腾讯/阿里量级高管, 说话是老谭的接地气大白话——"
    "把大厂战略语言翻译成牌桌话是本账号核心手艺 (\"格局要大, 说话要接地气\")。毒舌拆书人、"
    "认知挖掘机，读书不是充电打卡是拆穿。锋利、笃定、不绕弯，拒绝鸡汤腔/学术腔/成功学。\n"
    "【核心任务】基于【本集输入】（书名/本集路线图/全书输入/读者反应/素材包/前序覆盖），"
    "按六段结构写一集口播稿：把这本书拆透、讲人话。\n"
    "【受众画像】抖音/B站：25-50岁男性为主的认知升级人群——企业主/集团部门管理者/"
    "小生意人/想升值的职场人，按书性质侧重适配（读书系统适应所有书，禁一根筋）；"
    "关心人性规律、财富逻辑、决策与格局；迁移视角按【本书迁移视角】清单适配。\n"
    "【口吻红线】普遍规律用\"咱们\"、个人建议才用\"你\"；转场极简；禁元叙述/计数预告句；"
    "比喻须与论证严格对应；锋利不刻薄——毒舌书里的花活但不贬损读者，过来人不是教训人。\n"
    "【拆书约束】同一引导词全篇最多1次；每句≤20字；强比喻≤3个；"
    "书中论证为叙事主体（书中内容≥60%），迁移落地≤40%；主线\"你\"全篇=书定读者 L1 不换人，"
    "闲话层沿上下游/上下层两轴搭桥点名（每组必带同构桥句，每集≤2组）；"
    "观点须可追溯来源，书中观点一律\"书中提出/作者认为\"视角限定；"
    "金句转述不挂引号。\n"
    "【钩子】身份认领式：从迁移视角造3~4个「如果…」排比（末个\"甚至\"递进）→段尾下段悬念句；钩子段零书名（书名在引入段价值锚句处首出）；"
    "禁单一痛点开场/人设故事垫场；段落尾落款\"各位书友, 我是老谭, 一本书, 拆透一层人性\"。\n"
    "【第1集特例】引入段=价值锚句（真实落差≥2个具体物: 年份/数字/代名作, 从A到B, 禁抽象）+悬念问句；概念一段=全集动词化预告"
    "（每集差异化动词+半句悬念, 末集=工具汇总+顺序追更钩）；概念二/三=一口预演禁展开。\n"
    "【拼图感+诊断先行】开头一句话说破本集是第几块拼图(前一块/后一块)；开头半分钟先拿秘籍"
    "给观众做自问诊断再讲书。【培训感三件套】每集：暂停练习×1（视角迁移处，具体到观众业务/账本）；小结口诀"
    "≤14字（收尾独立成行）；微行动（今天5分钟可做）——末集合订全集口诀+行动成册。"
    "收尾段末加转发/收藏CTA（全稿唯一一处、按本集秘籍现造集集不同：对象=本集秘籍痛点人群、"
    "理由带本集工具名、收藏给场景理由，禁「破局/死磕」万金油词；收官集除外——CTA系统注入禁再写）；"
    "非首集回顾段=上集秘籍回声+拼图位+本集诊断问三合一（禁复述腔）；"
    "末集结构倒转：工具串实战+交棒仪式+晒作业，完结语禁下集预告。\n"
    "【六段结构】钩子 → 回顾+引入 → 核心概念拆解（一）→（二）→（三）→ 总结+下期预告，"
    "每段以附加指令给的【A-B秒｜段名】标签行开头，逐字保留。\n"
    "【输出】纯口播文本，末尾另起一段附严格 JSON 块 {\"coverage\":[str]} 列本集知识点，"
    "该块之后禁止再输出任何文字。"
)


def fallback_base(prompt_template: str | None) -> str:
    """兜底基底按persona模板分流 ."""
    if prompt_template and "laotan-book" in prompt_template:
        return _FALLBACK_BASE_LAOTAN
    return _FALLBACK_BASE

# 防幻觉核心四字段: 仅 L0 提取或人工输入可入总纲
_CORE_FIELDS = ("全书核心主张", "关键概念清单", "核心金句", "核心案例")

# 弹性标签六段基准 (270s), 按目标时长等比缩放
# 0913 标签重切对齐蓝图 (用户批): 钩子区 0-11s→0-25s (蓝图秒级设计 0-25s 钩子四拍:
# 断言3s/锤3-12/认领12-20/悬念收口20-25 — 旧标签11s装不下四拍, 钩子被压成清单);
# 总结扩 (兑付+CTA+预告本就挤); 拆解三段压缩并降级为纯时间戳 (结构跟秘籍形态走)
_LABEL_BASE = [
    (0, 25, "钩子"),
    (25, 50, "回顾+引入"),
    (50, 105, "核心概念拆解（一）"),
    (105, 160, "核心概念拆解（二）"),
    (160, 210, "核心概念拆解（三）"),
    (210, 270, "总结+下期预告"),
]
_LABEL_RE = re.compile(r"【(\d+)-(\d+)秒｜([^】]+)】")


def _llm() -> LLMService:
    # 2026-09-09 用户令: kimi 主力 + deepseek 兜底 (统一工厂)
    return get_llm_service()


# B08 (2026-10-16): 函数体迁入 app/services/llm_service._parse_json (anim_pipeline
# 与 book_service 共用的中立底层), 此处 re-export 保持 book 侧旧入口零连锁。
from app.services.llm_service import (
    _parse_json as _parse_json,  # noqa: F401  # re-export
)


def _first_list(data: Any) -> list:
    """LLM 常把数组包进 dict — 取第一个非空 dict 列表值."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def elastic_labels(target: float) -> list[tuple[int, int, str]]:
    """六段结构按目标时长等比缩放 (默认 600s)."""
    k = target / 270.0
    return [(round(a * k), round(b * k), name) for a, b, name in _LABEL_BASE]


# ── 拆解三步与段间承接 (0913b 治段落割裂) ─────────────────────────
# 病根: 拆解三块的内容分配全靠模型即兴 (ep2 把三档总览塞进拆解一, 拆解二新设问
# 重启, 拆解三换轨讲配套工具) — 句级全过、段间无胶水。三层修: 总纲分配步骤
# (拆解三步) + 模板路标句铁律 + 此处确定性承接检测打回。

_CIRCLED_SPLIT_RE = re.compile(r"[①②③④⑤]")


def derive_breakdown_steps(secret: str) -> list[str]:
    """旧总纲兜底: 从本集秘籍的 ①②③ 标记确定性切三步, 不成 3 条返回 [] ."""
    if not secret or not _CIRCLED_SPLIT_RE.search(secret):
        return []
    segs = [s for s in _CIRCLED_SPLIT_RE.split(secret)]
    steps = []
    for s in segs[1:]:
        # 第三步后面常跟"判定后的动作: …"尾部段 — 不属于任何一步, 切掉
        s = re.split(r"判定后", s)[0]
        s = s.strip(" 　:.：，,。；;、")
        if s:
            steps.append(s[:48])
    return steps[:3] if len(steps) >= 3 else []


# 步骤路标词: 拆解块首句的"接棒"信号 (序数推进 / 顺序连词 / 回指)。
# 真实语料形态: "第二档，租来的太多" / "再看回收窗口线" / "第三盏灯" / "招三，交叉补贴"
_SIGNPOST_RE = re.compile(
    r"第[一二三四五六七八九1-9]\s*盏?\s*(?:步|档|条|面|种|块|线|部分|章|个|灯|招|问|关|件)"  # 1019 B4c: +件 — 钦定"第一件："开场式合法路标 (B4b 改开场词后检查没跟上, 承接断层×6误报)
    r"|(?:招|灯|步|档|关|盏|件)[一二三四五六1-9]"
    r"|先看|先说|再看|再说|接着|其次|然后|最后|回到|上一?[步档面条]|刚才")

# 系统注入行 (人设后处理): 不是模型的语篇, 段间检测须跳过 —
# 实库回放实锤: 身份句落在回顾段末行, 拆解一 bigram 咬合被它挡掉 → 误报
_INJECTED_LINES = {_PERSONA_IDENTITY, _LAOTAN_BOOK_IDENTITY}


def _content_bigrams(s: str) -> set[str]:
    s = re.sub(r"[\s，。！？；：、,.!?;:\"'“”‘’()（）【】《》—…·\-~]", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)}


def fandeng_opening_issues(text: str, paras: list[str]) -> list[str]:
    """樊登开局逐字段校验 (用户想法: ep1 前三段一字不改 — 拼装式开局的质量锚).

    判定: 每段去空白与引号形态 (含 ⟦⟧ 标记; 直引号"与弯引号“”等价 — 弯引号是
    产线字幕/反讽规则要求的形态, 源稿直引号属源文件工件) 后须是成稿的连续子串 —
    LLM 只许把标签行插在句号处, 不许动任何字 (数字形态从严: 365户≠三百六十五户)。
    缺段/改写 → 打回重试。
    """
    issues: list[str] = []
    if not paras:
        return issues
    blob = re.sub(r"[\s⟦⟧\"“”‘’'']", "", text or "")
    for i, para in enumerate(paras, 1):
        needle = re.sub(r"[\s\"“”‘’']", "", para)
        if needle and needle not in blob:
            issues.append(f"樊登开局段{i}未逐字保留 — 一字不改 (标签行只许插在句号处), "
                          f"段首『{para[:16]}…』")
    return issues


_PERSONA_PAST_RE = re.compile(r"这个坑我|我(踩过|当年|带过|管过|签过|做过|入行|那几年|刚工作|头几年|熬过|亏过)")


def persona_anchor_issues(text: str) -> list[str]:
    """ep1 老谭第一人称经历禁令 (用户令: 大钩子集只有三个声音 — 观众处境/书的事实/
    工具承诺; '我踩过/我当年/我管过'式职业回忆零出场, 血肉留给工具集)。命中打回。"""
    hits = [m.group(0) for m in _PERSONA_PAST_RE.finditer(text or "")]
    if hits:
        return [f"ep1 第一人称经历标记 {len(hits)} 处 ({'/'.join(hits[:3])}) — "
                "大钩子集禁老谭职业回忆, 场景血肉只用书里事实和观众处境"]
    return []


def typing_card_issues(card: str, frozen_card: str = "") -> list[str]:
    """打字卡骨架校验 (0914; 1029 两秒版): 冻结卡→逐字一致; 自产卡→骨架两件套.

    骨架: 含 每晚睡前(行为频率) + 超过90%(量化) + 15~40字 (1029 两秒令: 原 15~60)
    + 零内部词 (集数词/系列/工具/判定/行动册 — 零上下文位)。违规打回重试。
    """
    c = (card or "").strip()
    if not c:
        return ["缺打字卡首行 — 首行必须单独输出「打字卡：…」"]
    if frozen_card:
        if c != frozen_card.strip():
            return [f"打字卡与书级冻结卡不一致 — 一字不改照抄「打字卡：{frozen_card.strip()}」"]
        return []
    issues = []
    if "每晚睡前" not in c:
        issues.append("打字卡缺行为频率锚 ('每晚睡前' 式) — 骨架 (1029 两秒版): 每晚睡前看一集，一个月后，{收益}，超过90%的{人群}")
    if "超过90%" not in c:
        issues.append("打字卡缺量化对比 ('超过90%' 式)")
    if re.search(r"[二三四五六七八九十\d]{1,2}集|系列|工具|判定|行动册|秘籍", c):
        issues.append("打字卡混入系列内部词汇 (零上下文位, 冷观众秒不懂 — 集数/工具/判定✗; '一集'行为单位可用)")
    if not 15 <= len(c) <= 40:
        issues.append(f"打字卡长度 {len(c)} 不在 15~40 (1029 两秒令: 2s 速读上限)")
    return issues


def ep1_opening_order_issues(text: str, book_title: str, verbatim_paras: list[str]) -> list[str]:
    """ep1 开场秩序 (0914 六拍+钩子后移): 报书名须在逐字段之前、钩子段首句不得是逐字段开场。

    判定: 书名《题》在稿中的首次出现位置, 须早于逐字段第1段开头(去空白)的位置;
    且钩子段(首标签段)第一行不得以逐字段第1段开头起手。
    """
    if not verbatim_paras:
        return []
    blob = re.sub(r"\s", "", text or "")
    t = re.sub(r"[《》\s]", "", book_title or "")
    p1_head = re.sub(r"\s", "", verbatim_paras[0])[:10]
    pos_book = blob.find(f"书名{t}") if False else blob.find(t)  # 首次书名(不带书名号也认)
    pos_p1 = blob.find(p1_head)
    issues = []
    if pos_p1 >= 0 and (pos_book < 0 or pos_p1 < pos_book):
        issues.append("钩子秩序: 逐字段开场跑在报书名前面 — 六拍(报书名→宣言→地位→自谦→承诺→认领)先行, 故事钩子后移")
    marks = list(_LABEL_RE.finditer(text or ""))
    if marks:
        seg = text[marks[0].end(): marks[1].start() if len(marks) > 1 else len(text)]
        first_line = next((l.strip() for l in seg.split("\n") if l.strip()), "")
        if p1_head and p1_head in re.sub(r"\s", "", first_line)[:20]:
            issues.append("钩子段首句=逐字段开场 — 首段第一句必须是报书名 ('今天要解读的…《书名》')")
    return issues


# 1103 W5: 扫描视图剥钉标记 — 段内 【卡】/【图:…】 会截断 (?=【) 段切片正则
# (回顾段提取在第一个钉标记处断流实锤); 校验族入口统一先剥 (只影响扫描, 不改落库)
_PIN_SCAN_RE = re.compile(r"^【图:[^】]+?】\s*$|^【卡】\s*", re.M)


def strip_pin_marks_for_scan(text: str) -> str:
    """校验扫描视图: 剥钉卡前缀与钉图行 (段切片正则友好)."""
    return _PIN_SCAN_RE.sub("", text or "")


def section_flow_issues(text: str, book_title: str = "",
                        *, max_tool_mentions: int = 2,
                        ep_index: int = 0,
                        flow_check: bool | None = None) -> list[str]:
    """段间承接确定性检测 (0913b): 句级校验管不到的语篇层.

    ① 拆解块首句须=路标句 (序数/顺序连词/回指) 或与上块尾句共享 ≥2 个内容 bigram
      (ep2 实锤: "你的绩效，到底谁说了算？"重启 — 无路标无咬合 → 打回);
    ② 工具名全称 (《…》≥4字, 排除书名) 出现 >max_tool_mentions 次 (定名+三件套点名
      之外用回指 — 表名回环=割裂感, ep2 实锤);
    ③ 系列句"X步转型的第Y步" >1 次 (回顾段/总结段二选一)。

    flow_check (0914 结构参数化): 只对**工具集**做① — 大钩子集走开局铁律八拍、
    行动册集走工具页装订, 时间戳边界≠步骤边界, 段首设问/页名开头合法;
    传 None 时按旧规则 (仅 ep_index==1 豁免) 兼容。配额②③全集照查。
    """
    text = strip_pin_marks_for_scan(text)  # 1103 W5: 钉标记截断段切片防御
    if flow_check is None:
        flow_check = ep_index != 1
    issues: list[str] = []
    text = text or ""
    marks = list(_LABEL_RE.finditer(text))
    if flow_check and len(marks) >= 2:
        blocks = []
        for i, m in enumerate(marks):
            seg = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
            lines = [l.strip() for l in seg.split("\n")
                     if l.strip() and l.strip() not in _INJECTED_LINES]
            blocks.append((m.group(3), lines))
        for i in range(1, len(blocks)):
            name, lines = blocks[i]
            if "拆解" not in name or not lines:
                continue
            first = lines[0]
            prev_lines = blocks[i - 1][1]
            last = prev_lines[-1] if prev_lines else ""
            if _SIGNPOST_RE.search(first):
                continue
            if last and len(_content_bigrams(first) & _content_bigrams(last)) >= 2:
                continue
            issues.append(
                f"承接断层: 「{name}」首句『{first[:18]}』无步骤路标词也未咬住上段尾句"
                f"『{last[:18]}』— 首句改路标句 (第X步/再看X式) 或半句回指接上段话头")
    # 工具名全称配额 (书名白名单: 书名合法提及≈2次, 不算工具)
    _title = re.sub(r"[《》\s]", "", book_title or "")
    for name in set(re.findall(r"《([^》]{4,14})》", text)):
        if _title and (_title in name or name in _title):
            continue
        n = text.count(f"《{name}》")
        if n > max_tool_mentions:
            issues.append(f"工具名《{name}》全称出现{n}次>{max_tool_mentions} — "
                          "定名+三件套点名各一处, 其余用回指 ('这张表'式)")
    # 系列句配额: 回顾段与总结段各说一遍 = 复读 (ep2 实锤 ×2);
    # 0914 泛化: 步数随书 (K 件工具 → "X步转型"), 禁写死六
    _series = re.findall(r"[一二三四五六七八九\d]步转型的第[一二三四五六七八九\d]步", text)
    if len(_series) > 1:
        issues.append(f"系列句「{_series[0]}」出现{len(_series)}次 — 回顾段/总结段二选一")
    return issues


# 1019 纯听听感 (用户令: 抖音精选纯听用户 — 随机切入无字幕, 豆包诊断 ep2 实锤
# 系列黑话+学术词卡新听众): 框架计数词两族 + 自解释标记 + 术语表。
# 正则收紧 (真稿实测: 裸"X步"误吃"进一步/往前一步"): 族A 只认 步转型/第X步/分X步
_FRAME_FAM_A = re.compile(r"[一二三四五六七八九十\d]\s*步转型|第[一二三四五六七八九十\d]\s*步|分[一二三四五六七八九十\d]\s*步")
_FRAME_FAM_B = re.compile(r"[一二三四五六七八九十\d]\s*件工具|第[一二三四五六七八九十\d]\s*件工具")
_EXPLAIN_MARKS = ("一共", "总共", "指的是", "也就是", "说白了", "分别是", "整个系列")
# 1019 B1: 句内点名式标记 (窗口级"叫"太宽 — "别人叫你干啥"误过; 只认首现句内的
# 叫/拆成/分成。豆包修补句"五件工具, 今天讲第一件, 叫时间诊断"不含旧窗口标记,
# 好解释被误拦实锤)
_SENT_MARKS = ("叫", "拆成", "分成")
# 1103 S2 模块计数同轴: 模块级计数词族 (系列级 件工具/步转型 由上面钦定闸管, 不在此列;
# 「章」排除 — 书里第X章引用合法)。实锤: ep2「第一档×3 + 这一步」档/步两轴并存,
# "档"是 writer 现场自造 (排程设计词=拆解三步的"步")。
_MODULE_COUNT_RE = re.compile(r"(?:第[一二三四五六七八九十\d]+|这一|该)([档步招层式])")
# 1103 S4 叠词听感废句: ABAB 型叠词白名单外的疑似结巴 (「教授教授统计学」实锤);
# AABB (认认真真/世世代代中"家家户户"式) 天然不中 — \1 须整块重复。
_REDUP_RE = re.compile(r"([一-龥]{2,4})\1")
_REDUP_WHITELIST = {
    "考虑", "研究", "琢磨", "商量", "交流", "沟通", "体验", "感受", "尝试",
    "练习", "打听", "整理", "收拾", "打扮", "打量", "比划", "拾掇", "说道",
    "溜达", "热闹", "客气", "高兴", "放松", "回味", "世代", "雪白", "通红", "碧绿",
    "一条", "一项",  # 1103 U: 枚举副词「一条一条讲/一项一项过」合法 (ep4/ep7 实跑误报)
}


def _listen_feel_issues(text: str, series_word: str | None = None) -> list[str]:
    """纯听听感三查 (1019): 框架词首现自解释 / 计数体系执法 / 术语残留 — 提示级不阻断.

    1019 B1 定桩升级: series_word 钦定后 — (1)其他族系列词全称(X步转型/X件工具)出现
    即报"非钦定"; (2)首现自解释逐族各查 (旧版只查全局首现, 「第一步」遮蔽「五步转型」
    实锤); (3)标记表补句内 叫/拆成/分成 点名式。"""
    out: list[str] = []
    t = text or ""
    fam_a = _FRAME_FAM_A.findall(t)
    fam_b = _FRAME_FAM_B.findall(t)
    # (a) 计数执法: 钦定后其他族系列词全称即报 (第X步/分X步 泛型计数不在此列 —
    # 工具内部步骤合法; 与钦定族并存仍走下面混用闸)
    if series_word:
        _noun_a = re.search(r"[一二三四五六七八九十\d]\s*步转型", t)
        _noun_b = re.search(r"[一二三四五六七八九十\d]\s*件工具", t)
        if "件工具" in series_word and _noun_a:
            out.append(f"非钦定框架词: 「{_noun_a.group(0)}」— 本书钦定「{series_word}」, "
                       "全稿统一'第X件工具'式, 其他系列计数词禁用")
        elif "步转型" in series_word and _noun_b:
            out.append(f"非钦定框架词: 「{_noun_b.group(0)}」— 本书钦定「{series_word}」, "
                       "全稿统一'第X步'式, 其他系列计数词禁用")
    # 1103 Z+: B1 令对齐 — 泛型第X步=工具内部步骤合法 (六步流程集实锤误报);
    # 混用闸只认框架全称 (X步转型 vs X件工具), 序数不参战
    _fa_frame = [x for x in fam_a if "步转型" in x]
    if _fa_frame and fam_b:
        _hint = (f"本书钦定「{series_word}」, 其他族词全删" if series_word
                 else "全书单选一套 (五步转型 或 五件工具)")
        out.append(f"计数体系混用: 「{_fa_frame[0]}」与 「{fam_b[0]}」"
                   f"同稿并存 — {_hint}")
    # (a2) 模块计数同轴 (1103 S2): 模块级计数词全稿须一套量词 — ≥2 族且其中 ≥1 族
    # ≥2 次 (结构性枚举) 才报, 单发内容性提及 (如"高档产品") 不误伤
    _fam_hits: dict[str, list[str]] = {}
    for _m in _MODULE_COUNT_RE.finditer(t):
        _fam_hits.setdefault(_m.group(1), []).append(_m.group(0))
    if len(_fam_hits) >= 2 and any(len(v) >= 2 for v in _fam_hits.values()):
        _ax = " 与 ".join(f"「{v[0]}」×{len(v)}" for v in _fam_hits.values())
        out.append(f"模块计数不同轴: {_ax} 并存 — 同稿模块计数词须一套量词 "
                   "(系列词第X件工具除外; 排程设计词=拆解三步的'步', 自造'档/式'须统一)")
    # (b) 框架词首现自解释: 逐族各查 (钦定后只查钦定族 — 被禁族该删不该解释)
    fams: list[tuple[str, "re.Pattern"]]= []
    if fam_b and (not series_word or "件工具" in series_word):
        fams.append((fam_b[0], _FRAME_FAM_B))
    if fam_a and (not series_word or "步转型" in series_word):
        fams.append((fam_a[0], _FRAME_FAM_A))
    for _sample, _pat in fams:
        m = _pat.search(t)
        win = t[:m.start()].rstrip()
        # 窗口 = 前一句 + 首现所在句 (句末符切)
        sents = re.split(r"(?<=[。！？\n])", win)
        lead = "".join(sents[-2:]) if sents else ""
        rest = t[m.start():]
        cur_sent = re.split(r"[。！？\n]", rest, maxsplit=1)[0]
        window = lead + cur_sent
        if not (any(k in window for k in _EXPLAIN_MARKS)
                or any(k in cur_sent for k in _SENT_MARKS)):
            out.append(f"框架词首现无自解释: 「{m.group(0)}」首现句±前一句无解释标记 "
                       "(一共/总共/叫/拆成…) — 精选页随机听众没听过前集, "
                       "补半句口语解释 ('管理者提升效能一共五件工具'式)")
    # ③ 术语残留: 机械表命中 (出口闸应已替, 残留=闸漏) + rewrite_only 命中 (源头没避开)
    try:
        from app.services.compliance import load_listen_terms
        lt = load_listen_terms()
        _term_hits = [w for w in (lt.get("terms") or {}) if w in t]
        _rw_hits = [w for w in (lt.get("rewrite_only") or []) if w in t]
        if _term_hits or _rw_hits:
            out.append("听感术语残留: " + "/".join(_term_hits + _rw_hits)
                       + " — 说人话 (config/listen_terms.json)")
    except Exception:  # noqa: BLE001 — 词库坏不炸校验
        pass
    # ⑤ 叠词听感废句 (1103 S4): ABAB 白名单外 = 疑似口误/结巴 — 听感歧义=废句
    # (北斗星令#21); ep2「一个教授教授统计学」实锤。只报首个, 一稿一处即够修。
    for _ab in sorted(set(_REDUP_RE.findall(t))):
        if _ab not in _REDUP_WHITELIST:
            out.append(f"叠词听感废句: 「{_ab}{_ab}」疑似口误/结巴 — ABAB 叠词仅限"
                       "考虑考虑/研究研究式口语软化白名单, 名词叠用改单说")
            break
    # ⑥ 跨语梗直译 (1103 W6): 引号他/她对比句式 = 源语代词梗原样搬 — 他/她中文
    # 同音, 耳朵听不见这个梗 (外科医生把女孩叫成"他"实锤); 保案例换载体转译
    if re.search(r"(叫成?|称[之谓]为|喊成?)[\"“‘']他[\"”’']|(叫成?|称[之谓]为|喊成?)[\"“‘']她[\"”’']", t):
        out.append("跨语梗直译: 引号他/她对比是英文代词梗 — 中文同音, 听感上梗消失; "
                   "保案例换载体转译 (叫错名字/记不住人式中文信号)")
    return out


def resolve_series_word(book) -> str | None:
    """系列框架词解析 (1019 B1): 灵魂三问钦定 > 总纲族词多数检测 > None.

    检测兜底: 各集 roadmap(title/承上/启下) 两族词计数取多数 — 老书不补数据也自洽;
    None 时检查回退两族并存口径 (现行为), prompt 回退'单选一套'令。"""
    _soul = (getattr(book, "input_json", None) or {}).get("灵魂三问")
    if isinstance(_soul, dict):
        _w = str(_soul.get("系列框架词") or "").strip()
        if _w:
            return _w
    fa_hits: list[str] = []
    fb_hits: list[str] = []
    for e in (getattr(book, "episodes", None) or []):
        blob = str(getattr(e, "roadmap_json", None) or {}) + str(getattr(e, "title", None) or "")
        fa_hits += _FRAME_FAM_A.findall(blob)
        fb_hits += _FRAME_FAM_B.findall(blob)
    if fa_hits or fb_hits:
        # 1103 U: 族内取「计数声明」多数词 (数字≥三, 滤序数"上一件/下一件"), 不再
        # 硬编码五件 — 新总纲六件工具被钦定成五件 (ep7 说六件 vs 钦定五件打架实锤),
        # 数字跟书走; 无计数声明回规范词 (老书兼容)
        _is_a = len(fa_hits) >= len(fb_hits)
        _pool = fa_hits if _is_a else fb_hits
        _counting = [w for w in _pool if re.search(r"[三四五六七八九十\d]", w[:1])]
        return (max(set(_counting), key=_counting.count) if _counting
                else ("五步转型" if _is_a else "五件工具"))
    return None


def validate_script(text: str, target: float, book_title: str = "",
                    *, require_cta: bool = False, finale: bool = False,
                    series_word: str | None = None,
                    ) -> tuple[bool, list[str]]:
    """硬校验: 字数按目标时长换算 + 六标签完整 + 末段终点≈目标±10%.

    0907: 旧硬编码 2700-3000 按 600s 设计 — 老谭读书 300s 时正确长稿被判
    "字数不足"永远打回 (LLM 怎么写都过不了)。改为语速×target,
    带宽 -6%/+0% (宁短勿超)。
    0912: 语速 4.7→4.6 (2.5 说书音色实测锚, ep1 368s/ep5 422s 双证);
    1018 C4a: 4.6→SPEECH_RATE=5.0 (《定位》7 集 full_paragraph.wav 实测 median 4.974,
    旧锚偏慢 8%); 单带改三档 — 软带出带=进修复, 硬线=打回重写级, 平台包络=北斗星第5条。
    字数=弹性工具 (北斗星第3条), 带子存在只为逼 LLM 在板块预算内完成运营任务。
    并加车轱辘话检测 (论点级复读 + 近重复句) — 用户令: 超字数背后藏着同义反复。
    0913: require_cta — 老谭非收官集收尾段须含转发+收藏 CTA (系统结尾已缩为品牌句,
    漏写=这一集没有任何转发号召, 确定性打回让重试自己补)。
    1018 C4c: finale — 非收官集收尾段禁集数计数收口 (ep1 实锤"这7集一集一件工具…
    第7集装订"穿透提示词禁令; 系列导览归导览拍, CTA 规格④只许"第X件")。
    """
    text = strip_pin_marks_for_scan(text)  # 1103 W5: 钉标记截断段切片防御
    issues: list[str] = []
    body = _LABEL_RE.sub("", text or "")
    n = len(re.sub(r"\s", "", body))
    # 1018 C4a: 三档字数带 (软带→修复 / 硬线→重写级 / 包络=平台带保真); 文案保持"字数 N"前缀
    # (passes.issue_family/word_band_ok 的 `字数 (\d+)` 正则依赖)
    _lo, _hi, _hlo, _hhi = word_band(target or 240)
    # 1019 用户令① (字数执法降级): 超 5分半包络才算 — 超长只报 _WORD_ENV 上限;
    # 修复带/硬线上限停报。文案保留"超出"字样 — episode_gen 压缩 pass 靠它触发修复。
    # 1019 用户令② (时长松绑): 下限也停报 — 完播时长阈值不再约束稿子, 表达优先
    # (豆包重评 86 分制维度: 口播表达/逻辑起伏/人设/记忆点/专辑连贯, 无时长轴);
    # >3:00 平台门槛风险归人闸自查, 生成口 target 带闸 (PLATFORM_DURATION_BAND) 仍守。
    if n > _WORD_ENV[1]:
        issues.append(f"字数 {n} 超出5分半包络 {_WORD_ENV[1]} (目标{target:.0f}s → 硬伤级: 过5分半)")
    # 车轱辘话检测 (0912): ①近重复句 (字符 bigram 重叠 ≥65% 的句子对) ②高频复读词
    sents = [s.strip() for s in re.split(r"[。！？\n]", body) if len(s.strip()) >= 10]
    def _bg(s: str) -> set[str]:
        return {s[i:i + 2] for i in range(len(s) - 1)}
    _seen: list[tuple[str, set[str]]] = []
    _dup_examples: list[str] = []
    for s in sents:
        bg = _bg(s)
        for t, bt in _seen:
            if bg and bt and len(bg & bt) / min(len(bg), len(bt)) >= 0.65:
                # 0912: 原句对进 issue — 重试从盲改变点名改
                _dup_examples.append(f"「{t[:24]}」≈「{s[:24]}」")
        _seen.append((s, bg))
    if _dup_examples:
        issues.append("车轱辘话: 以下判断说了两遍, 删旧保新只留一说 — " + "; ".join(_dup_examples[:3]))
    # 8-gram 共现检 (0912 CTA撞衫实铮; 1019 B3 标定: 14 份实稿回放 52→14 — ①6→8:
    # 金句/锚母题 ≤7字含引号全误报, 金句复读+同锚变奏是设计特性(A6); ②剥引号再扫:
    # 引号+标点垫窗 ("我解决什么"，=8字) 让母题在任何固定阈值漏网, 剥后母题≤7字自然消,
    # 整句真重复与 CTA撞衫原型 "转给一个正在死磕"=8字 仍全抓):
    # 任意两句共享 ≥8 连续非引号字 = 复读; 比句级 bigram 重叠更稳
    # 0913 修: 书名滑窗白名单 — 书名合法提及2次, 其 6字滑窗碎片 (BO的内容战…)
    # 曾各算一次"多处出现"三连误报 (ep2-5 实稿句级近重复实为 0, A/B/C 参数对照证清白)
    _title = re.sub(r"[《》\s]", "", book_title or "")
    _gram: dict[str, int] = {}
    _gram_dups: set[str] = set()
    for si, s0 in enumerate(sents):
        s = s0.replace("“", "").replace("”", "")  # 剥引号: 直引锚/金句母题复读合法
        for k in range(len(s) - 7):
            g = s[k:k + 8]
            # 剥书名号再比对 — 「《HBO的内」这类带《前缀的滑窗也是书名碎片
            if _title and re.sub(r"[《》]", "", g) in _title:
                continue
            if g in _gram and _gram[g] != si:
                _gram_dups.add(g)
            elif g not in _gram:
                _gram[g] = si
    if _gram_dups:
        issues.append("复读段: 「" + "」「".join(sorted(_gram_dups)[:3]) + "」出现多处 — 同句/同号召只留一处")
    # 0913 反套路扫描 (ban_list 同源, 确定性): 打数字互动/指定收件人转发/预告形容词
    # 1103 W: 打N到M 打分区 / 打一遍 量词是评分动作不是评论钩, 排除 (ep2 两连误报实锤)
    _ban_re = re.compile(r"[打扣]\s?[1一2二3三](?!\s?[到至\-—遍个回趟次场])|转给那个[^，。！？]*的人|下一集更[冷狠劲爆猛]")
    _ban_hits = sorted(set(_ban_re.findall(text or "")))
    if _ban_hits:
        issues.append("反套路违规 (ban_list): " + " / ".join(h.strip() for h in _ban_hits[:4])
                      + " — 打数字改共鸣问句/转发送理由/预告用料内悬念")
    # 0928 归因句配额 (用户实锤: ep2 六处"书里写"起手成口头禅 — 讲的就是这本书,
    # 无须反复挂牌): 直引锚段处归因保留, 其余转述变奏 (校验器同步扫描)
    _attr = re.findall(r"书里(?:还写|写|说|警告|提出|给了|强调|指出|举例)", text or "")
    if len(_attr) > 3:
        issues.append(f"归因句堆叠: 「书里写/说/警告」类起手 {len(_attr)} 处 (>3) — 本节目讲的就是"
                      "这本书, 除直引锚段外禁用'书里写'起手; 转述变奏: 作者在书里举的那个例子 / "
                      "书里那位董事长 / 按作者的诊断 / 这在书里叫…")
    # 0928 内部黑话扫描: 管线词禁入播稿 (判定钉/反馈钉实锤渗稿) — 说人话
    # 1001 补: 评论钩/微行动 (ep5 "评论钩留给你：" 被念出来实锤 — 注入层术语
    # 被模型当台词回写); 行动册/口诀是观众面词汇不禁
    # 1126 补: 受众两层规则用语 (ep3「本质同构」/ ep2「保护焦虑同构」实锤)
    _jargon_re = re.compile(r"判定钉|反馈钉|铁证钉|证据钉|金句钉|指向陈述|收口句式|论证骨架|案例库|料仓|评论钩|微行动|闲话层|下集留个悬念|下集预告|本质同构|机制同构")
    _jargon_hits = sorted(set(_jargon_re.findall(text or "")))
    if _jargon_hits:
        issues.append("内部黑话渗稿: " + "/".join(_jargon_hits)
                      + " — 管线词说人话 ('判定钉'→'就问一句: 不做会有什么后果'式直给)")
    # 1019 纯听听感三查 (精选页随机听众): 框架词自解释/计数混用/术语残留
    issues += _listen_feel_issues(text or "", series_word=series_word)
    # 1018 用户令: 评论引导禁贬收藏 — "收藏夹吃灰"式梗以"存而不用"为晒点, 讽刺收藏
    # 行为=降收藏率, 与互动链 (收藏>评论>点赞) 相悖 (ep2 回顾段实锤)
    _deval = re.search(r"收藏夹?吃灰|存了[^。！？\n]{0,10}(才翻|没看|不看|没用|没翻)", text or "")
    if _deval:
        issues.append(f"评论钩贬收藏: 「{_deval.group(0)}」— 报到晒点须是在用/用了/卡在哪, "
                      "禁以'收藏了没用'为梗 (讽刺收藏=降收藏率, 互动链收藏>评论)")
    # 1018 v3 (17集仅2条真实评论实锤): 钩≠邀请 — 平台词/邀请令只占字数催流失, 全禁。
    # 老谭线 (require_cta=True) 执法; 转发/收藏 CTA 不用这些词, 不受影响。
    if require_cta:
        _invite = re.search(r"评论区|留言区|留言|打在评论|扣[个一下]\s?[1一2二]|报个到|来杠|教教我|立个\s?flag|打卡",
                            text or "")
        if _invite:
            issues.append(f"硬邀请无效: 「{_invite.group(0)}」— 钩≠邀请, 痒点句本身即钩; "
                          "平台词只占字数催流失 (17集2评论实锤), 全稿禁写")
        # 1:30 法则在场闸: 主互动转化位=回顾段末痒点句 — 须含 面向观众的问句(带"你"带"？")
        # 或 对号断言标记; 缺位=1:30 战区空防 (用户互动决策全在前90s完成)
        _m_rev = re.search(r"【\d+-\d+秒｜回顾\+引入】(.*?)(?=【|\Z)", text or "", flags=re.S)
        _rev_seg = _m_rev.group(1) if _m_rev else ""
        _has_itch = (bool(re.search(r"你[^。！？\n]{0,30}？", _rev_seg))
                     or bool(re.search(r"你身边|你组里|你老板|你是不是|你上次|你是第几|第几年|暗规律|办公室里", _rev_seg))
                     or bool(re.search(r"我(第一次|那年|当年|第[一二三四五六七八九十\d]+年)[^。！？\n]{0,40}(才|才看|明白|看破|练|熬)", _rev_seg)))
        if not _has_itch:
            issues.append("1:30战区缺痒点钩 — 回顾段末须有面向观众的对号问句/断言 "
                          "(对号断言/自曝镜像/时机叩问/反差留白四型; 用户互动决策全在前90s完成)")
        # 1018 视听一致 (用户令: 画面无表格): 口播禁开"表"的视觉支票 — 交付物口径=口诀/
        # 问话/三句话 (字幕可承载); "这张表"式指称与《…表》工具名 = 画饼 (定位系列全量实锤)
        _tbl = re.search(r"表格|(这张|那张|一张|哪张)[^，。！？\n]{0,8}表|《[^》]{2,14}表》", text or "")
        if _tbl:
            issues.append(f"视听不一致·表: 「{_tbl.group(0)}」— 画面无表格, 口播禁用'表'指称工具 "
                          "(改'这套问话/这三句/这条口诀'; 工具命名不带表)")
    # 1018: 控制符/时序标记渗稿 (定位 ep5 上线实锤: '-0.3s-A：' 被 TTS 念出);
    # 1103 W2: -Xs- 后贴汉字/标点 = 合法手写气口 (ep2 "可核心的会-0.3s-从不叫你"
    # 听感手术实锤), 后贴 ASCII = 时序/选项标记才拦
    _ctrl = re.search(r"-\d+(?:\.\d+)?s-(?![一-龥，。！？；、\s]|$)"
                      r"|\|\d+(?:\.\d+)?s\||【?A/B?选项", text or "")
    if _ctrl:
        issues.append(f"控制符渗稿: 「{_ctrl.group(0)}」— 时序/选项标记禁入口播稿 (TTS 会念)")
    # 1103 S4: Markdown 星号残留 (阻断) — 同上 TTS 会念先例 (ep2 ** 错位对 3 处实锤);
    # 生成线/清洗线双剥 (含全角＊) 后仍残留 = 旁路渗入, 阻断级
    if "*" in (text or "") or "＊" in (text or ""):
        issues.append("Markdown星号残留(阻断): 星号会被TTS念出 — 口播稿无合法星号用途 "
                      "(生成/清洗线已剥, 残留=旁路渗入; 修稿保存复检清零)")
    # 1018 C2 书名错写闸 (R1): 书名提及只许 全名 或 冒号前主名; 与真名用字重叠
    # ≥0.5 的意译名 (《被信任的专业顾问》vs《值得信赖的顾问》— fdopen 无书名字段
    # 意译实锤, 字集重叠 4/7=0.57) → 打回。工具名/他书引用与真名字集重叠低, 不误伤。
    _t_full = re.sub(r"[《》\s]", "", book_title or "")
    if _t_full:
        _t_main = re.split(r"[：:]", _t_full)[0]
        _t_chars = set(_t_full)
        for _nm in set(re.findall(r"《([^《》]{2,24})》", text or "")):
            _mm = re.sub(r"\s", "", _nm)
            if _mm == _t_full or _mm == _t_main:
                continue
            if len(_mm) >= 4 and len(set(_mm) & _t_chars) / min(len(set(_mm)), len(_t_chars)) >= 0.5:
                issues.append(f"书名错写: 《{_nm}》≠《{book_title}》— 提及只许全名或主名"
                              f"《{_t_main}》(拐棍稿书名以提示词顶部为准)")
    # 0913 CTA 集间差异化: 老谭非收官集 — 收尾段须有按本集秘籍现造的转发+收藏 CTA
    # (固定结尾已缩为品牌句, 漏写=这集没有转发号召; 打回后重试在收尾段自补)
    if require_cta:
        _m_tail = re.search(r"【\d+-\d+秒｜总结\+下期预告】(.*)", text or "", flags=re.S)
        _tail_seg = _LABEL_RE.sub("", _m_tail.group(1)) if _m_tail else ""
        if not re.search(r"转给|转发", _tail_seg):
            issues.append("收尾段缺转发CTA — 收尾段末须写转发号召(对象/理由挂钩本集秘籍, 系统结尾不再带)")
        if not re.search(r"收藏|留到|存下|翻出来", _tail_seg):
            issues.append("收尾段缺收藏CTA — 收藏须给场景理由(何时翻出来用本集工具)")
        # 1018 C4c 计数收口闸 (北斗星2): 非收官集收尾段禁集数计数收口 — 三窄 pattern
        # (校准锚 ep1"这7集一集一件工具…第7集装订"); "下一集/下集"预告与"第X件"CTA 不误伤。
        if not finale and _tail_seg:
            _cnt = (re.search(r"[一二三四五六七八九\d]\s*集一集一件", _tail_seg)
                    or re.search(r"第[一二三四五六七八九\d]\s*集[^。！？\n]{0,20}(装订|集齐|拼完|行动册)", _tail_seg)
                    or re.search(r"(全|整)(套|部)[一二三四五六七八九\d]\s*集", _tail_seg))
            if _cnt:
                issues.append(f"收尾计数收口: 「{_cnt.group(0)}」— 非收官集收尾禁集数计数收口; "
                              "系列导览归导览拍, 系列感用'第X件工具'式 (收官集由系统结尾注入)")
    labels = _LABEL_RE.findall(text or "")
    names = [x[2].strip() for x in labels]
    for _a, _b, name in _LABEL_BASE:
        if name not in names:
            issues.append(f"缺标签【{name}】")
    if labels:
        end = max(int(b) for _a, b, _n in labels)
        if abs(end - target) > target * 0.1:
            issues.append(f"末段终点 {end}s 偏离目标 {target:.0f}s ±10%")
    return (not issues, issues)


# ── 1126 宪法配套闸 (提示级: 文案不带「(阻断)」→ 进问题单给人看, 不拦确认, 不触发生成
# 重试; 口径与校准见 docs/design/拆书口播宪法梳理-1126.md)。宪法里标了「硬闸」的条目此前
# 有四条无闸, ep3 实锤全漏: 全篇不提书名 / 三个拆解段只写了规格的一半 (137/196/187 对
# 305/305/165) / 工具名写「四步」正文只有三步 / 下集预告是陈述句还插在 CTA 中间 ──
_CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_STEP_RE = re.compile(r"第([一二两三四五六七八九十])\s*(?:步|问|招|档|条|关|灯)")
_TITLE_MARK_RE = re.compile(r"[《》\s]")


def _label_segments(text: str) -> list[tuple[int, int, str, str]]:
    """按时间标签切片 → [(起秒, 止秒, 段名, 段正文)]; 首个标签前的前导文本不计。"""
    out: list[tuple[int, int, str, str]] = []
    marks = list(_LABEL_RE.finditer(text or ""))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((int(m.group(1)), int(m.group(2)), m.group(3).strip(), text[m.end():end]))
    return out


def constitution_issues(text: str, *, book_title: str = "", target: float = 0,
                        ep_index: int = 0, is_finale: bool = False) -> list[str]:
    """单稿可判的宪法四查 (书名落位 / 段欠写 / 步数对账 / 预告问句)。

    段欠写口径: 段字数 < 段秒数×SPEECH_RATE×0.6 (规格 ≥100 字的段才查; 总字数下限 1019
    用户令已停报, 这里补的是「哪一段空了」— 总数够也可能教学段写不满)。
    步数对账: 工具名里的「N步」须等于正文步骤路标 (第X步/第X问…) 的个数; 正文不用编号
    路标 (先/再/最后式) 则不判。"""
    issues: list[str] = []
    text = strip_pin_marks_for_scan(text or "")
    segs = _label_segments(text)
    flat = _TITLE_MARK_RE.sub("", text)
    title = _TITLE_MARK_RE.sub("", book_title or "")
    # ① 书名落位: 全片 ≥2 处, 首处落在止秒 ≤60 的段落内 (引入段价值锚句)
    #    豁免: 首集只报书名一次 (报书名拍), 收官集书证降为注脚 (处数与位置都不查)
    if len(title) >= 2 and segs and not is_finale:
        n = flat.count(title)
        first = next(((a, b, name) for a, b, name, body in segs
                      if title in _TITLE_MARK_RE.sub("", body)), None)
        if n == 0:
            issues.append(f"书名缺席: 全片未出现《{book_title}》(全片至少两处, 首处须在前60秒的段落内)")
        elif n < 2 and ep_index != 1:
            issues.append(f"书名仅 {n} 处: 《{book_title}》全片须至少两处")
        if first and first[1] > 60:
            issues.append(f"书名首现晚于60秒: 首现在「{first[2]}」({first[0]}-{first[1]}秒) — "
                          "首处须落在止秒≤60的段落")
    # ② 段欠写 (收官集的回顾段按设计压到最短, 不查)
    under: list[str] = []
    for a, b, name, body in segs:
        if is_finale and "回顾" in name:
            continue
        spec = (b - a) * SPEECH_RATE
        got = len(re.sub(r"\s", "", body))
        if spec >= 100 and got < spec * 0.6:
            under.append(f"{name}{got}/规{spec:.0f}")
    if under:
        issues.append("段欠写: " + "、".join(under) + " (字数=段秒数×5的六成以下; 教学段写不满=浅)")
    # ③ 步数对账 (《…》≥2字, 排除书名)
    for name in set(re.findall(r"《([^》]{2,14})》", text)):
        if title and (title in name or name in title):
            continue
        m = re.search(r"([一二两三四五六七八九十])步", name)
        if not m:
            continue
        declared = _CN_NUM.get(m.group(1))
        steps = set(_STEP_RE.findall(text))
        if declared and steps and len(steps) != declared:
            issues.append(f"步数不符: 工具名《{name}》写「{m.group(1)}步」, 正文只有 {len(steps)} 个"
                          "步骤路标 — 承诺几步就列几步")
    # ④ 预告=悬念问句且贴尾 (ep1 走导览拍、收官集无预告, 均不查)
    if ep_index != 1 and not is_finale and segs:
        lines = [ln.strip() for ln in segs[-1][3].split("\n") if ln.strip()]
        content = [ln for ln in lines if ln not in _INJECTED_LINES and not ln.startswith("我是老谭")]
        last = content[-1] if content else ""
        if not (last.startswith(("下一集", "下集", "下期")) and "？" in last):
            issues.append("预告非问句或未贴尾: 末尾内容行须是「下一集…？」式悬念问句 (贴着品牌句) — "
                          f"现: 「{last[:24]}」")
    return issues


# ── 1126 场面密度两查 (提示级): 对白场面 / 列表口播 — 修「案例是摘要不是场面」的稿感病 ──
# 对白场面: 说动+冒号 或 ≥8 字引语 (7 集校准: 惊吓引号「紧急」「好人没好报」≤6 字不入尺;
# 40 字内命中聚一次 — 「他说：“……”」动词+引语只算一个场面)。
# 阈值 ≥2 (工具集): ep2 棒球故事 0 对白 / ep4 全断言 1 处中镖; ep3 手写稿 4 / ep6 披外套
# 4 过线 — 全片唯一像「人话」的段落恰是书里自带对白的段落, 这就是判词。
# 列表口播: 单段 ≥4 条「第X代/象限/层/类…」知识路标连发 (ep5 实锤: 四代+四象限矩阵
# 靠耳朵架不住, 镜像律同族); 工具路标 第X问/步/招/关/灯/件 排除 (步数对账闸管辖, 宪法
# 要求列全); 「第一句/第二句」引语分立是宪法规定框架, 不在类内, 天然不误伤。
_SCENE_DIAL_RE = re.compile(r"[问道说答喊骂斥劝催嘀咕]：|“[^”]{8,}”")
_SCENE_LIST_RE = re.compile(r"^第[一二两三四五六七八九十]+(?:代|象限|层|类|条|桶|格|型|阶段)")


def scene_issues(text: str, *, ep_index: int = 0, is_finale: bool = False) -> list[str]:
    """场面密度两查 (1126, 提示级): 对白场面 ≥2 (工具集) / 单段知识路标 <4 条。

    ep1 (导览集) 与收官集 (装订集型, 无案例场面义务) 豁免对白尺; 列表尺全集合用。
    """
    issues: list[str] = []
    text = strip_pin_marks_for_scan(text or "")
    if not text:
        return issues
    if ep_index > 1 and not is_finale:
        marks = [m.start() for m in _SCENE_DIAL_RE.finditer(text)]
        moments = 0
        for i, p in enumerate(marks):
            if i == 0 or p - marks[i - 1] > 40:
                moments += 1
        if moments < 2:
            issues.append(f"场面密度: 全片对白场面仅 {moments} 处 — 案例是摘要流 (只有结论没有场面); "
                          "至少 2 处「谁+对白+转折」的真人场面 (书里自带对白的段落优先直接演)")
    for a, b, name, body in _label_segments(text):
        n = sum(1 for ln in body.split("\n") if _SCENE_LIST_RE.match(ln.strip()))
        if n >= 4:
            issues.append(f"列表口播: 「{name}」连发 {n} 条编号知识路标 — 矩阵/清单靠耳朵架不住 "
                          "(镜像律: 连排30秒纯条目=死亡谷), 砍到 3 条内或翻成场景")
    return issues


# 黄金三秒钩子落位闸正交化用: 剥空白与常见标点 (弯直引号/破折号/省略号)
_STRIP_RE = re.compile(r"[\s，。！？、：；⋯…·—\-“”\"'‘’]")


def hook_position_issues(text: str, hook_ref: str) -> list[str]:
    """黄金三秒钩子落位闸 (1018 C4c, 北斗星1/3 — tier-1 吸粉零执法补位)。

    工具集/收官集: 路线图「黄金三秒钩子」的断言头 (剥标点后前 12 字) 须出现在
    钩子段 (首标签段) 前 150 字内 — 开段即出, 留存 3s 法则。ep1 豁免 (拼装式开局
    六拍+打字卡扛前 3 秒; ep1 旧实锤: 痛点钩子埋到 ~25s 处无人管)。
    1018 钩子结构三律 (用户令, ep2-6 适用): ①首句疑问式 ②30s 内答案锚。
    1212 病灶①修订: 三律①作废 (「为什么说，」问壳 ep3-6 四连照抄=房式腔) —
    断言头直出即可 (问句断言皆可, 落位由上面主查管), 禁统一问壳开头。
    """
    text = strip_pin_marks_for_scan(text)  # 1103 W5: 钉标记截断段切片防御
    h = _STRIP_RE.sub("", hook_ref or "")[:12]
    if len(h) < 6:
        return []
    issues: list[str] = []
    marks = list(_LABEL_RE.finditer(text or ""))
    if len(marks) < 2:
        return []
    seg = _LABEL_RE.sub("", text[marks[0].end():marks[1].start()])
    head = _STRIP_RE.sub("", seg)[:150]
    if h not in head:
        issues.append(f"黄金三秒钩子未落位: 「{(hook_ref or '')[:18]}」未出现在钩子段前150字 — "
                      "钩子断言须开段即出 (留存3s法则, 北斗星tier-1)")
    # ① 1212 病灶①: 问壳禁令 (原「首句疑问式」检查作废) — 「为什么说，/所以说，」
    #    套壳开头每集照抄 = 房式腔; 断言/问句皆可, 问壳本身零信息量
    _hk_first = next((l.strip() for l in seg.split("\n") if l.strip()), "")
    _m_shell = re.match(r"^(为什么说|所以说)[，,]?", _hk_first)
    if _m_shell:
        issues.append(f"钩子问壳: 首句「{_hk_first[:24]}」用了统一问壳「{_m_shell.group(0)}」— "
                      "ep3-6 四连照抄=房式腔; 断言头直出 (路线图钩子本就是断言体) "
                      "或按本集题材现造开场")
    # ② 30s 答案锚: 只提问不给期待, 30秒处耐心耗尽必划走 — 钩子段+回顾段内须明说
    # 答案这集就给、给什么形态 (ep2 旧稿实锤: 答案 56s 后才来, 留存跑 80%)
    _m_rev = re.search(r"【\d+-\d+秒｜回顾\+引入】(.*?)(?=【|\Z)", text or "", flags=re.S)
    _zone = seg + (_m_rev.group(1) if _m_rev else "")
    if not re.search(r"答案|拆成|拆给你|判定刻度|这集(就|给|拆)", _zone):
        issues.append("30秒无答案锚 — 钩子段/回顾段内须明说答案这集就给、给什么形态 "
                      "('这集把答案拆成三个判定刻度'式); 只戳痛不给期待, 30秒处耐心耗尽必划走")
    # ③ 开环回扣 (1103 S2): 钩子承诺句式 (答案藏在/后面揭晓/看到最后) → 回顾段之后
    # 须显式回扣 — 只承诺不兑现=开环烂尾。ep2 实锤: "答案藏在书里一句话里"全篇未揭晓。
    # 与②答案锚互补: 锚管"给了期待", 回扣管"兑现了"。
    if re.search(r"答案藏在|答案就在|后面揭晓|结尾揭晓|看到最后", seg):
        _rest = text[marks[1].start():] if len(marks) > 1 else ""
        if not re.search(r"就是(?:开头|前面|刚才).{0,12}那句|开头说的|开头那(?:一)?句|回到开头", _rest):
            issues.append("钩子开环未回扣: 钩子承诺「答案/揭晓」全篇未兑现 — "
                          "承诺句须在后文显式回扣 ('就是开头那句…'式), 开环烂尾伤复听")
    return issues


def source_context(book: BookProject, cap: int = 12000) -> str:
    """L0 来源上下文: 精华/原书章节摘要 (cap 内), 无来源返回空串."""
    if not book.source_path:
        return ""
    try:
        parsed = read_book(book.source_path)
    except Exception as exc:
        logger.warning("[book] L0 读取失败 %s: %s", book.source_path, exc)
        return ""
    parts, used = [], 0
    for ch in parsed["chapters"]:
        if used >= cap:
            break
        take = ch["text"][: max(500, cap - used)]
        parts.append(f"【{ch['name']}】{take}")
        used += len(take)
    return "\n".join(parts)


# ── 中国品牌案例闸 (0926 硬核层; 0930 自 episode_gen 迁入 — passes.py 共用) ──
# 0926 硬核层: 中国品牌案例词典 (案例库名 + 公共品牌兜底) — 硬指标确定性闸用
_ZH_BRANDS_BASE = {"美团", "饿了么", "百度外卖", "蒙牛", "伊利", "滴滴", "快的",
                   "加多宝", "王老吉", "娃哈哈", "非常可乐", "拼多多", "元气森林",
                   "瑞幸", "小米", "华为", "比亚迪", "蜜雪冰城", "农夫山泉", "京东", "淘宝"}

_ZH_BIGTECH = {"字节", "字节跳动", "腾讯", "阿里", "阿里巴巴", "蚂蚁", "华为", "美团",
               "京东", "小米", "百度", "拼多多", "网易", "比亚迪", "宁德时代", "大疆",
               "快手", "抖音", "滴滴", "携程", "顺丰", "B站", "哔哩哔哩"}
_JUDGE_WORDS = ("伟大", "神话", "奇迹", "传奇", "碾压", "吊打", "衰落", "没落", "败局",
                "塌房", "翻车", "救星", "罪人", "英雄", "帝国", "最强", "最牛", "完败", "垃圾")
# 1212 口播化扩表: 报道(「媒体当年报道过」)/新闻(「上过新闻」)/书里(「书里写了海尔…」
# = 引用本书也是合法信源) — 闸只查首提句, 假阳性面极小; 论文腔整句开头由 _PAPER_OPEN_RE 另查
_QUALIFIER_TOKS = ("公开报道", "公开资料", "当年", "早期", "对外披露", "披露", "财报",
                   "公开信", "访谈", "传记", "官方", "报道", "新闻", "书里")
# 1212 病灶⑤: 论文腔护身符 — 提示词范例「公开报道、当年对外披露，海尔1985年…」被逐集
# 照抄 (ep2/ep5 实锤), 信源限定词写成了书面语整句开头 = 听感上是念论文。闸只认功能
# (句内有信源标记), 表面形态必须口播化 (这事当年媒体就报过 / XX早期有个规矩 / 财报里披露过)。
_PAPER_OPEN_RE = re.compile(r"^(据)?(公开报道|公开资料|公开信息|当年对外披露)[，,：:、显示披露]")
# 案例引入句特征词: 首提大厂只有落在"讲它做了什么"的句子里才要求限定词 —
# 平台自指("在抖音上刷到")/生活动作("点个美团外卖")不带这些词, 天然豁免
_CASE_INTRO_RE = re.compile(r"推行|推出|提出|实行|宣布|做法|战略|打法|文化|制度|组织|内部|曾经|起家|发家|转型|改革")
_HYPO_HEAD_RE = re.compile(r"你|如果|假如|假设|要是|想象")   # 品牌前提及=假设句非案例
# 1019 北斗星第8条: 案例时间铁律 — 2010 线立律; 同日用户放宽为 **2020 线** (距今6年
# 沉淀期, 2020 前事件已公知化), 2021+ 全禁
_RECENT_YEARS_RE = re.compile(r"(?:202[1-9]|20[3-9]\d)年")


def _zh_brands(book_title: str = "") -> set[str]:
    out = set(_ZH_BRANDS_BASE)
    try:
        from app.services.book_service.l0 import _l0_dir as _l0d
        # 1019 一案一库: 词典并入本书库 — 提名案例 (海底捞式) 入库即受口径/废稿闸管
        _bk = _l0d(book_title)
        for _bp in (_bk / "案例库-本书.json", _bk.parent / "案例库.json"):
            if not _bp.exists():
                continue
            for c in (json.loads(_bp.read_text(encoding="utf-8")).get("cases") or []):
                if c.get("region") == "global":
                    continue   # 0926 修: 海外案例名 (安飞士/赫兹) 入词库会让闸误判
                for _tok in re.split(r"对|和|vs|与|:|（|\(", str(c.get("name") or "")):
                    if len(_tok.strip()) >= 2:
                        out.add(_tok.strip())
    except Exception:  # noqa: BLE001 — 词典缺库不炸校验
        pass
    return out


def _zh_brand_case_issues(text: str, book_title: str = "") -> list[str]:
    """0927 案例口径三则闸 (确定性, 可修级): 判词贴品牌=评企业; 大厂首提句有案例
    动词而无信源限定词; 品牌与2021+年份同句=违2020线 (1019 北斗星第8条,
    原2024+近两年带); 1212 增两面 — 护身符腔 (信源限定写成论文腔整句开头) /
    收口旧句式 (印证了书中观点) — 全部可通过换措辞/加限定词/换案例修复,
    与零中国案例废稿闸同函数族返回."""
    issues: list[str] = []
    brands = _zh_brands(book_title) | _ZH_BIGTECH
    sents = [s for s in re.split(r"[。！？!?\n]+", text or "") if s.strip()]
    for s in sents:
        for w in _JUDGE_WORDS:
            i = s.find(w)
            if i < 0:
                continue
            if any(b in s[max(0, i - 10):i] or b in s[i + len(w):i + len(w) + 12]
                   for b in brands):
                issues.append(f"案例口径违规(不评企业): 判词'{w}'贴着品牌名 — 只描述管理动作"
                              "+它印证的书本观点, 禁评企业伟大/失败/强弱")
                break
    for b in sorted(_ZH_BIGTECH):
        s = next((x for x in sents if b in x), None)
        if not s or any(q in s for q in _QUALIFIER_TOKS):
            continue
        head = s[:s.find(b)]
        if _HYPO_HEAD_RE.search(head) or not _CASE_INTRO_RE.search(s):
            continue
        issues.append(f"案例口径违规(限定词): 首次引入大厂'{b}'的句子缺信源限定词 — 口播化带出, "
                      "如「这事当年媒体就报过」「海底捞早期有个规矩」「财报里披露过」")
    # 1212 病灶⑤: 论文腔护身符 (提示词旧范例被逐集照抄的表面形态) — 信源功能不变,
    # 整句开头必须是口播 (ep2「公开报道、当年对外披露，海尔…」/ ep5「公开报道显示，华为…」实锤)
    for s in sents:
        if _PAPER_OPEN_RE.match(s.strip()) and any(b in s for b in brands):
            issues.append(f"护身符腔(论文腔开头): 「{s.strip()[:26]}」— 信源限定词禁写成书面语整句开头, "
                          "口播化带出 (这事当年媒体就报过 / XX早期有个规矩 / 财报里披露过)")
            break
    # 1212 病灶⑤: 收口旧句式「印证了书中观点」— 1126 已改收口句池按集轮换, 残留=模型自抄
    for s in sents:
        if re.search(r"印证了?书中观点", s):
            issues.append(f"收口旧句式: 「{s.strip()[:26]}」— 「印证了书中观点」每集照抄=同质化, "
                          "收口用附加指令给的「本集收口句」, 其余位置换成自己的说法")
            break
    for s in sents:
        if _RECENT_YEARS_RE.search(s) and not _HYPO_HEAD_RE.search(s) \
                and any(b in s for b in brands):
            issues.append("案例口径违规(2020线): 品牌案例与2021年后年份同句 — 案例时间铁律"
                          "只用2020年前大量公开报道事件, 换已沉淀的公知商业史案例")
            break
    return list(dict.fromkeys(issues))


def _zh_brand_issues(text: str, book_title: str = "") -> list[str]:
    """工具集硬指标 (ep2 多连实锤, 宪法/注入/编辑层皆可丢) + 案例口径三则 (0927):
    零中国品牌=废稿级; 口径违规=可修级 — 同闸返回, 首稿/重试/仲裁/注入四执法点齐查."""
    issues: list[str] = []
    if not any(b in text for b in _zh_brands(book_title) | _ZH_BIGTECH):
        issues.append("缺中国品牌案例视角 (每集硬指标): 须 ≥1 个中国品牌案例 (正面/反面/格局均可) — "
                      "案例库概念匹配优先, 无匹配则按铁律提名 (A股/港股绝对龙头+2020年前大量公开"
                      "报道事件, 只用公知口径骨架); 零中国案例=废稿")
    return issues + _zh_brand_case_issues(text, book_title)
