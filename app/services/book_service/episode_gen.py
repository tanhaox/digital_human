# -*- coding: utf-8 -*-
"""拆书步骤 5 — 逐集生成 (创作层 + 编辑层两层契约) + 确认 + 级联重跑.

拆包自 orchestrator.py , 函数体原样搬运零行为变更.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.models import BookProject, Episode, Script
from app.models.base import _now
from app.services.book_service import passes as passes_mod
from app.services.book_service.creation_common import (
    _WORD_ENV,
    PLATFORM_DURATION_BAND,
    SPEECH_RATE,
    _llm,
    _parse_json,
    _scan_occult_quotes,
    _zh_brand_issues,
    concept_coverage_issues,
    derive_breakdown_steps,
    elastic_labels,
    ep1_opening_order_issues,
    fallback_base,
    fandeng_opening_issues,
    hook_position_issues,
    persona_anchor_issues,
    persona_identity_ending,
    section_flow_issues,
    source_context,
    typing_card_issues,
    validate_script,
    word_band,
)
from app.services.book_service.creation_steps import _l0_facing
from app.services.book_service.distiller import load_book_rules
from app.services.llm_service import _load_prompt_template
from app.services.book_service.creation_common import resolve_series_word
from app.services.prompt_guard import TRUST_DECL, wrap_source

logger = logging.getLogger(__name__)

__all__ = ["generate_episode", "confirm_episode", "rerun_cascade"]

# 2026-08-23: 编辑层口语化 — 生成层专注创作, 编辑层专职改口语 (身份激活真人口播语感).
# 两层契约: 创作层用 ⟦⟧ 标记原书原话 → 编辑层见标记一字不改 → 输出清标记.
_QUOTE_MARK_RE = re.compile(r"⟦(.*?)⟧")



def _relations_block(book: BookProject) -> str:
    """facing-relations 注入 : 跨章人物图谱 + 概念论证位置 + 作者意图.

    解决 L0 理解欠缺: 獾是谁/核心框架/全书意图 — 逐集生成不再靠猜.
    """
    try:
        from app.services.book_service.l0 import _l0_dir
        p = _l0_dir(book.book_title) / "facing" / "facing-relations.json"
        if not p.exists():
            return ""
        r = json.loads(p.read_text(encoding="utf-8"))
        lines: list[str] = []
        chs = r.get("characters") or []
        if chs:
            lines.append("【本书人物关系 · 首次出现须用此身份介绍】")
            for c in chs:
                lines.append(f"- {c.get('name', '')}：{c.get('identity', '')}（{c.get('relation_to_hero', '')}）。"
                             f"{str(c.get('role_in_book', ''))[:50]}")
        cr = r.get("concept_roles") or []
        if cr:
            lines.append("【核心概念 · 论证位置】")
            for c in cr:
                lines.append(f"- {c.get('name', '')}（{c.get('position_in_argument', '')}）："
                             f"{str(c.get('why_important', ''))[:50]}")
        ai = r.get("author_intent") or {}
        if ai:
            lines.append(f"【作者意图】核心问题：{ai.get('core_question', '')}；"
                         f"框架：{str(ai.get('framework', ''))[:70]}；读者转变：{str(ai.get('reader_journey', ''))[:50]}")
        return "\n" + "\n".join(lines) + "\n" if lines else ""
    except Exception:
        return ""


def _douban_block(book: BookProject) -> str:
    """豆瓣真实读者反应注入 .

    ⚠️ 用户验收发现参与生成后"不对味儿" — 豆瓣读者语言风格渗入稿子, 冲淡书本身的
    讲述语感. 数据保留 input_json.douban (爬虫/落库/前端展示不回滚), 仅停止注入逐集生成;
    待重新设计使用方式 (如仅槽点规避/人工参考) 后再启用: 删掉下方 early-return 即恢复.
    """
    return ""
    d = (book.input_json or {}).get("douban") or {}
    if not d:
        return ""
    lines: list[str] = ["【豆瓣真实读者反应 · 共鸣/槽点/深度】"]
    for c in (d.get("comments") or [])[:6]:
        lines.append(f"- [短评{c.get('votes', 0)}赞] {str(c.get('text', ''))[:60]}")
    for v in (d.get("reviews") or [])[:2]:
        lines.append(f"- [书评·{v.get('votes', 0)}有用]《{v.get('title', '')}》{str(v.get('summary', ''))[:80]}")
    lines.append("读者槽点(康复太快/对读过的太浅/结局现实)做稿时规避或回应, 不硬拗。")
    return "\n" + "\n".join(lines) + "\n"


def _rm_hint(ep) -> str:
    """roadmap 秘籍+钩子+数据钉摘要 (喂樊登讲故事)."""
    rm = ep.roadmap_json or {}
    parts = [str(rm.get("本集秘籍") or "")]
    if rm.get("黄金三秒钩子"):
        parts.append(f'钩子方向: {rm["黄金三秒钩子"]}')
    if rm.get("数据锚点"):
        parts.append(f'数据: {rm["数据锚点"]}')
    if rm.get("贯穿人物"):
        parts.append(f'人物线: {rm["贯穿人物"]}')
    return "; ".join(x for x in parts if x)


def _strip_for_series_feed(t: str) -> str:
    """ep1 大钩子喂 2-5 稿前清洗 (0912 用户令: 标签行是废话且带偏 ep1):
    ① 剥「回顾+引入」整节 — 该节 recap 的是 ep1 自己, 循环喂入;
    ② 剥「总结+下期预告」整节 (恒为末段) — 下期预告=单集转场件会带偏系列级导览,
       总结=拆解段复述, 尾部还各带一份 CTA (喂4份=CTA撞衫源);
    ③ 剥六段弹性标签行 (【0-11秒｜钩子】等) — 纯结构噪声, 挤占 1400 字预算,
       且 2-5 的时段划分与 ep1 自己的标签表冲突, 诱发格式模仿;
    ④ 防御剥尾部 coverage JSON 块。只动喂入文本, 不碰库内原稿。"""
    t = re.sub(r"【[^】]*(?:回顾|总结)[^】]*】.*?(?=【[^】]*】|\Z)", "", t or "", flags=re.S)
    t = re.sub(r"^[ \t]*【[^】]*】[ \t]*$", "", t, flags=re.M)
    t = re.sub(r'\{"coverage"\s*:.*\}\s*$', "", t, flags=re.S)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


# ── 1019 故事库跨集排重 (agent 调查实锤: 5/7 集概念 0 命中→静默回退全量→头部
# 硬截 2500 字 → 多集共享"前13条"池, 29 条只用 11; 用户三案令: 喂料剔除已用 +
# 废静默回退 + 阻断闸兜底)。锚词法: 只取主体行人名, 滤"某/一位"起手与角色词
# (潜在客户/资深合伙人这类通用词当锚会把没讲过的条目误判已用), 跨条目重复名
# (罗伯特/大卫/查理/梅斯特) 与书元词不作锚; 标题碎片不作锚 (主题词误锚源)。
# 锚中即视为该条目被讲过; 无锚条目 (主体只剩通用角色) 放行不拦 (fail-open)。──
_ROLE_NOUNS = ("客户", "合伙人", "开发商", "丈夫", "妻子", "学生", "团队",
               "员工", "老板", "企业", "公司", "对方", "朋友", "顾问", "总裁", "高管")
# 职业+姓名复合 (牙医安德鲁/科伦坡中尉) 整串当锚太死 — 稿里常写"牙医，安德鲁"
_ROLE_AFFIXES = ("牙医", "律师", "医生", "中尉", "董事长", "总监", "教授")


def _story_anchor_map(text: str, noise: str = "") -> dict[int, tuple[str, set[str]]]:
    """故事库文本 → {条目序: (标题, 锚词集)}。条目 = **【标题】** 起的空行段
    (search 不锚段首 — 文件头标题行常与首条目同段, match 会漏第一条)。"""
    entries: list[tuple[str, list[str]]] = []
    for p in re.split(r"\n\s*\n", text or ""):
        m = re.search(r"\*\*【(.+?)】\*\*", p)
        if not m:
            continue
        toks: list[str] = []
        subj = re.search(r"^主体：(.+)$", p, re.M)
        if subj:
            for x in subj.group(1).split("、"):
                x = x.strip().rstrip("。")
                if len(x) >= 2 and not x.startswith(("某", "一", "那", "这", "几")) \
                        and not any(r in x for r in _ROLE_NOUNS):
                    toks.append(x)
                    for r in _ROLE_AFFIXES:  # 剥职业前后缀, 姓名单独成锚
                        if x.startswith(r) and len(x) > len(r) + 1:
                            toks.append(x[len(r):])
                        if x.endswith(r) and len(x) > len(r) + 1:
                            toks.append(x[: -len(r)])
        entries.append((m.group(1), toks))
    freq: dict[str, int] = {}
    for _, toks in entries:
        for t in set(toks):
            freq[t] = freq.get(t, 0) + 1
    return {i: (title, {t for t in set(toks) if freq[t] == 1 and t not in noise})
            for i, (title, toks) in enumerate(entries)}


def _hit_stories(amap: dict[int, tuple[str, set[str]]], text: str) -> set[int]:
    """锚词命中 text 的条目序集 (子串归并: 短名是长名子串时只记长名条目 —
    讲"吉姆·柯波兰德"不应误判"吉姆的记忆挑战"也讲过)。"""
    if not text:
        return set()
    hit = {i for i, (_, a) in amap.items() if a and any(x in text for x in a)}
    return {i for i in hit
            if not any(j != i and x != y and x in y
                       for j in hit for x in amap[i][1] for y in amap[j][1])}


def _drop_used_stories(text: str, used_in: str, noise: str = "") -> tuple[str, list[str]]:
    """剔除锚词命中 used_in (兄弟集稿拼盘) 的条目; 返回 (剩余文本, 已用标题列表)。"""
    amap = _story_anchor_map(text, noise)
    used = _hit_stories(amap, used_in)
    keep: list[str] = []
    dropped: list[str] = []
    i = 0
    for p in re.split(r"\n\s*\n", text or ""):
        if p.strip() and re.search(r"\*\*【(.+?)】\*\*", p):
            if i in used:
                dropped.append(amap[i][0])
                i += 1
                continue
            i += 1
        keep.append(p)
    return "\n\n".join(keep), dropped


# 1019 coverage 模糊查重 (梅斯特被解雇×3集实锤 — 故事库锚词 fail-open 条目的兜底网):
# 自报知识点两两比 bigram 交集 (≥4 ≈ 3字连续重合), 概念型豁免 (含总纲概念词即算概念),
# 品牌名单命中一条即算; 命中 → 工具集阻断 / 头尾集提示 (前缀复用确认闸的抓取词)
_COV_STRIP = ("公开报道", "公开资料", "当年", "早期", "对外披露", "案例", "教训",
              "故事", "启示", "例子", "原书锚句", "原书直引", "五步转型",
              "系列行动册")  # 五步转型第N件/步=系列脚手架, 各集合法携带


def _coverage_dup_issues(book: BookProject, ep: Episode) -> list[str]:
    out: list[str] = []
    try:
        cov = [str(c) for c in (ep.coverage_json or [])]
        if not cov:
            return out
        # 1019 方向性修: 收官集 coverage = 工具集案例的派生回收 (并集), 不作冲突源 —
        # 否则工具集重生成必撞收官集被阻断 (ep2 vs ep7 实锤); 收官集自身查重不受影响
        _n_eps = len(book.episodes) or 6
        sib = {e2.ep_index: [str(c) for c in (e2.coverage_json or [])]
               for e2 in book.episodes
               if e2.ep_index != ep.ep_index and e2.ep_index < _n_eps
               and (e2.coverage_json or [])}
        if not sib:
            return out
        concepts = [str(c) for e2 in book.episodes
                    for c in ((e2.roadmap_json or {}).get("概念") or []) if len(str(c)) >= 3]
        brands: set[str] = set()
        try:
            from app.services.book_service.l0 import _l0_dir as _l0d3
            for _cp in (_l0d3(book.book_title) / "案例库-本书.json",
                        _l0d3(book.book_title).parent / "案例库.json"):
                if _cp.exists():
                    for c in (json.loads(_cp.read_text(encoding="utf-8")).get("cases") or []):
                        for t in re.split(r"对|和|vs|与|:|（|\(", str(c.get("name") or "")):
                            if len(t.strip()) >= 2:
                                brands.add(t.strip())
        except Exception:  # noqa: BLE001 — 品牌名单缺库只降级不炸
            brands = set()

        def _key(item: str) -> str:
            for s in _COV_STRIP:
                item = item.replace(s, "")
            return item

        def _bg(s: str) -> set[str]:
            return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else set()

        def _storylike(item: str) -> bool:
            return not any(c in item for c in concepts)

        mine = [(c, _key(c)) for c in cov if _storylike(c)]
        total = len(book.episodes) or 6
        tag = "阻断" if 1 < ep.ep_index < total else "提示"
        for c, k in mine:
            bg = _bg(k)
            for j, cs in sorted(sib.items()):
                hit = False
                for c2 in cs:
                    if not _storylike(c2):
                        continue
                    k2 = _key(c2)
                    shared_brand = any(b in k and b in k2 for b in brands)
                    # ≥6 bigram ≈ 4字连续重合 — 同一故事拍级重合; 4 字级 (工具名/脚手架
                    # 序号, 如 低防御措辞/五步转型第N步) 是误报带, 实测两类都要放
                    if len(bg & _bg(k2)) >= 6 or shared_brand:
                        hit = True
                        break
                if hit:
                    out.append(
                        f"案例跨集重复({tag}): 「{c}」与第{j}集知识点重合 — "
                        "同一故事/案例禁跨集重讲 (换案例, 或换角度半句带过)"
                        if tag == "阻断" else
                        f"案例跨集重复({tag}): 「{c}」与第{j}集知识点重合 — 头尾集导览点名可, 禁整案重讲")
                    break
    except Exception as exc:  # noqa: BLE001 — 兜底闸失败不炸生成
        logger.warning("[book] coverage 排重闸异常(跳过): %s", exc)
    return out


def _listen_pass(out: str, *, ep, book, req_cta: bool, series_word: str,
                 figure: str, flow_check: bool, gen_dir,
                 concepts: list | None = None) -> str:
    """听感 pass (1103 W固化, ep2 十味配方过耳定版): 纸面逻辑外的耳朵问题。

    用户令: 所有校验都从文章本身排查, 听感从语速/断句/语气听出来 — 信息密度大,
    盯着稿听也云里雾里 (ep2 实锤)。配方 = 隐喻收敛一套 + 把手预算 + 气口 + 跨语
    梗转译 + 框架词定义前置 + 挂账提示顺手清。钉卡/钉图【卡】【图:…】标记行不动
    (人钉或后续迭代)。验收不过弃用保原稿 (同顺稿 pass 骨架)。"""
    try:
        base = passes_mod.snap_issues(passes_mod.snapshot(
            out, target=ep.target_duration_sec, book_title=book.book_title,
            require_cta=req_cta, series_word=series_word or "",
            ep_index=ep.ep_index, flow_check=flow_check, figure=figure,
            include=("validate", "flow", "fig")))
        listen = _llm().chat(
            "你是口播稿听感编辑。这篇稿文字逻辑已过关, 但要重新过一遍耳朵 — 观众是"
            "闭着眼听的, 看不见稿子。只做听感手术, 案例事实禁改:"
            "①隐喻收敛: 全稿只留一套核心比喻, 附加的比喻系统 (尺子/镜子/体检式)"
            "全部翻成大白话;"
            "②把手减量: 新词把手 (引号术语/自造标签) 每集≤6个, 引号只许用在工具本体"
            "条目上, 其余新说法一律说人话; 一句话最多出现一个新词;"
            "③气口: 超过30字没有逗号的句子, 在自然停顿处补逗号;"
            "④跨语梗转译: 案例的梗若依赖英文特性 (he/she代词/拼写/双关/称谓), 中文"
            "里听不见 — 保案例换载体, 转成中文耳朵秒懂的信号 (叫错名字式);"
            "⑤框架词定义前置: 本集核心框架词 (公式/流程/清单名) 第一次使用前, 必须"
            "已经用大白话说清它是什么; 若承接上集教过的框架, 用原口径复述一遍;"
            "⑥挂账顺手清: 回顾段末缺面向观众的问句就补一句; 收尾缺转发号召就补一句"
            "(对象+理由挂钩本集工具)。"
            "铁律: 段落标签【数字-数字秒｜段名】一行不动, 【卡】开头和【图:…】整行"
            "的钉标记行一字不动, ⟦⟧原话不动, 数字/案例事实/钩子段前150字不动; "
            "概念表的词是排程契约, 原词一律保留 (洗掉概念词=阻断, ep5「边界前置」实锤)"
            + (": " + "、".join(str(c) for c in concepts) if concepts else "") +
            "; 总字数变化 ≤250。直接输出改后的完整稿。",
            "稿件:\n" + out, model="pro", temperature=0.3, tag="epgen:listen")
        listen = (listen or "").strip()
        after = passes_mod.snap_issues(passes_mod.snapshot(
            listen, target=ep.target_duration_sec, book_title=book.book_title,
            require_cta=req_cta, series_word=series_word or "",
            ep_index=ep.ep_index, flow_check=flow_check, figure=figure,
            include=("validate", "flow", "fig")))
        _new = passes_mod.family_new(after, base)
        _blocks_base = [i for i in base if "(阻断)" in i]
        _blocks_after = [i for i in after if "(阻断)" in i]
        if (listen and not _new and len(_blocks_after) <= len(_blocks_base)
                and abs(len(listen) - len(out)) <= 250):
            logger.info("[book] ep%d 听感 pass ✓ (提示 %d→%d, Δ%+d)",
                        ep.ep_index, len(base), len(after), len(listen) - len(out))
            try:
                (gen_dir / "05i_listen.txt").write_text(listen, encoding="utf-8")
            except Exception:
                pass
            return listen
        logger.warning("[book] ep%d 听感 pass 未过 (新问题=%s, 阻断 %d→%d, Δ%+d), 保留原稿",
                       ep.ep_index, _new or [], len(_blocks_base), len(_blocks_after),
                       len(listen) - len(out))
        try:
            (gen_dir / "05i_listen_rejected.txt").write_text(
                f"未过原因: 新问题={_new or []} 阻断{len(_blocks_base)}→{len(_blocks_after)} "
                f"Δ{len(listen) - len(out)}\n\n{listen or '(空返回)'}", encoding="utf-8")
        except Exception:
            pass
    except Exception as _exc:  # noqa: BLE001 — 听感失败不炸生成链
        logger.warning("[book] ep%d 听感 pass 异常: %s", ep.ep_index, _exc)
    return out


def _coverage_fidelity(text: str, coverage: list) -> tuple[list, list]:
    """coverage 保真 (1103 Z2): 自报知识点必须在正文命中 — 幽灵申报清洗.

    实锤: ep4 自报「海尔砸冰箱案例」正文 0 处 (LLM 虚报), 撞 ep3 占坑出假阻断,
    靠人工直改库. 清洗规则: 归一后 (剥标点空白) 全串或 ≥4 字锚须命中正文;
    短于 4 字的条目不可判, 保留 (宁可疑不误删)."""
    import re as _re
    _norm = lambda s: _re.sub(r"[\s，。！？；、：…—·（）()\"'“”‘’「」]", "", str(s or ""))
    _bg = lambda s: {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else set()
    nt, nt_bg = _norm(text), _bg(_norm(text))
    kept, dropped = [], []
    for c in coverage or []:
        nc = _norm(c)
        if len(nc) < 4 or nc in nt or len(_bg(nc) & nt_bg) >= 2:
            kept.append(c)  # 全串命中 / ≥2 bigram = 有真实文本依据 (措辞漂移容忍)
        else:
            dropped.append(c)
    return kept, dropped


def _dual_gate_pass(out: str, *, ep, book, req_cta: bool, series_word: str,
                    figure: str, flow_check: bool, gen_dir,
                    concepts: list | None = None) -> str:
    """双维出厂闭环 (1103 Z1/Z3 用户令固化: 推池×听感全过才算出厂).

    评审不过 → 未过项工单喂 LLM 定向编辑 (手术口径=ep4 三轮人工验证过的修法) →
    复审; 两轮不过弃用保原稿留人闸。验收: 全过 + family_new=0 + 阻断不增 + |Δ|≤250。"""
    from .dual_review import all_pass as _dp_all, failed_items as _dp_fail, review as _dp_review
    try:
        R = _dp_review(out, concepts)
        fails = _dp_fail(R)
        if not fails:
            logger.info("[book] ep%d 双维评审一次过 ✓", ep.ep_index)
            return out
        _snap_kw = dict(target=ep.target_duration_sec, book_title=book.book_title,
                        require_cta=req_cta, series_word=series_word or "",
                        ep_index=ep.ep_index, flow_check=flow_check, figure=figure,
                        concepts=concepts or None,
                        include=("validate", "flow", "fig", "concepts"))
        base = passes_mod.snap_issues(passes_mod.snapshot(out, **_snap_kw))
        _base_blocks = sum(1 for i in base if "(阻断)" in i)
        cur = out
        for _attempt in (1, 2):
            fixed = _llm().chat(
                "你是口播稿出厂评审修复编辑。这份稿在双维评审有未过项, 只修列出的项, 其它禁改:\n"
                + "\n".join(fails) +
                "\n修法口径 (验证过的手术式):"
                "D3 痒点=在【回顾+引入】段最末 (身份句之前) 补一句面向观众的对号问句"
                "(含你、以？收尾); "
                "D4 密度=在断层区间中部补一针短设问 (自问自答, ≤20字, 不打断案例); "
                "L5 前置=把概念表正式名挪进/复述进【核心概念拆解（一）】引入段前两句; "
                "L1 气口=>30字无逗号句在自然停顿处补逗号; "
                "D6 评论钩=站队式含问号 (两派对立, 形态禁与相邻集同款: 二选一站队/代价对比问/你押哪边式轮换), "
                "禁用'评论区/留言'字样(硬邀请禁令); "
                "D7 时长=只许删冗句收带 (禁砍案例/数字/CTA); 其余项按说明对症改。"
                "铁律: 段落标签【…】与【卡】【图:…】钉标记行与⟦⟧原话一字不动, 数字/案例"
                "事实/钩子段前150字不动, 概念表词原词保留"
                + (": " + "、".join(str(c) for c in concepts) if concepts else "")
                + "; 总字数变化 ≤250。直接输出完整稿。",
                "稿件:\n" + cur, model="pro", temperature=0.3, tag="epgen:dualgate")
            fixed = (fixed or "").strip()
            if not fixed:
                break
            after = passes_mod.snap_issues(passes_mod.snapshot(fixed, **_snap_kw))
            _new = passes_mod.family_new(after, base)
            _ab = sum(1 for i in after if "(阻断)" in i)
            R2 = _dp_review(fixed, concepts)
            fails2 = _dp_fail(R2)
            if (not fails2 and not _new and _ab <= _base_blocks
                    and abs(len(fixed) - len(out)) <= 250):
                logger.info("[book] ep%d 双维出厂 ✓ (第%d轮, 提示 %d→%d)",
                            ep.ep_index, _attempt, len(base), len(after))
                try:
                    (gen_dir / "05j_dualgate.txt").write_text(fixed, encoding="utf-8")
                except Exception:
                    pass
                return fixed
            if _new or _ab > _base_blocks or abs(len(fixed) - len(out)) > 250:
                logger.warning("[book] ep%d 双维修复不安全 (新病族=%s 阻断%d→%d Δ%+d), 停",
                               ep.ep_index, _new or [], _base_blocks, _ab,
                               len(fixed) - len(out))
                break
            cur, fails = fixed, fails2  # 安全但未全过 → 带剩余工单修第二轮
        logger.warning("[book] ep%d 双维未全过, 留人闸: %s", ep.ep_index, fails)
        try:
            (gen_dir / "05j_dualgate_rejected.txt").write_text(
                f"未过: {fails}\n\n{cur}", encoding="utf-8")
        except Exception:
            pass
    except Exception as _exc:  # noqa: BLE001 — 出厂闭环失败不炸生成链
        logger.warning("[book] ep%d 双维评审异常: %s", ep.ep_index, _exc)
    return out


def _flow_smooth_pass(out: str, *, ep, book, req_cta: bool, series_word: str,
                      figure: str, flow_check: bool, gen_dir) -> str:
    """顺稿 pass (1103 V1): 模块串烧 → 全文一条线。

    用户实锤: 每模块单独为算法维度优化 (钩子/30s/停留/收藏), 拼起来是七篇小文章
    — ep2 六类缝编目 (案例双讲/挂空点名/例证轴错位/起势无展开/仪式句不统一/
    起势堆叠) 全在现有闸射程外 (bigram 够不着"两遍起势", 承接闸只看相邻两句)。
    LLM 只修承接/案例单讲/指代链/仪式句四类, 验收不过弃用保原稿 (同去重 pass 骨架)。
    """
    try:
        base = passes_mod.snap_issues(passes_mod.snapshot(
            out, target=ep.target_duration_sec, book_title=book.book_title,
            require_cta=req_cta, series_word=series_word or "",
            ep_index=ep.ep_index, flow_check=flow_check, figure=figure,
            include=("validate", "flow", "fig")))
        _seam_keys = ("复读段", "车轱辘话", "承接断层", "贯穿人物")
        base_seam = [i for i in base if any(k in i for k in _seam_keys)]
        flowed = _llm().chat(
            "你是口播稿顺稿编辑。这篇稿按模块生成, 每段单看都达标, 串起来却是七篇小文章。"
            "只修四类病, 其它任何句子禁改: "
            "①段界承接: 每个时间标签段的首句要么接住上一段尾句的话头, 要么路标式推进"
            "(先看X/再看X); 只有起势没有展开的残句 ('先说句反调。'式) 直接删。"
            "②案例单讲: 同一人物/公司全稿只完整讲一次 — 第二次出现改半句回指"
            "('就是前面那位外科医生'式)或删; 有点名没有下文的挂空句删掉或补一句。"
            "③指代链: 上文已建立的词 (四格/尺子/分母) 下文直接用, 禁每段重新介绍。"
            "④仪式句统一: 互动仪式 (镜子/钉子/对照) 全稿只用一套, 编号连贯。"
            "铁律: 段落标签【…】一字不动, ⟦⟧原话一字不动, 钩子段 (第一个标签段) 前150字"
            "不动, CTA句/数字/工具名/件序词不动; 总字数只许增不许减, 增量≤120。"
            "直接输出顺后的完整稿。",
            "稿件:\n" + out, model="pro", temperature=0.3, tag="epgen:flow")
        flowed = (flowed or "").strip()
        after = passes_mod.snap_issues(passes_mod.snapshot(
            flowed, target=ep.target_duration_sec, book_title=book.book_title,
            require_cta=req_cta, series_word=series_word or "",
            ep_index=ep.ep_index, flow_check=flow_check, figure=figure,
            include=("validate", "flow", "fig")))
        after_seam = [i for i in after if any(k in i for k in _seam_keys)]
        _new = passes_mod.family_new(after, base)
        # Δ对称±150: 顺稿删双讲/挂空残句天然是减法 (ep2 首跑 -20 被旧"只许增"误拒
        # 实锤), 但砍内容仍是压缩 pass 的活 — 顺稿只许小刀
        if (flowed and len(after_seam) <= len(base_seam) and not _new
                and abs(len(flowed) - len(out)) <= 150):
            logger.info("[book] ep%d 顺稿 pass ✓ (缝 %d→%d, +%d字)",
                        ep.ep_index, len(base_seam), len(after_seam), len(flowed) - len(out))
            try:
                (gen_dir / "05h_flow.txt").write_text(flowed, encoding="utf-8")
            except Exception:
                pass
            return flowed
        logger.warning("[book] ep%d 顺稿 pass 未过 (新问题=%s, 缝 %d→%d, Δ%d), 保留原稿",
                       ep.ep_index, _new or [], len(base_seam), len(after_seam),
                       len(flowed) - len(out))
        try:
            (gen_dir / "05h_flow_rejected.txt").write_text(
                f"未过原因: 新问题={_new or []} 缝{len(base_seam)}→{len(after_seam)} "
                f"Δ{len(flowed) - len(out)}\n\n{flowed or '(空返回)'}", encoding="utf-8")
        except Exception:
            pass
    except Exception as _exc:  # noqa: BLE001 — 顺稿失败不炸生成链
        logger.warning("[book] ep%d 顺稿 pass 异常: %s", ep.ep_index, _exc)
    return out


# 1126 预告句提取正则 — 旧式「下[一]?集[预要聊说讲]」与全部真实预告格式零匹配 (死闸实锤:
# 7 集回放的预告全是「下一集，…/下一集给你…/下一集咱们聊：…」, 首字符都是逗号/给/咱),
# ep6 预告一字不动复读上集预告就是从这道死闸漏的。放宽为「下一集/下集/下期」前缀 + 4~60 字,
# 品牌句「咱们下一集，见」(集后仅 2 字) 与「第七集行动册」(无「下」前缀) 天然不误配。
_TEASE_RE = re.compile(r"下[一]?集[^。！？\n]{4,60}|下期[^。！？\n]{4,60}")


def _teaser_repeat_issues(book: BookProject, ep: Episode, text: str) -> list[str]:
    """预告复读上集预告 (1103 T2, 提示级): 承接问句被原样当预告甩给下一集.

    实锤: ep2 重生成稿预告「下一集聊：为什么越急着给答案，客户越把嘴闭上？」≈ep1
    给 ep2 的接续问句 (bigram J≈0.74), 而 ep3 真题材是信任等式 — 观众按错预期等下集。
    1126 再实锤 (高效能 7 集回放): ep6 预告一字不动复读 ep5 预告 (J=1.0), 全靠此闸 —
    旧正则零匹配没接住, 本批修活。首集 (无上集预告) 豁免; 收官集预告已被确定性删除。
    """
    out: list[str] = []
    if ep.ep_index <= 1:
        return out

    def _bg(s: str) -> set[str]:
        return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else set()

    mine = _TEASE_RE.findall(text or "")
    if not mine:
        return out
    prev = next((e2 for e2 in book.episodes if e2.ep_index == ep.ep_index - 1), None)
    prev_teases = _TEASE_RE.findall((prev and prev.script_text) or "")
    for m in mine:
        bm = _bg(m)
        for p in prev_teases:
            bp = _bg(p)
            if bm and bp and len(bm & bp) / len(bm | bp) >= 0.5:
                return [f"预告复读上集预告: 「{m[:40]}」≈上集预告「{p[:40]}」— "
                        "承接问句被当预告甩给下一集; 预告须讲下集真题材 "
                        f"(本集启下: {str((ep.roadmap_json or {}).get('启下') or '')[:40]})"]
    return out


def _teaser_next_issues(book: BookProject, ep: Episode, text: str) -> list[str]:
    """预告对账两查 (1126, 提示级): 预告自恋 (讲的是本集题材) / 预告脱锚 (与下集对不上账)。

    实锤 (高效能 7 集回放): ep6 预告「为什么有人帮你一次就记你十年，有人天天请客吃饭
    却换不来真心？」— 那是本集自己的钩子题材, 对下集 (行动册装订) 重合 0.00, 观众等来
    的下集完全不是预告那道菜。三信号阈值按 7 集真数据校准: 合法预告 vs 本集钩子段
    ≤0.13 / vs 上集预告 J ≤0.11 / vs 下集 roadmap ≥0.18, 断链集三路全爆 (0.31/1.00/0.00)。
    自指查不豁免 ep1 (首集预告也能自恋); 下集不存在 (末集) 只查自指; 无钩子段标签的
    旧裸稿跳过自指; 无预告不查。预告本体提取与 T2 同源 (_TEASE_RE)。
    """
    out: list[str] = []
    if not text:
        return out
    mine = _TEASE_RE.findall(re.sub(r"【[^】]*】", "", text))
    if not mine:
        return out
    t = mine[-1]
    from .creation_common import _content_bigrams, _label_segments

    def _ov(a: str, b: str) -> float:
        ba, bb = _content_bigrams(a), _content_bigrams(b)
        return len(ba & bb) / len(ba) if ba else 1.0

    my_hook = next((body for _a, _b, name, body in _label_segments(text) if "钩子" in name), "")
    if my_hook:
        ov_self = _ov(t, my_hook)
        if ov_self >= 0.25:
            out.append(f"预告自恋: 「{t[:36]}」与本集钩子同题材 (重合 {ov_self:.0%}) — "
                       "预告须讲下一集的真悬念, 禁把本集钩子换个说法再甩一遍")
    nxt = next((e2 for e2 in book.episodes if e2.ep_index == ep.ep_index + 1), None)
    if nxt is not None:
        rm = nxt.roadmap_json or {}
        ref = " ".join(str(rm.get(k) or "") for k in ("主题", "黄金三秒钩子", "承上", "启下"))
        if nxt.script_text:   # 下集已生成: 正文钩子段并入参考 (比 roadmap 更贴真稿)
            ref += " " + next((body for _a, _b, name, body in _label_segments(nxt.script_text)
                               if "钩子" in name), "")
        if ref.strip():
            ov_next = _ov(t, ref)
            if ov_next < 0.15:
                out.append(f"预告脱锚: 「{t[:36]}」与第{nxt.ep_index}集题材对不上账 (重合 {ov_next:.0%}) — "
                           f"预告须埋第{nxt.ep_index}集的真悬念 (下集主题: {str(rm.get('主题') or '')[:30]})")
    return out


def _hook_cta_echo_issues(book: BookProject, ep: Episode, text: str) -> list[str]:
    """钩子痛点同模 + 转发话术同模 (1126, 提示级) — 跨集句模复用的确定性闸。

    实锤 (高效能 7 集回放): ep4 钩子「年终总结写不出三件真正重要的事」与 ep5 钩子
    「年终总结却写不出三件有价值的事」同一痛点连装两集 (短边覆盖率 0.57, 次高对
    「不是你不努力」0.50); ep4/5/6 转发句同一句模「转给那个还在硬扛X的朋友…省半年
    弯路」(J 0.55~0.74) — 连刷的观众第一反应就是 AI 量产, 一口气泄在这。旧的跨集同句
    闸 (_sibling_echo_issues) 只抓一字不差, 抓不住这种换皮复用。
    钩子闸: 只比相邻集 (|Δ|=1) 钩子段内容行, 短边覆盖率 ≥0.45 (7 集校准: 病灶
    0.50/0.57, 次高 0.29 = 「这集给你X」宪法句模, 两侧余量足)。
    转发闸: 比全部兄弟集收尾段 转给/转发 行, bigram J ≥0.5 (病灶簇 0.55~0.74, 合法
    变体 ≤0.43)。收藏句「下次X前翻出来」是宪法规定的场景理由句模, 不入闸。
    1212 病灶①增查: 开场同模 — 相邻集钩子首句用同一问壳/设问套路 (你有没有/有没有
    想过/是不是也); 「为什么说/所以说」已由 hook_position_issues 单稿问壳闸禁绝,
    此处管的是换壳复用 (拆东墙补西墙式: 问壳换了但相邻集仍同款)。
    """
    out: list[str] = []
    if not text:
        return out
    from .creation_common import _INJECTED_LINES, _content_bigrams, _label_segments

    _OPEN_MOLDS = ("你有没有", "有没有想过", "是不是也")

    def _lns(body: str) -> list[str]:
        return [ln.strip() for ln in body.split("\n")
                if len(ln.strip()) >= 10 and ln.strip() not in _INJECTED_LINES
                and not ln.strip().startswith("我是老谭")]

    segs = _label_segments(text)
    my_hook = next((body for _a, _b, name, body in segs if "钩子" in name), "")
    if my_hook:
        mine = _lns(my_hook)
        hits: list[str] = []
        for e2 in book.episodes:
            if abs(e2.ep_index - ep.ep_index) != 1 or not e2.script_text:
                continue
            other = next((body for _a, _b, name, body in _label_segments(e2.script_text)
                          if "钩子" in name), "")
            for l2 in _lns(other):
                b2 = _content_bigrams(l2)
                for l1 in mine:
                    b1 = _content_bigrams(l1)
                    c = len(b1 & b2) / max(min(len(b1), len(b2)), 1)
                    if c >= 0.45:
                        hits.append(f"「{l1[:20]}」≈第{e2.ep_index}集「{l2[:20]}」(覆{c:.0%})")
        if hits:
            out.append("钩子痛点同模: " + "；".join(hits[:2]) +
                       " — 相邻集禁开同一个痛点 (连刷=复读, 按本集题材另起)")
        _my_open = next((m for m in _OPEN_MOLDS if mine and mine[0].startswith(m)), None)
        if _my_open:
            sib_eps = []
            for e2 in book.episodes:
                if abs(e2.ep_index - ep.ep_index) != 1 or not e2.script_text:
                    continue
                other_hook = next((body for _a, _b, name, body in _label_segments(e2.script_text)
                                   if "钩子" in name), "")
                other_lines = _lns(other_hook)
                if other_lines and other_lines[0].startswith(_my_open):
                    sib_eps.append(e2.ep_index)
            if sib_eps:
                out.append(f"钩子开头同模: 本集与第{'、'.join(map(str, sib_eps))}集钩子首句都用"
                           f"「{_my_open}」开头 — 开场形态相邻集禁同款, 按本集题材现造")
    my_tail = next((body for _a, _b, name, body in segs if "总结" in name), "")
    if my_tail:
        mine2 = [ln for ln in _lns(my_tail) if re.search(r"转给|转发", ln)]
        cta_hits: dict[str, set[int]] = {}
        for e2 in book.episodes:
            if e2.ep_index == ep.ep_index or not e2.script_text:
                continue
            other_tail = next((body for _a, _b, name, body in _label_segments(e2.script_text)
                               if "总结" in name), "")
            for l2 in _lns(other_tail):
                if not re.search(r"转给|转发", l2):
                    continue
                b2 = _content_bigrams(l2)
                for l1 in mine2:
                    b1 = _content_bigrams(l1)
                    u = len(b1 | b2)
                    if u and len(b1 & b2) / u >= 0.5:
                        cta_hits.setdefault(l1, set()).add(e2.ep_index)
        if cta_hits:
            shown = "；".join(f"「{l[:18]}」×第{'、'.join(map(str, sorted(epns)))}集"
                              for l, epns in list(cta_hits.items())[:2])
            out.append(f"转发话术同模: {shown} — 转发理由按本集秘籍现造, 禁套固定句模 (同质化)")
        # 1212 病灶②: 收尾关节同模 — 站队问「你站哪边」/收藏句「翻出来过一遍」相邻集同款
        # (ep5/ep6 站队 + ep4/5/6 收藏实锤; 转发句上面已查, 此处补剩下两个焊死关节)
        for mk in ("你站哪边", "翻出来过一遍"):
            if mk not in my_tail:
                continue
            hit_eps = []
            for e2 in book.episodes:
                if abs(e2.ep_index - ep.ep_index) != 1 or not e2.script_text:
                    continue
                other_t = next((body for _a, _b, name, body in _label_segments(e2.script_text)
                                if "总结" in name), "")
                if mk in other_t:
                    hit_eps.append(e2.ep_index)
            if hit_eps:
                out.append(f"收尾关节同模: 「{mk}」与第{'、'.join(map(str, hit_eps))}集收尾同款 — "
                           "站队问/收藏句形态相邻集禁同款, 按宪法 §3.6 变体轮换 "
                           "(站队: 二选一/代价对比/你押哪边; 收藏: 存下这条/做X前翻一眼)")
    return out


# ── 1126 收口句池 (大厂案例口径三则①的收口句, 按集号轮换) — 旧版全系列注入同一句
#    「这个动作印证了书中观点」, 每集照抄 = 平台公约的同质化内容 (ep2/ep3 原句相同, 7 集回放
#    跨集同句实锤)。1212 二次口播化: 旧池仍带书面腔 (「注脚」「在这一步上看得最清楚」),
#    全池换成口播句 (只收口不评价企业, 口径①不变); 残留旧句式由口径闸「收口旧句式」查。
_CLOSING_POOL = (
    "书里那个观点，说的就是这么个做法。",
    "这一下就对上了——书里讲的道理，就是这么用的。",
    "书里那句话，搁在这儿正合适。",
    "作者写的就是这种做法，书里早说明白了。",
    "这个动作跟书里那个观点，是一回事。",
)


def _closing_line(ep_index: int) -> str:
    return _CLOSING_POOL[(max(int(ep_index or 1), 1) - 2) % len(_CLOSING_POOL)]


# ── 1212 行动册句池 (系列预告句按集号轮换, 病灶②关节) — 旧版每集注入同一句模
#    「这是X里的第N件, 整套X的行动清单统一放在末集行动册等你」(ep5/ep6 近逐字实锤,
#    ep3 是第三种说法证明变体本来就有)。变体保语义三件套 (系列词+第N件+末集行动册)
#    只换皮; 全用「末集」避开收尾计数收口闸 (禁「第X集…装订/行动册」三窄 pattern)。 ──
_BOOKLET_POOL = (
    "这是{sw}里的第{n}件，整套{sw}的行动清单统一放在末集行动册等你。",
    "第{n}件到手。{sw}的完整行动清单不散卖——末集行动册一次装订齐给你。",
    "{sw}拼到第{n}件，整套的行动清单末集行动册里一并给你。",
    "把第{n}件收进工具箱，{sw}的行动清单统一压在末集行动册。",
    "第{n}件讲完，{sw}的行头凑齐大半——行动清单末集行动册统一交给你。",
)
_BOOKLET_CN = {2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九"}


def _booklet_sentence(ep_index: int, series_word: str, nth: int) -> str:
    s = _BOOKLET_POOL[(max(int(ep_index or 2), 2) - 2) % len(_BOOKLET_POOL)]
    return s.format(sw=series_word, n=_BOOKLET_CN.get(int(nth), str(nth)))


# ── 1126 宪法配套跨集两查 (提示级: 文案不带「(阻断)」; 与上面三道跨集排重同位 —
# 生成终检 + 修稿复检同规。单稿四查见 creation_common.constitution_issues) ──
def _recap_stitch_issues(book: BookProject, ep: Episode, text: str) -> list[str]:
    """回顾咬合: 「上集我们问：X」的 X 须在上一集**现稿**结尾找得到。

    实锤: ep3 的回顾引的是 ep2 重生成前的旧问题 (ep2 11-18 重生成后无人回头同步)。
    生成时喂的是上一集当时的尾巴 (generate_episode「上集尾部」), 之后上一集改稿/重生成
    即失效 — 此闸现读现比。回顾段没引上集问题 = 不判 (写法问题归顺稿 pass)。"""
    if ep.ep_index <= 1 or not text:
        return []
    prev = next((e2 for e2 in book.episodes if e2.ep_index == ep.ep_index - 1), None)
    if not prev or not prev.script_text:
        return []
    from .creation_common import _content_bigrams
    # 1212 病灶②: 回顾开场形态可轮换 (宪法 §3.3① 变体), 咬合闸认整个变体族 —
    # 「上集我们问：X」/「上一集结尾留了个扣子：X」/「上集那道题吗？X」; 中段须带
    # 问/留/题 标记词 + 冒号问号收口, 防把「上集说的方法：X」类非问句误勾进来
    m = re.search(r"(?:上集|上一集)[^。！？\n]{0,10}?(?:问|留|题)[^。！？\n]{0,4}[：:？?]\s*([^。！？\n]{6,})", text)
    if not m:
        return []
    q = m.group(1)
    bq = _content_bigrams(q)
    bt = _content_bigrams(prev.script_text[-400:])
    if bq and bt and len(bq & bt) / len(bq) < 0.3:
        return [f"回顾失配: 回顾咬合句引的问题「{q[:26]}」在上一集现稿结尾找不到 — "
                "上一集重生成/改稿后本集回顾须同步 (咬合件=上一集结尾留下的悬念问句)"]
    return []


_ECHO_STRIP_RE = re.compile(r"[\s，。！？；：、“”‘’\"'（）()《》〈〉—…·\-~！!?:;,.|]")


def _sibling_echo_issues(book: BookProject, ep: Episode, text: str) -> list[str]:
    """跨集同句: 与兄弟集一字不差的句子 (去标点 ≥12 字)。

    平台公约把「同质化内容」列为低质; 集间写死的转发话术/收口句/CTA 是主要来源
    (ep3/ep4 同一句「转给那个还在硬扛加码的朋友…」7 集回放实锤)。豁免: 系统注入行
    (身份句/品牌句/打字卡)、时间标签行、本集回顾段 (引用上一集预告问句是设计好的
    回声)。各兄弟集的命中合并成一条, 按撞的集数排。"""
    if not text:
        return []
    from .creation_common import _INJECTED_LINES, _label_segments

    def _sents(t: str) -> set[str]:
        out: set[str] = set()
        for s in re.split(r"[。！？\n】]", t or ""):      # 】 把标签行切成孤立碎片
            s = s.strip()
            if not s or "【" in s or "｜" in s or s in _INJECTED_LINES or s.startswith("我是老谭"):
                continue
            k = _ECHO_STRIP_RE.sub("", s)
            if len(k) >= 12:
                out.add(k)
        return out

    exempt = set()
    for _a, _b, _name, _body in _label_segments(text):
        if "回顾" in _name:
            exempt |= _sents(_body)
    mine = _sents(text) - exempt
    if not mine:
        return []
    echo: dict[str, list[int]] = {}
    for e2 in sorted(book.episodes, key=lambda x: x.ep_index):
        if e2.ep_index == ep.ep_index or not e2.script_text:
            continue
        for k in mine & _sents(e2.script_text):
            echo.setdefault(k, []).append(e2.ep_index)
    if not echo:
        return []
    top = sorted(echo.items(), key=lambda kv: (len(kv[1]), len(kv[0])), reverse=True)
    shown = " / ".join(f"「{k[:20]}」×第{'、'.join(map(str, v))}集" for k, v in top[:3])
    return [f"跨集同句: {len(echo)} 句与兄弟集一字不差 — {shown} (集间固定话术=同质化, 按本集秘籍现造)"]


def _story_dup_issues(book: BookProject, ep: Episode, script: str) -> list[str]:
    """兜底闸: 新稿锚中的故事条目已被兄弟集讲过 → 工具集(2..N-1)阻断, ep1/末集提示
    (集型使命: 头尾集点名前集案例是合法导览, 只提醒不拦)。"""
    from app.services.book_service.distiller import load_section
    total = len(book.episodes) or 6
    out: list[str] = []
    try:
        # 1019 方向性修: 同 coverage — 收官集点名式回收不作冲突源
        sib = {e2.ep_index: (e2.script_text or "")
               for e2 in book.episodes
               if e2.ep_index != ep.ep_index and e2.ep_index < total
               and (e2.script_text or "")}
        if not sib or not script:
            return out
        lib = load_section(book.book_title, "故事库")
        if not lib:
            return out
        noise = (book.author or "") + (book.book_title or "")
        tag = "阻断" if 1 < ep.ep_index < total else "提示"
        amap = _story_anchor_map(lib, noise)
        for i in sorted(_hit_stories(amap, script)):
            title = amap[i][0]
            prev = "、".join(str(j) for j, st in sorted(sib.items())
                             if i in _hit_stories(amap, st))
            if not prev:
                continue
            if tag == "阻断":
                out.append(f"案例跨集重复(阻断): 「{title}」已由第{prev}集讲过 — "
                           "禁原案重讲 (要提只许换角度半句带过); 须换未用案例重写该段")
            else:
                out.append(f"案例跨集重复(提示): 「{title}」已由第{prev}集讲过 — "
                           "头尾集导览点名可, 禁整案重讲")
    except Exception as exc:  # noqa: BLE001 — 兜底闸失败不炸生成
        logger.warning("[book] 案例排重闸异常(跳过): %s", exc)
    return out


# 0927 案例口径三则 (用户×豆包合议定稿, 用户令"需要成为一种规则"):
# ①不评企业好坏: 只描述管理动作; 收口句 1126 起用收口句池按集轮换 (_CLOSING_POOL),
#   1212 二次口播化并禁残留「印证了书中观点」旧句式 (口径闸「收口旧句式」查);
# ②信源限定词: 引入大厂案例的句子必带信源标记, 1212 起口播化带出 (当年/早期/媒体报道过/
#   财报披露/访谈; _QUALIFIER_TOKS 扩表), 禁「公开报道显示，」式论文腔整句开头 (口径闸查);
# ③选题避雷: 禁近两年热点争议事件 (2024+年份与品牌同句即打回), 选已沉淀公知商业史。
# 1019 北斗星第8条: 案例时间铁律 2010 线立律, 同日放宽 2020 线 (距今6年沉淀期) —
# 只用 2020 年前大量公开报道事件, 2021+ 全禁 (_RECENT_YEARS_RE 同步), 禁 AI 编撰故事。
# 词典补字节/腾讯/阿里系: 旧词典无这些名, 字节案例进稿连在场闸都认不出 (0927实测)。
def generate_episode(db: Session, ep: Episode) -> Episode:
    book = ep.book
    inp = book.input_json or {}
    # 1018 C4a 北斗星第5条: 目标时长平台带闸 — 1103 用户令⑤ 精简令重标 3-5min 档 (旧 270-420 判修);
    # 越带不代改 (target 是内容决策, 归人调)
    if not PLATFORM_DURATION_BAND[0] < float(ep.target_duration_sec or 0) < PLATFORM_DURATION_BAND[1]:
        raise ValueError(
            f"目标时长 {float(ep.target_duration_sec or 0):.0f}s 越精简令平台带 "
            f"({PLATFORM_DURATION_BAND[0]:.0f}-{PLATFORM_DURATION_BAND[1]:.0f}s, 单条视频须 >3:00 且 <5:30, "
            "目标档 3-5min — 1103 精简令: 时长越长越拿不到完播率标签), "
            "请先调整本集 target_duration_sec 再生成")
    labels = elastic_labels(ep.target_duration_sec)
    label_table = "\n".join(f"【{a}-{b}秒｜{n}】" for a, b, n in labels)
    char_hints = "、".join(f"【{n}】约{int((b - a) * SPEECH_RATE)}字" for a, b, n in labels)

    prev = next((e for e in book.episodes if e.ep_index == ep.ep_index - 1), None)
    coverages = [e.coverage_json or [] for e in book.episodes if e.ep_index < ep.ep_index]
    # ── 基底模板按书的 persona 分流 (2026-09-07 双人物): 老谭读书 / 静读书 ──
    _persona_tpl = "jingshu-book"
    try:
        _pid = inp.get("persona_id")
        if _pid:
            from app.models import Persona as _Persona
            _p = db.query(_Persona).filter(_Persona.id == _pid).first()
            if _p and _p.prompt_template:
                _persona_tpl = _p.prompt_template
    except Exception:
        pass
    base = _load_prompt_template(_persona_tpl)
    if not base or len(base) < 200:
        logger.warning("[book] config/%s.txt 缺失或过短, 回退内置兜底基底", _persona_tpl)
        base = fallback_base(_persona_tpl)
    _is_laotan = "laotan-book" in _persona_tpl
    # 1019 B1 系列名词定桩 (豆包两轮诊断: 3-6集"五步转型×6-9"与"第X件工具"同稿混用):
    # 灵魂三问钦定 > 总纲族词多数检测 > 人设默认件工具 — 模板"单选"改"钦定",
    # 检查端其他族系列词即报 (creation_common._listen_feel_issues)
    _series_word = resolve_series_word(book) or ("五件工具" if _is_laotan else None)
    if _series_word:
        base = base.replace("【系列框架词】", _series_word)
    # 附加指令的人设差异化片段 (静=女性成长场景 / 老谭=职场认知场景)
    if _is_laotan:
        # 1126 宪法单源化: 老谭线的静态规则只在 config/laotan-book.txt 写一遍。旧版在这里手抄第二份,
        # 与模板打架 (「自然引导留言」对「钩≠邀请」; 引用了不存在的章节名「钩子铁律·ep2-6」「开局铁律
        # 八拍」)。这里只留每集数据; 静读书分支的字符串不动 (隔离铁链: 另一条线零改动)。
        _hint_plain = ""
        _hint_hook = ""
        _self_ban = "'我是XX/我是老谭'自称"
        # 受众两层 (0914 用户令: L1 书定主线全篇不换 + 闲话层按轴搭桥):
        # L1 = 目标读者画像 (书定); 闲话层 = roadmap 分配 (轴+组, 池在受众地图)
        _l1 = ((inp.get("目标读者画像") or {}).get("value")
               if (inp.get("目标读者画像") or {}).get("tier") != "persona" else None) \
            or "见【受众地图】L1 (缺料时: 按本集秘籍的处境锁定一人, 全篇只对他)"
        _am = (inp.get("受众地图") or {}).get("value") if isinstance(inp.get("受众地图"), dict) else None
        # 书级固定打字卡 (用户令: 全系列每集 0-2s 同一句, 总纲层冻结; 无卡时 ep1 自产并回填)
        _card = str(((inp.get("系列打字卡") or {}).get("card")) or "").strip()
        # 集型 (0914 结构参数化: 集数由书定 = 工具数K+2; 集型按角色不按固定集号)
        _total_eps = len(book.episodes) or 6
        _is_finale = _total_eps > 1 and ep.ep_index >= _total_eps      # 行动册集 (末集)
        _is_tool_ep = 1 < ep.ep_index < _total_eps                     # 工具集 (一集一工具)
        # 樊登开局逐字段 (用户想法: 樊登稿一遍成型质量高, ep1 前三段一字不改,
        # 大钩子从稿里提 — 生成只做缝合与 L1 代入, 传话游戏降质从根上免掉)
        _fd_open_paras: list[str] = []
        if ep.ep_index == 1:
            try:
                from .fandeng_full import _paragraphs, load_fandeng_full
                _fd_open_paras = [p.strip() for p in
                                  _paragraphs(load_fandeng_full(book.book_title) or "")[:3]
                                  if p.strip()]
            except Exception:
                _fd_open_paras = []
        _tool_n = max(_total_eps - 2, 0)                               # 工具件数 K
        if _is_tool_ep:
            # 0926 硬核层: 原书锚段入标签表 — 只改宪法文本 LLM 不执行实锤 (ep2 复跑
            # 零原书锚验证), 结构注入必须与宪法同向; 从拆解三前段切 15-25s
            _i3 = next((i for i, (_, _, n) in enumerate(labels) if "拆解（三）" in n), -1)
            if _i3 >= 0:
                _a3, _b3, _n3 = labels[_i3]
                _span = max(15, min(25, int((_b3 - _a3) * 0.4)))
                labels[_i3] = (_a3 + _span, _b3, _n3)
                labels.insert(_i3, (_a3, _a3 + _span, "书里怎么说的"))
                label_table = "\n".join(f"【{a}-{b}秒｜{n}】" for a, b, n in labels)
                char_hints = "、".join(f"【{n}】约{int((b - a) * SPEECH_RATE)}字" for a, b, n in labels)
        _CN = {2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九"}
        _cn = lambda n: _CN.get(n, str(n))
        # 秘籍形态适配 (0908 用户令: 集分开生成, 提示词应随集差异化)
        _rm = ep.roadmap_json or {}
        _chatter_ep = _is_tool_ep or ep.ep_index == 1    # 闲话=工具集+大钩子集 (末集纯干货豁免)
        _chat_rows = (_rm.get("闲话层") or []) if _chatter_ep else []
        _chat_txt = "；".join(
            f"{c.get('轴')}·{c.get('group')}"
            + (f"(桥:{c.get('bridge')})" if c.get("bridge") else "")
            for c in _chat_rows if isinstance(c, dict) and c.get("group")) or None
        _pool_txt = ""
        if _am and _chatter_ep:
            _pool_txt = (f"【受众地图池】上下游: "
                         + " / ".join(f"{p.get('group')}(桥:{p.get('bridge')})" for p in (_am.get("上下游") or []))
                         + "；上下层: "
                         + " / ".join(f"{p.get('group')}(桥:{p.get('bridge')})" for p in (_am.get("上下层") or []))
                         + "\n")
        # 1126: 受众数据 (L1 / 地图池 / 闲话层) — 规则句 (受众两层铁律/桥=机制同构) 在宪法 §4.4
        _hint_views = (
            f"【本集受众数据】本集主受众 L1: {_l1}\n"
            + (_pool_txt if _pool_txt else "")
            + ((f"本集闲话层: {_chat_txt}\n" if _chat_txt else "本集闲话层: 未分配\n")
               if _chatter_ep else ""))
        _secret = str(_rm.get("本集秘籍") or "")
        # 0909 四模型评审新列: 钩子/赌注/数据钉 + 行动册预告 (每集注入)
        _hook3 = str(_rm.get("黄金三秒钩子") or "")
        _stake = str(_rm.get("赌注层级") or "")
        _datanail = str(_rm.get("数据锚点") or "")
        # 构件调度 (0910 受控多样性): 总纲分配四维构件, 生成器只执行禁自选
        _comp = str(_rm.get("构件") or "")
        _hook_extra = ""
        _case_ban_text = ""  # 1103 Z+ 占坑硬禁令 (顶部注入)
        # 1126: 系列框架词 (钦定) 作为本集数据给出 + 首现自解释的写法 — ep3 新稿实锤: 钩子只说
        # 「一件顺手的工具」, 回顾段裸写「第二件工具」被首现自解释闸打回; 规则在宪法 §4.6
        _sw0 = _series_word or f"{_cn(_tool_n)}件工具"
        _hook_extra += (f"系列框架词 (本系列钦定, 只用这一套): {_sw0} — 首现须同句自解释 "
                        f"(如「这套课一共{_sw0}」, 之后再单独说「第X件」)\n")
        if _card:
            _hook_extra += f"首行固定输出「打字卡：{_card}」(书级固定卡, 全系列同一句, 一字不改)。\n"
        if _comp:
            _hook_extra += f"本集构件 (开场形态/论证序/金句形态/结尾风格, 与前集不同型是设计意图): {_comp}\n"
        # 拆解三步 (0913b 治段落割裂): 总纲分配三块内容边界, 生成器只执行禁自选;
        # 仅工具集注入 — 大钩子集 (开局八拍+书三件套+导览) 与行动册集 (纯干货装订)
        # 结构另由开局/收官铁律定; 旧总纲无此列时从秘籍 ①②③ 标记确定性兜底切三步
        _steps = _rm.get("拆解三步") if _is_tool_ep else None
        if not (isinstance(_steps, list) and len(_steps) == 3
                and all(str(s).strip() for s in _steps)):
            _steps = derive_breakdown_steps(_secret)
        if isinstance(_steps, list) and len(_steps) == 3:
            # 1126: 路标句/单步单讲等规则在宪法 §3.4; 这里只给三步的名目 (路标句须用骨架的步骤名)
            _hook_extra += ("本集拆解三步 (总纲分配, 拆解一/二/三各走一步): "
                            f"①{str(_steps[0])} / ②{str(_steps[1])} / ③{str(_steps[2])}\n")
        # 0930 跨集案例去重 (蒙牛撞 ep3 关联定位实锤 — 幽默 pass 换案带进来的):
        # 案例库名单 ∩ 前集稿文本 → 禁用清单注入, 生成层防偷前集正主案例
        _used_cases = []
        try:
            from app.services.book_service.l0 import _l0_dir as _l0d2
            # 1019 一案一库: 词表并入本书库 — 提名案例 (海底捞式) 入库即可查重
            _names: list[str] = []
            for _cp in (_l0d2(book.book_title) / "案例库-本书.json",
                        _l0d2(book.book_title).parent / "案例库.json"):
                if _cp.exists():
                    _names += [str(c.get("name") or "") for c in
                               (json.loads(_cp.read_text(encoding="utf-8")).get("cases") or [])]
            if _names:
                # 1019 修: 视野对齐全兄弟集 (生成序 2..N-1→1→N, 仅低集号会让 ep2 看不见
                # ep3 的华为 → 撞车); 与书内故事排重 (_sib_text) 同口径
                _prev_text = "".join(e2.script_text or "" for e2 in book.episodes
                                     if e2.ep_index != ep.ep_index and (e2.script_text or ""))
                _used_cases = [n for n in _names if n and n in _prev_text]
        except Exception:  # noqa: BLE001
            _used_cases = []
        if _used_cases:
            _hook_extra += ("案例跨集去重: 前集已用案例 " + "、".join(_used_cases)
                            + " 禁原案重讲 (要提只许换角度半句带过, 篇幅留给本集新案例)。\n")
        # 1103 T1: 兄弟集 coverage 占坑注入 — 案例库名单外的书内案例 (梅斯特/柯波兰德
        # 式) 此前只在终检 _coverage_dup 拦, 生成层看不见 (ep2 乱序重生成撞 ep4/ep6
        # ×4 阻断实锤); 先喂禁用清单, 顺生成序时后集尚无 coverage = 自然空转
        _sib_cov = [str(c)[:24] for e2 in book.episodes
                    if e2.ep_index != ep.ep_index
                    for c in (e2.coverage_json or []) if str(c).strip()]
        if _sib_cov:
            _hook_extra += ("案例跨集去重(知识点占坑): 兄弟集已讲知识点/故事 "
                            + "、".join(list(dict.fromkeys(_sib_cov))[:30])
                            + " 禁整案重讲 (换案例, 或换角度半句带过)。\n")
        # 1103 Z+ 喂料硬化: 占坑黑名单同时升入 prompt 顶部硬禁区 — ep3 两连掷
        # 遗嘱律师/三一重工照用实锤 (中段注入被 LLM 当耳旁风; 政治禁区同级才管住)
        _case_ban_text = ""
        _all_banned = list(dict.fromkeys(
            [n for n in (_used_cases or []) if n]
            + [str(c)[:24] for c in _sib_cov]))
        if _all_banned:
            _case_ban_text = ("【硬禁令·案例占坑 (与政治禁区同级, 违者废稿): 以下案例/知识点"
                              "已被兄弟集占用, 本集禁整案重讲禁作为主案例 — 要提只许换角度"
                              "半句带过, 主案例必须换没用过的: "
                              + "、".join(_all_banned[:30]) + "】\n")
        # 1103 T3: 概念表逐个点名明令 — ep2 重生成「排他性的专业主义」被技术至上论
        # 近义顶替 0 次 (阻断实锤); L0 facing 只给论证位置, 无点名要求
        _concept_list = [str(c) for c in (_rm.get("概念") or []) if str(c).strip()]
        if _concept_list:
            _hook_extra += ("本集概念表 (正文须逐个点名讲到, 用原词, 近义替换不算): "
                            + "、".join(_concept_list) + "\n")
        # 1126: 旧版把整条路线图钩子拼成一个问句喂回去 ('为什么说，{整句钩子}？' = 三个分句连成一个
        # 问句, 每集照抄) — 只给断言原文, 问句由宪法 §3.2 的形态现造; ep1 走六拍开局不注入 (与
        # 「开头3秒必用」打架, 校验器对 ep1 本就豁免)
        if _hook3 and _is_tool_ep:
            _hook_extra += (f"黄金三秒钩子 (路线图断言原文, 断言头直出开段, "
                            f"禁「为什么说，」问壳): {_hook3}\n")
        if _stake:
            _hook_extra += f"本集赌注层级(开场结尾按此写): {_stake}\n"
        if _datanail:
            _hook_extra += f"本集数据钉(正文中真实引用): {_datanail}\n"
        # 行动册预告 (0914 动态; 1019 B4b 钦定化): 册=末集, 集数随书, 词随钦定。
        # 1126: 旧注入「统一放在第N集行动册等你」与 validate_script 的收尾计数收口闸正面打架
        # (生成器叫写、校验器判违规, ep3 meta「收尾计数收口: 第7集行动册」实锤) — 宪法 §3.6
        # 与校验器对齐为「末集」; 回顾段首现自解释/件序/站队钩/CTA 规格全在宪法, 此处只留数据
        _sw = _series_word or f"{_cn(_tool_n)}件工具"
        # 1212 病灶②: 行动册句按集号轮换 (_BOOKLET_POOL), 旧固定句模 ep5/ep6 近逐字实锤
        _booklet_line = (_booklet_sentence(ep.ep_index, _sw, ep.ep_index - 1)
                         if _is_tool_ep else "")
        if _booklet_line:
            _hook_extra += ("本集行动册句 (总结段, 与系列感合流一句, 全篇仅此一句, 用注入原文; "
                            "回顾段已提系列位则换说法): "
                            + _booklet_line + "\n")
        # 1126 收口句池: 旧版全系列写死同一句 = 平台公约的同质化内容 (ep2/ep3 原句相同);
        # 口径三则①(不评企业好坏) 不变, 只按集号轮换说法 (变体取自 0927 口径文档自带的换说法清单)
        _hook_extra += f"本集收口句 (大厂案例之后用, 全篇仅此一句): {_closing_line(ep.ep_index)}\n"
        _figure = str(_rm.get("贯穿人物") or "")
        if _figure:
            _hook_extra += f"贯穿人物: {_figure}\n"      # 出场配额/职能/个人锚在宪法 §3.6 §4.2
        if ep.ep_index == 1:
            # 后续集核心概念清单 (动态取自各集 roadmap, 通用机制禁手填个案)
            _next_concepts = sorted({str(c) for e2 in book.episodes
                                     if e2.ep_index > ep.ep_index
                                     for c in ((e2.roadmap_json or {}).get("概念") or [])})[:8]
            _nc_tip = f" (禁渗清单: {'、'.join(_next_concepts)})" if _next_concepts else ""
            _card_open = ""      # 打字卡行由 _hook_extra 开头统一给 (见上), 首集不再另写一遍
            _ep_facts = (f"本系列共{_total_eps}集: 第2~{_total_eps - 1}集一集一件工具, "
                         f"第{_total_eps}集行动册装订。\n")
            if _fd_open_paras:
                # 1018 C3 (R2, 已拍板六拍③去作者): fd 锁段第1段含作者介绍时, ③拍动态去作者 —
                # 旧文案 ③+锁段1 各介绍一遍作者 = 双开篇架构性复读 (ep1 实锤: 车轱辘话打回但
                # 去重pass删不动锁段)。
                _au_toks = [t for t in re.split(r"[（(·\s]", str(book.author or ""))
                            if len(t) >= 2] or []
                _fd1_has_author = bool(_fd_open_paras) and any(
                    tok in (_fd_open_paras[0] or "") for tok in _au_toks)
                _beat3 = ("本集③拍只报书不报作者 (作者由逐字段第1段引入, 禁重复介绍)\n"
                          if _fd1_has_author else "本集③拍=硬核宣言+作者\n")
                # 1126: 拼装式开局的规则 (逐字段一字不改/六拍/导览) 在宪法 §3.7A; 这里只留本集数据
                _hint_ep_type = ("ep类型: ep1 大钩子集 · 拼装式开局 (【樊登开局逐字段】在: 第1段放六拍"
                                 "之后当故事钩子, 第2-3段当拆解区)\n" + _card_open + _beat3 + _ep_facts
                                 + f"禁渗后续集核心概念{_nc_tip}\n" + _hook_extra)
            else:
                _hint_ep_type = ("ep类型: ep1 大钩子集 (权威梯六拍开局, 六拍材料见下方【为什么值得读】"
                                 "【本书元问题】【系列收益承诺】料)\n" + _card_open
                                 + "本集③拍=硬核宣言+作者\n" + _ep_facts
                                 + f"禁渗后续集核心概念{_nc_tip}\n" + _hook_extra)
        elif _is_finale:
            # 0914 行动册集; 1005 密度爆炸令 (用户: 绝对的干, 绝对的信息密度爆炸):
            # K件工具逐件一页精炼, 每页三件套 (与宪法【行动册集】块同向 — 双端锚定)
            _secrets_all = []
            for e in sorted(book.episodes, key=lambda x: x.ep_index):
                if not (1 < e.ep_index < _total_eps):   # 只收工具集的秘籍 (头尾不占工具位)
                    continue
                sc = str((e.roadmap_json or {}).get("本集秘籍") or "")
                if sc:
                    _secrets_all.append(f"第{_cn(e.ep_index - 1)}件: {sc}")
            _secrets_block = "\n".join(_secrets_all)
            _hint_ep_type = ((f"首行固定输出「打字卡：{_card}」(书级固定卡一字不改)。\n" if _card else "")
                             + f"ep类型: 行动册集 (末集) — {_cn(_tool_n)}件工具逐件一页精炼, "
                             "每页三件套/宁深勿全/零空转等规则见宪法 §3.7B。\n"
                             # 1019 去书疤痕: 旧地板 1250-1380 是 300s 手调值且低于平台包络
                             # 下限 — 统一按本集 target 的修复带动态取 (跨时长书不再失真)
                             f"字数地板: 成品 {word_band(float(ep.target_duration_sec or 300))[0]}"
                             f"-{word_band(float(ep.target_duration_sec or 300))[1]} 字 "
                             "(只到三件套骨架没到地板 = 未装订完)。\n"
                             f"【{_cn(_tool_n)}件工具全文(逐件精炼成页)】\n{_secrets_block}\n")
        elif _is_tool_ep:
            # 1126: 回顾段三合一/痒点钩/钩≠邀请等规则在宪法 §3.3; 这里只留本集数据
            _hint_ep_type = (f"ep类型: 工具集 (本集=第{_cn(ep.ep_index - 1)}/{_cn(_tool_n)}件, "
                             "一集完整交付一件工具; 结构见宪法 §3)。\n" + _hook_extra)
        else:
            _hint_ep_type = ""
        _form_hints = (("判定式" in _secret or "判定法" in _secret,
                        "秘籍讲法=问答推演: 带观众把判定问题问出来→两种答案→各自推论, 让人当场对号。"),
                       ("清单" in _secret, "秘籍讲法=逐项过: 每项一句判断标准+一个反例, 像打勾一样过完。"),
                       ("自测表" in _secret or "自测" in _secret, "秘籍讲法=带着自问: 抛出每个自测问题后停半拍, 再给判读方式。"),
                       ("标准卡" in _secret or "定义" in _secret, "秘籍讲法=替换式: 明说「把旧标准X换成新标准Y」, 给一个前后对比例。"),
                       ("行动册" in _secret or "工具" in _secret, "秘籍讲法=装订式: 按序号串起每件工具, 每件一句怎么用。"))
        _fh = next((h for k, h in _form_hints if k), "")
        _hint_secret = f"本集秘籍 : {_secret}\n{_fh}\n" if _secret else ""
    else:
        _hint_plain = ("7. 书中专业概念 (本书的概念/机制名) 口播必须翻译成大白话，"
                       "用宝妈/婚姻/亲子/职场的生活例子解释（“你说得好”不如“你一听就懂”），不裸甩专业术语。\n")
        _hint_hook = ("8. 结尾抛一个生活化钩子问题（绑定夫妻矛盾/亲子拉扯/职场委屈/讨好型内耗），"
                      "自然引导观众留言或追下集，不空洞求关。\n")
        _self_ban = "'我是XX/我是静姐'自称"
        _hint_views = ""   # 静读书不走视角适配 (0908 老谭侧专属)
        _hint_ep_type = ""
        _hint_secret = ""
    # ── 附加指令: 动态硬数据, 优先级高于模板 ──
    # 0912: 语速 4.7→4.6 (2.5 实测锚); 0907: 字数基线按目标时长动态换算 — 旧硬编码 2800-2950 按 600s
    # 设计, 老谭读书 300s 时误导 LLM 写超一倍 (155句/3166字/11分钟实锤)。
    # 1018 C4a: 语速 4.6→SPEECH_RATE=5.0 (《定位》7 集实测 median 4.974); 单带改弹性带
    # (北斗星第3条 字数=弹性工具): 严格≤软带上限 (相对带∩平台包络), 推荐 带下限~cap。
    _dur = float(ep.target_duration_sec or 600)
    _wb_lo, _wb_hi, _wb_hlo, _wb_hhi = word_band(_dur)
    _cap_chars = int(_dur * SPEECH_RATE)
    _char_lo, _char_hi = _wb_lo, min(_cap_chars, _wb_hi)
    _n_labels = len(labels)                 # 1126: 工具集 7 段 (含锚段), 头尾 6 段 — 旧文案写死「6 个」
    _n_eps = len(book.episodes) or 6        # (_total_eps 只在老谭分支里定义, 共用段此处自算)
    sys_p = (
        base
        + "\n\n【本集附加指令 · 优先级高于模板】\n"
        + f"1. 本集：第{ep.ep_index}集，目标时长 {ep.target_duration_sec:.0f}s，主题：{ep.title}。\n"
        + f"2. 六段弹性标签（逐字保留，作为段落标题）：\n{label_table}\n"
        + (f"1b. 本集核心问题（痛点锚 — 痛点共鸣段对它开刀, 钩子与结尾困境同源）: "
           f"{str(_rm.get('核心问题') or '')}\n" if _rm.get('核心问题') else "")
        + f"   【】括号是标签专用符号：除上述 {_n_labels} 个标签行外，正文任何位置禁止使用【】"
          "（含引用/强调/批注/小标题）——需要强调时用引号或破折号。\n"
        + f"3. 各段参考字数（{SPEECH_RATE} 字/秒）：{char_hints}。\n"
        # 1126 宪法单源化: 老谭线以下只留本集数据 (规则本体在 config/laotan-book.txt, 此前这里手抄
        # 第二份与模板打架); 静读书线字符串原样不动 (隔离铁链)
        + ((f"4. 字数基线（硬校验, 按目标时长 {_dur:.0f}s 换算）："
            f"全文正文严格≤{_char_hi}字、推荐{_char_lo}-{_char_hi}字，宁短勿超。\n"
            f"5. 必须输出全部 {_n_labels} 个标签行，末段终点≈目标时长±10%。\n"
            "6. 其余规则以宪法为准 (§1 发布红线 / §3 结构件序 / §5 交稿自检)。本集集型: "
            f"第{ep.ep_index}集"
            + (" (首集, 无回顾段)" if ep.ep_index == 1 else
               " (收官集, 无下集预告)" if ep.ep_index >= _n_eps else "")
            + f"; 全套共 {_n_eps} 集。\n") if _is_laotan else
           (f"4. 字数基线（硬校验, 按目标时长 {_dur:.0f}s 换算, 覆盖模板基线数字）："
            f"全文正文严格≤{_char_hi}字、推荐{_char_lo}-{_char_hi}字，宁短勿超。\n"
            + f"5. 必须输出全部 {_n_labels} 个标签行，末段终点≈目标时长±10%；**语义段落之间空一行**"
            "（空行=段界 — 音频断包/段落气口/分镜切场全按它切, 标签行下每个独立语义单元"
            "自成一段, 禁整节连排不空行; 单换行=同段内的句行）。\n"
            + "6. 约束：书中论证与案例≥60%（书为主体，与模板一致），场景/类比/解读等迁移≤40%；观点须可追溯来源，"
            "严禁编造书中不存在的观点；中性表述，禁“你一定/你必须/相信我/震惊/颠覆”；"
            "3处以上日常场景化举例；第1集无回顾（该段写痛点共鸣+引入书籍），"
            f"第{_n_eps}集收尾无预告（写系列完结语）；金句无逐字出处只转述不挂引号。"
            "**数字形态按语义直写**（系统零转换, 字幕直出稿原文）：真数量/序数/百分比用阿拉伯"
            "（3年前、第5条、10%、1984年、12个月）；不定冠词的“一”用中文（这一集、一本、"
            "一个、一天、再来一次）。合成读音由系统转换, 你只管语义形态。"
            "不要加身份段/结尾落款（系统后处理注入）；全稿禁止任何位置出现"
            + _self_ban + "——自我介绍由系统注入, 创作层只写内容本身。\n"))
        + _hint_plain
        + _hint_hook
        + _hint_views + _hint_ep_type + _hint_secret
        + ("" if _is_laotan else
           "9. 规避治疗承诺词：禁'疗愈/治疗/治愈/心理诊疗'，统一'觉察/梳理/看见/练习'；"
           "禁绝对化（最/唯一/顶级/天花板）、迷信（好运/辟邪/转运）、金融（赚钱/暴富/稳赚不赔）、引流（微信/私信我/完整版在xx）。\n")
        + str(10 if not _is_laotan else 7)       # 老谭线第 7/8/9 条规则已入宪法, 序号顺延
        + ". 正文末尾另起一段附严格 JSON 块 {\"coverage\":[str]} 列本集知识点"
          "（不计入字数），该块之后禁止再输出任何文字。\n"
    )
    # Gate B (2026-08-19): 书线合规红线注入 — 配置驱动, 规则集升版自动生效
    rules = load_book_rules()
    hr = " / ".join(v for k, v in (rules.get("high_risk_delete") or {}).items() if not k.startswith("_"))
    mr = " / ".join(v for k, v in (rules.get("medium_risk_rewrite") or {}).items() if not k.startswith("_"))
    mn = " / ".join(v for k, v in (rules.get("minor_risk_framing") or {}).items() if not k.startswith("_"))
    safe = (rules.get("safe_formulas") or ["这本书提出……（书中观点）"])[:2]
    sys_p += (
        f"\n平台合规红线(书线): 禁[{hr}]; 转述改写[{mr}]; 逻辑红线[{mn}]; "
        f"书中观点一律视角限定, 可用{' / '.join(safe)}; L0 精华若有「合规备注」节必须遵守。"
    )
    # 2026-08-21 Gate B 强化: 关键规则单独成行硬约束 (整行拼接权重低, 逐条必守)
    def _rule_text(group: str, key: str) -> str:
        v = (rules.get(group) or {}).get(key)
        return v if isinstance(v, str) else ""
    hard_lines = []
    abs_claim = _rule_text("medium_risk_rewrite", "absolute_claims")
    qual_disc = _rule_text("medium_risk_rewrite", "qualification_disclaimer")
    map_ban = _rule_text("minor_risk_framing", "reality_mapping_ban")
    heal_ban = _rule_text("minor_risk_framing", "healing_vocab_ban")
    scene = _rule_text("minor_risk_framing", "audience_scene")
    abs_ban = _rule_text("minor_risk_framing", "absolute_claims_ban")
    prom_ban = _rule_text("minor_risk_framing", "promise_ban")
    super_ban = _rule_text("minor_risk_framing", "superstition_ban")
    fin_ban = _rule_text("minor_risk_framing", "finance_claims_ban")
    ext_ban = _rule_text("minor_risk_framing", "external_link_ban")
    if abs_claim:
        hard_lines.append(f"1. 书中观点限定: {abs_claim}")
    if qual_disc:
        hard_lines.append(f"2. 资质边界: {qual_disc}")
    if map_ban:
        hard_lines.append(f"3. 不映射现实: {map_ban}")
    if heal_ban:
        hard_lines.append(f"4. 禁治疗承诺词: {heal_ban}")
    if scene:
        hard_lines.append(f"5. 受众场景: {scene}")
    if abs_ban:
        hard_lines.append(f"6. 禁绝对化用语: {abs_ban}")
    if prom_ban:
        hard_lines.append(f"7. 禁虚假承诺: {prom_ban}")
    if super_ban:
        hard_lines.append(f"8. 禁迷信用语: {super_ban}")
    if fin_ban:
        hard_lines.append(f"9. 禁金融承诺: {fin_ban}")
    if ext_ban:
        hard_lines.append(f"10. 禁站外引流: {ext_ban}")
    if hard_lines:
        sys_p += "\n【合规硬约束 · 逐条必守(优先级最高, 与上面汇总同源)】\n" + "\n".join(hard_lines)
    # 2026-08-22: 全系统统一限流词注入 (config/compliance_common.json — 拆书/新闻线共用)
    # 0912 合并 (用户令): 删此处二次注入 — 模板加载器 (_load_prompt_template) 已统一注入,
    # 双注实锤 (02_sys 留档红线块 ×2), 纯 token 浪费。
    # 2026-08-23: 口播稿质量标准 — 系统性防 5 类硬伤 + 口语化示范 (用户验收迭代 v2)
    # 1126 宪法单源化: 老谭线这十条已并入 config/laotan-book.txt (§3.1/§3.5/§4.1/§4.5/§4.6),
    # 不再二次注入; 静读书模板 (jingshu-book.txt) 无对应条目, 原样保留
    _quality_block = (
        "\n【口播稿质量标准 · 成片前硬性自查】\n"
        "1. 口语化: 像真人聊天, 禁书面腔/AI腔. 手法 (按本集内容现造, 禁照抄示例):\n"
        "   · 心理概括 → 脑内原声 (\"从不敢说不\"→那个\"不\"字反反复复没说出口式)\n"
        "   · 行为概括 → 带情绪的动作 (\"你笑着说好\"→满心不情愿也还是应了下来式)\n"
        "   · 抽象比喻 → 中国人熟悉的日常物件比喻 (贴本集话题现造)\n"
        "   · 书面动词 → 口语动词 (\"看一看\"→\"聊聊\")\n"
        "2. 忠实原文: 引用书中台词/金句/对话必须与原文一字不差, 且用 ⟦⟧ 包裹 "
        "— ⟦⟧ 是原话保护标记, 后续处理见标记一字不改; 禁改写/概括/编造; 拿不准就不引.\n"
        "3. 角色连续性: 书中人物首次出现必须一句话介绍身份(是谁、什么关系), 不能直接进对话.\n"
        "4. 生活常识: 场景/对话符合真实生活 (人情往来按常识写, 禁港台剧腔/教科书腔).\n"
        "5. 反讽引号: 反讽/语境相反义/强调词必须加中文引号(“”) — "
        "字幕会保留引号, 不加引号就露馅. 不加引号=没读懂反讽.\n"
        "6. 禁写写作指令: 全稿只能是给观众听的话, 禁止把写作要求/提示语写进口播稿 "
        "(如\"最后留一个生活钩子\"\"这里举例\"这类绝不能出现).\n"
        "7. 段落去重: 每段讲新点, 同一概念/例子全稿只讲一次; 后段不得重复前段已讲的定义或场景.\n"
        "8. 比喻贴语感: 比喻须用中国人熟悉的日常意象, 与论证严格对应.\n"
        "9. 生造缩合词禁: 动词搭配逐个读出声自查 — 口播里没人在说的两字缩合=车祸\n"
        "   (\"手掏\"✗→\"掏钱的\"✓; \"嘴上说的和手掏的不一样\"✗). 拿不准就展开成完整说法.\n"
        "10. 量词与列举物严格对应: 说\"三个字\"后面必须真是三个单字; 列的是词组就说\"三个词\";\n"
        "    \"写三个字\"然后列\"广告主/用户/补贴\"=错配. 列举完回读一遍核对.\n"
    )
    if not _is_laotan:
        sys_p += _quality_block
    # 2026-08-25: 女性目标人群语感法则 (用户对第2集逐句验收提炼) — 教判断标准, 不是词表:
    # 同一个意思换表达, 观众感受完全不同; 表达可变, 法则不变.
    # 0912 删② (用户令): 女性语感按线分流 — 静读书 (女性受众) 专属, 老谭线 (男性为主) 剥离
    if not _is_laotan:
        sys_p += (
            "\n【女性目标人群语感 · 人设定律】(观众=25-50岁女性, 创作前先读懂再动笔)\n"
        "总纲A · 人群跨度: 25岁和45岁的女性共用这套稿. 措辞必须落在'全跨度大众共识', "
        "只对年轻段有效的'怯懦/小女生'表达, 45岁观众看着就不是自己 — 取公约数, 不取极端.\n"
        "总纲B · 人设复利: 单句改不改都过得去, 但每句都在给主播人设记账. "
        "主播的位置是'清醒的共情者'——看得懂讨好, 但不活成讨好. 台词把'懂事退让'写多了, "
        "人设就从'帮你说话的明白人'滑向'受气包闺蜜', 长期掉粉.\n"
        "法则1 · 心理原声化: 人物反应写脑内第一人称原声, 不写作者的心理概括. "
        "反例→正例: '马上在自己身上找原因' → 第一反应是'我又怎么了'.\n"
        "法则2 · 自我合理化话术: 讨好者不说'我讨好', 说'我顾家'. 行为要用当事人给自己找的台阶呈现. "
        "反例→正例: '把家务全包了' → '顺理成章地调整了生活重心'; "
        "'怪自己要求太高' → '怪自己太讲究形式'. 注意: 自责只能落在'我可以不计较'(形式主义/想开了), "
        "绝不落在'我不该有要求'(要求太高/太贪心) — 后者暗示女性正常诉求是过错, 冒犯观众.\n"
        "法则3 · 憋屈剂量控制: 一个场景示弱只给一层, 语境已立住就不再叠加. "
        "反例→正例: 忘了纪念日这个语境已经够憋屈, 口边的话是'没关系'就够了, "
        "再加一句'你忙'就成了叠层示弱 — 观众的同情有配额, 超额就从共鸣变反感.\n"
        "法则4 · 大众词优先于病理词: 台词要落在'大多数女性真说得出口的话'. "
        "反例→正例: 职场被抢功, 口边是'没事'(强装大度, 大众常态), 不是'没关系'(认怂退让, 小众). "
        "'强装大度'人人有共鸣, '怯懦'只有少数人对号入座.\n"
        "法则5 · 歧义审计: 逐句自查'这个词在女性读者耳朵里有没有第二种解读'. "
        "反例→正例: '随叫随到'有歧义误读, 换'恨不得24小时在线'.\n"
    )
    if ep.ep_index == 1 and rules.get("opening_disclaimer"):
        # 2026-08-21 免责视觉化: 免责不上口播(省开篇黄金时间), 由成片首帧右上角字幕呈现
        sys_p += ("\n强制免责(视觉化, 不上口播): 系统会在成片首帧画面右上角加免责字幕"
                  "('以下仅为这本书的作者观点…'), 口播稿不要念免责声明, "
                  "把开篇 0-3 秒黄金时间留给痛点钩子。")
    # 2026-08-22 逐集按单元消费: 从 roadmap 的 unit_id 取对应主题单元素材 (core_claim/概念/共鸣/类比/敏感),
    # 评论按 unit_id 过滤; 用单元概念在 L0 章节定位 quotes/cases.
    unit_block = ""
    unit_comments = inp.get("comment_layer") or []
    l0_unit = None
    if ep.roadmap_json and ep.roadmap_json.get("unit_id"):
        _r, units = _l0_facing(book)
        l0_unit = next((u for u in units if u.get("id") == ep.roadmap_json["unit_id"]), None)
        if l0_unit:
            unit_block = (
                f"\n【本集主题单元 · 素材】(优先级高于全书输入)\n"
                f"- 单元:{l0_unit.get('id')}《{l0_unit.get('title')}》\n"
                f"- 核心主张:{l0_unit.get('core_claim', '')}\n"
                f"- 概念:{','.join(str(c) for c in (l0_unit.get('concepts') or []))}\n"
                f"- 读者共鸣:{';'.join(str(r) for r in (l0_unit.get('reader_resonance') or []))}\n"
                f"- 类比钩子:{';'.join(str(a) for a in (l0_unit.get('analogy_hooks') or []))}\n"
                + (f"- 敏感:{l0_unit['sensitive'].get('level', '')} 安全讲法:{l0_unit['sensitive'].get('safe_angle', '')}"
                   if l0_unit.get("sensitive") else "")
            )
            unit_comments = [c for c in unit_comments if c.get("unit_id") == l0_unit["id"]]
    # L0 章节定位 (单元概念命中 → 该章 quotes/cases 注入)
    # 0912 拐棍切换 (樊登前置架构): 有樊登全书稿+总纲切片 → 拐棍=确定性切片,
    # 不再逐集跑樊登; 旧书无稿走 legacy 逐集樊登 (原路径不动)
    _fd_slice_out = ""
    if _is_laotan and not __import__("os").environ.get("BOOK_DISABLE_FANDENG"):
        # ep1 拼装式开局在: 常规"重讲"拐棍让位 (前三段已逐字锁定, 再喂切片会诱导重写)
        _skip_slice = bool(_fd_open_paras) and ep.ep_index == 1
        try:
            from .fandeng_full import load_fandeng_full, slice_paragraphs
            _sl = (ep.roadmap_json or {}).get("樊登切片") or {}
            if _sl.get("start_p") and _sl.get("end_p") and not _skip_slice:
                _ff_text = load_fandeng_full(book.book_title)
                if _ff_text:
                    _fd_slice_out = slice_paragraphs(
                        _ff_text, int(_sl["start_p"]), int(_sl["end_p"]))
                    logger.info("[book] 拐棍=樊登全书稿切片 P%s-P%s (%d字)",
                                _sl["start_p"], _sl["end_p"], len(_fd_slice_out))
                    if not _fd_slice_out:
                        logger.warning("[book] 切片范围空 (P%s-P%s 越界?), 回退逐集樊登",
                                       _sl["start_p"], _sl["end_p"])
        except Exception as exc:
            logger.warning("[book] 切片拐棍加载失败, 回退逐集樊登: %s", exc)
    # L0 命中章节名 (切片模式下 L0 原文节选只取这些章, 替代从头切8000字)
    _hit_ch_titles: set[str] = set()
    _hit_ch_blobs: list[str] = []
    unit_quotes_cases = ""
    unit_concepts: set[str] = set()   # 0926 案例库接线: 概念键预置 (L0缺料时保底空集)
    try:
        from app.services.book_service.l0 import _l0_dir
        l0_path = _l0_dir(book.book_title) / "l0-chapter-v1.json"
        if l0_path.exists() and l0_unit:
            l0 = json.loads(l0_path.read_text(encoding="utf-8"))
            unit_concepts = set(str(c) for c in (l0_unit.get("concepts") or []))
            hit_ch = [ch for ch in l0.get("chapters", [])
                      if any(str(c.get("name", "")) in unit_concepts or
                             any(str(c.get("name", "")) == uc for uc in unit_concepts)
                             for c in (ch.get("concepts") or []))]
            # 0912 内容锚命中: 整词精确匹配对不上总编剧造词 (u02"付费主体" vs 章概念
            # "付费电视商业模式" 0命中实锤 — 与料仓整节兜底同病根)。切片=本集真实内容,
            # 拿它与章节概念做 bigram 重叠打分取 top3, 与精确命中取并集。
            if _fd_slice_out:
                def _bg(s: str) -> set[str]:
                    return {s[i:i + 2] for i in range(len(s) - 1)}
                _anchor = _bg(_fd_slice_out[:1200] + "、".join(unit_concepts)
                              + str(l0_unit.get("core_claim") or "")[:150])

                def _ch_score(ch) -> float:
                    blob = ("、".join(str(c.get("name", "")) for c in (ch.get("concepts") or []))
                            + str(ch.get("title") or ""))
                    return len(_anchor & _bg(blob)) / max(1, min(len(_anchor), 60))

                _scored = sorted(((_ch_score(ch), ch) for ch in l0.get("chapters", [])),
                                 key=lambda x: x[0], reverse=True)
                _extra = {id(ch) for ch in hit_ch}
                for sc, ch in _scored[:3]:
                    if sc >= 0.10 and id(ch) not in _extra:
                        hit_ch.append(ch)
                        _extra.add(id(ch))
                if hit_ch:
                    logger.info("[book] 章节内容锚命中: %s (切片%d字)",
                                [str(ch.get("title") or "")[:12] for ch in hit_ch[:4]], len(_fd_slice_out))
            _hit_ch_titles = {str(ch.get("title") or "") for ch in hit_ch} - {""}
            # 命中章节自带文本 (L0原文节选直接吃它 — source_path 是蒸馏txt单章«全文»,
            # 回原书按名匹配永远 0 命中, 23:57 实锤)
            _hit_ch_blobs = [f"【{str(ch.get('title') or '')[:24]}】{str(ch.get('text') or ch.get('summary') or '')}"
                             for ch in hit_ch if (ch.get("text") or ch.get("summary"))]
            qs = [q for ch in hit_ch for q in (ch.get("quotes") or [])][:6]
            cs = [c for ch in hit_ch for c in (ch.get("cases") or [])][:4]
            if qs or cs:
                unit_quotes_cases = "\n【本单元书内金句/案例】\n"
                if qs:
                    unit_quotes_cases += "金句: " + " / ".join(str(q.get("text", ""))[:60] for q in qs) + "\n"
                if cs:
                    unit_quotes_cases += "案例: " + " / ".join(str(c.get("desc", ""))[:60] for c in cs) + "\n"
            # 2026-08-22: 源头书注入 — 本书相关章节引用的书/理论 (reference_library 消除孤岛, 逐集内容关联)
            refs = []
            for ch in hit_ch:
                for r in ch.get("references") or []:
                    nm = str(r.get("name", "")).strip()
                    if nm and nm not in refs:
                        refs.append(nm)
            if refs:
                unit_quotes_cases += f"\n【本书相关章节引用的源头书/理论(可自然带出, 不硬塞)】{', '.join(refs[:5])}\n"
            # 2026-08-22: 相关人物/实体注入 — 消除 entities 孤岛 (讲情节/案例时自然称呼)
            ents = []
            for ch in hit_ch:
                for e in (ch.get("entities") or []):
                    nm = str(e).strip()
                    if nm and nm not in ents:
                        ents.append(nm)
            if ents:
                unit_quotes_cases += f"\n【本单元相关人物/实体(讲情节或案例时自然带出, 勿平铺罗列)】{', '.join(ents[:5])}\n"
    except Exception:
        pass
    # v2 料仓取料 (0908 用户令·全迁): sections/ 故事库+方法与清单, 按本集概念过滤
    # 0912 樊登前置: 切片模式下故事库不再喂 (拐棍=切片, 叙事已由樊登稿统一分配);
    # 0926 硬核层接线: 公共案例库 (概念匹配) + 可引用原句加厚 (原书锚段直引唯一合法来源)
    try:
        from app.services.book_service.l0 import _l0_dir as _l0d
        _kw = ("、".join(sorted(unit_concepts)[:12])
               + "、" + "、".join(str(k) for k in ((ep.roadmap_json or {}).get("概念") or []))
               + "、" + str((ep.roadmap_json or {}).get("主题") or "")
               + "、" + str((ep.roadmap_json or {}).get("工具名") or "")
               + ("、" + str(l0_unit.get("core_claim") or "")[:100] if l0_unit else ""))

        def _bg2(s: str) -> set[str]:
            return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else set()

        _ak = _bg2(_kw[:500])
        # 1019 一案一库: 本书库优先 + 公共库兜底; 存量书无本书库 lazy 现产一次
        _book_bank = _l0d(book.book_title) / "案例库-本书.json"
        if not _book_bank.exists():
            from app.services.book_service.creation_steps import (
                build_book_cases as _bbc,
            )
            try:
                _bi = _bbc(book)
                if _bi:
                    logger.warning("[book] 本书案例库 lazy 生成未成: %s", "; ".join(_bi))
            except Exception as _exc:  # noqa: BLE001
                logger.warning("[book] 本书案例库 lazy 兜底异常: %s", _exc)
        _cases: list[dict] = []
        _seen_names: set[str] = set()
        for _cp in (_book_bank, _l0d(book.book_title).parent / "案例库.json"):
            if not _cp.exists():
                continue
            for _c in (json.loads(_cp.read_text(encoding="utf-8")).get("cases") or []):
                _n = str(_c.get("name") or "")
                if _n and _n not in _seen_names:
                    _seen_names.add(_n)
                    _cases.append(_c)
        if _cases:
            # 1126: 老谭线的收口句按集号轮换 (附加指令注入「本集收口句」, 见 _closing_line);
            # 静读书线无此注入, 保留原固定句式说明
            _closing_ref = ("收口句用附加指令给的「本集收口句」, 全篇仅此一句" if _is_laotan else
                            "收口句只收口不评企业 (如「这个做法跟书里讲的道理是一回事」), "
                            "同款全篇≤1次, 禁用「印证了书中观点」式论文腔")

            def _cscore(c: dict) -> int:
                blob = c["name"] + "、".join(str(t) for t in (c.get("concepts") or []))
                s = sum(5 for t in (c.get("concepts") or []) if str(t) and str(t) in _kw)
                return s + len(_bg2(blob) & _ak)
            _hit = [c for c in _cases
                    if c.get("status") == "可用" and _cscore(c) > 3]
            _hit = sorted(_hit, key=_cscore, reverse=True)[:6]
            if _hit:
                _lines = [f"- {c['name']} [{c.get('role')}|{c.get('fame')}] "
                          f"概念: {'/'.join(c.get('concepts') or [])}\n"
                          f"  事实: {'；'.join(c.get('facts') or [])}\n"
                          f"  边界: {c.get('boundary') or ''}" for c in _hit]
                unit_quotes_cases += ("\n【案例库·本集概念匹配 (1019 本书定制库优先+公共库; "
                                      "主案例与反例必须从此选, "
                                      "每集至少 1 条案例落进拆解一/二/三 — 按与该块概念的贴合度自由选位, "
                                      "不限固定槽 (1019 用户令①); 只点名不展开=未落位, 零落位=废稿; "
                                      "主案例只准国民级; 每案必答 为什么起效/什么时候失效, "
                                      "边界字段是预埋答案; 库外案例=提名制待审; "
                                      "大厂案例口径三则: ①只述管理动作禁评企业好坏 "
                                      f"({_closing_ref}) "
                                      "②引入句必带信源限定词, 口播化带出 "
                                      "(当年/早期/媒体报道过/财报披露/访谈, "
                                      "禁「公开报道显示，」式论文腔开头) "
                                      "③只用2020年前大量公开报道事件, 2021+一律不收)】\n"
                                      + "\n".join(_lines) + "\n")
                logger.info("[book] 案例库命中 %d 案: %s", len(_hit),
                            "、".join(c["name"] for c in _hit))
            else:
                # 0926 用户实锤 ep2 零中国品牌视角: 库无匹配≠可静默退回纯书内案例 —
                # 中国案例是每集硬指标, 无匹配必须走提名制 (宪法+注入同向铁律);
                # 提名路径=用户传授的推导启发框架 (0926)
                unit_quotes_cases += ("\n【中国品牌案例硬指标】案例库无本集概念匹配 — 必须走提名制: "
                                      "按推导框架自寻 — ①问\"这个品类里第一是谁、第二第三更迭过谁\""
                                      "(各品类都有排位史); ②只用2020年前事件 (1019 北斗星第8条: "
                                      "大量公开报道沉淀的公知史, 2021+一律不收, 禁AI编撰故事); "
                                      "③目标池=A股/港股上市的行业绝对龙头 (沪深京港, 老二老三不收; "
                                      "黑名单品牌不收: 见案例库铁律; 未上市不收, 唯一特例华为); "
                                      "④从人设从事领域联想。"
                                      "提名 ≥1 个中国品牌案例 (只用公知口径骨架, 禁编细节数字), "
                                      "讲机制两问 (为什么起效/什么时候失效), 备注标\"待审\"给人闸; "
                                      "零中国案例=废稿。"
                                      "口径三则 (与案例库同规): 选题只用2020年前大量公开报道的公知史 "
                                      "(2021+事件一律不收 — 北斗星第8条); "
                                      "引入大厂案例的句子必带信源限定词, 口播化带出 — 当年/早期/"
                                      "媒体报道过/财报披露 "
                                      "(例: '这事当年媒体就报过——海尔1985年当众砸了76台冰箱'; "
                                      "禁「公开报道显示，」式论文腔开头); "
                                      "只描述管理动作、禁评企业伟大/失败, "
                                      + _closing_ref + "。\n")
        _q_p = _l0d(book.book_title) / "sections" / "可引用原句.txt"
        if _q_p.exists():
            _ql = [l.strip().strip('"“”') for l in _q_p.read_text(encoding="utf-8").splitlines()
                   if len(l.strip()) >= 12]
            _ql = [q for q in _ql if len(_bg2(q) & _ak) >= 2][:8]
            if _ql:
                unit_quotes_cases += ("\n【可引用原句 (原书锚段的直引唯一合法来源; "
                                      "引用前校对OCR错字; ⟦⟧包裹输出)】\n"
                                      + "\n".join(f"- {q}" for q in _ql) + "\n")
                logger.info("[book] 可引用原句加厚 %d 句", len(_ql))
    except Exception as exc:  # noqa: BLE001 — 接线失败不断生成, 宪法降级为无库运行
        logger.warning("[book] 案例库/可引用原句接线失败 (跳过): %s", exc)
    # 0913 料5方法清单默认关 (用户令: 与料2b秘籍重复, 全集零用) — 切片模式料仓整停,
    # legacy 路径 (无切片) 保持旧行为不动
    # 1005 治本令 (用户: 守着宝库要饭 — L0 蒸馏层利用率审计实锤): 切片模式按集型重开 —
    #   工具集喂「方法与清单」(判定刻度的正源, 治秘籍空转) / 收官集喂「方法与清单+故事库」
    #   (1005 三件套铁律: 过线判据/误用反例的料源); ep1 大钩子集维持整停 (拼装开局零杂料)。
    _feed_secs: list[tuple[str, str, int]] = []
    if not _fd_slice_out:
        _feed_secs = [("故事库", "本集相关故事(叙事体, 保留年份/人物/代名作)", 2500),
                      ("方法与清单", "书中方法/清单(含边界, 本集秘籍的料)", 1500)]
    elif _is_tool_ep:
        _feed_secs = [("方法与清单",
                       "书中方法/清单(本集秘籍的判定刻度料 — 判定必须落在这些清单上, 禁自造刻度)", 1500)]
    elif _is_finale:
        # 1005 用户料单令: 末集喂十节全料 (除可引用原句 — 收官集不逐字引书),
        # 每节允许"一句半句"地用 — 判据/误用/收口反调的料源; cap 防厚书撑爆预算
        _feed_secs = [("方法与清单",
                       "书中方法/清单(每页三件套·过线判据的正源 — 判据必须落在这些清单上)", 2000),
                      ("故事库", "本集相关故事(误用反例/叙事钉, 叙事体保留年份/人物/代名作)", 1500),
                      ("核心概念与机制", "书中概念与机制(判定逻辑的底料)", 600),
                      ("反模式与坑", "书中反模式与坑(误用警告的正源)", 400),
                      ("一页核", "全书一页核(总装订顺序的骨架)", 350),
                      ("核心哲学", "全书核心哲学(收口反调的料)", 300),
                      ("成功路径", "全书成功路径(装订顺序参考)", 300),
                      ("元问题", "全书元问题(收口呼应)", 150)]
    if _feed_secs:
        try:
            from app.services.book_service.compliance_gate import sanitize_material
            from app.services.book_service.distiller import load_section
            _rm_concepts = [str(c) for c in ((ep.roadmap_json or {}).get("概念") or [])]
            _sp = book.source_path or ""
            # 1019 排重令①: 兄弟集已用故事先剔除 (生成顺序 2..N-1→1→N, 故比对全部
            # 已有稿兄弟集, 不止低集号); 剔完再概念过滤, 0 命中回退也吃排重后文本
            _sib_text = "".join(e2.script_text or "" for e2 in book.episodes
                                if e2.ep_index != ep.ep_index)
            for _sec_name, _label, _cap in _feed_secs:
                _t = load_section(book.book_title, _sec_name)
                if not _t:
                    continue
                if _sec_name == "故事库" and _sib_text:
                    _noise = (book.author or "") + (book.book_title or "")
                    _t, _dropped = _drop_used_stories(_t, _sib_text, _noise)
                    if _dropped:
                        logger.info("[book] 第%d集 故事库排重: 剔除兄弟集已用 %d 条 (%s)",
                                    ep.ep_index, len(_dropped), "、".join(_dropped[:5]))
                    if not _t.strip():
                        logger.warning("[book] 第%d集 故事库条目全被兄弟集用过, 本集停喂故事库 (走提名制)",
                                       ep.ep_index)
                        continue
                if _rm_concepts:
                    _paras = [p for p in re.split(r"\n\s*\n", _t)
                              if any(k and k in p for k in _rm_concepts)]
                    if _paras:
                        _t = "\n\n".join(_paras)
                    else:
                        # 1019 排重令②: 废静默回退 — 0 命中照回退但必须留痕 (此前 5/7 集
                        # 概念自造词 0 命中无声吃全量头部截断, 多集共享前13条池)
                        logger.warning("[book] 第%d集 概念(%s…) 在%s 0 段命中, 回退排重后全量",
                                       ep.ep_index, "/".join(_rm_concepts[:3]), _sec_name)
                _safe_t, _ = sanitize_material(_t[:_cap], book.book_title, source_path=_sp)
                if _safe_t.strip():
                    unit_quotes_cases += f"\n【{_label}】\n{_safe_t.strip()}\n"
        except Exception:
            pass

    # E1 系列预告注入 (2026-08-22 → 0912 用户悟升级): ep1 与 ep6 同构 — ep6=收束汇总
    # 需全集内容, ep1=全集大钩子同样要吃 **2-5 集的实产全稿** (用户令: 稿子+ep1流程=味道),
    # 导览/预告/打字卡从真稿取真实交付物 (秘籍名/数字/金句), 只点名禁展开论证。
    # 生成顺序 2-5 → 1 → 6。
    def _is_tool_ep_of(n: int) -> bool:
        # 工具集判定 (0914 结构参数化): 2..N-1 — ep1 大钩子料只吃工具集实产全稿
        n_all = len(book.episodes) or 6
        return 1 < n < n_all

    series_inject = ""
    if ep.ep_index == 1:
        _later_eps = sorted((e for e in book.episodes if _is_tool_ep_of(e.ep_index)),
                            key=lambda x: x.ep_index)
        _have_scripts = [e for e in _later_eps if (e.script_text or "").strip()]
        if _have_scripts:
            parts = []
            for e in _have_scripts:
                rm = e.roadmap_json or {}
                subj = rm.get("主题") or e.title or ""
                parts.append(f"第{e.ep_index}集《{subj}》实产全稿(已剥段落标签与回顾节):\n"
                             f"{_strip_for_series_feed(e.script_text)[:1400]}")
            series_inject = (
                "\n【系列大钩子 · E1 整集职能】ep1 不只是第一集, 是整个系列的大钩子。\n"
                "下面是各工具集的实产全稿 — 系列导览/预告/打字卡从这里取**真实交付物**"
                "(每集一个差异化动词 + 秘籍名/数字/金句点名); **只点名禁展开** "
                "(后续集的论证/答案是它们的正菜, ep1 展开即剧透违规), 禁凭空许愿。\n"
                + "\n\n".join(parts) + "\n")
        else:
            prev_txt = (ep.roadmap_json or {}).get("系列预告") or ""
            if not prev_txt:
                others = []
                for e in sorted(book.episodes, key=lambda x: x.ep_index):
                    if e.ep_index <= 1:
                        continue
                    rm = e.roadmap_json or {}
                    subj = rm.get("主题") or e.title or ""
                    secret = str(rm.get("本集秘籍") or "")
                    nail = str(rm.get("数据锚点") or "")
                    seg = f"第{e.ep_index}集《{subj}》秘籍:{secret[:40]}"
                    if nail:
                        seg += f"|数字:{nail[:30]}"
                    others.append(seg)
                if others:
                    prev_txt = (f"本系列共{len(book.episodes)}集：" + ";".join(others)
                                + "。预告须动词化 (每集一个差异化动词+半句悬念), 末集=工具全汇总+建议按序听")
            if prev_txt:
                series_inject = (f"\n【系列大钩子 · E1 整集职能】ep1 是整个系列的大钩子 — "
                                 f"系列导览/预告必须引用各集真实交付物 (秘籍名+数字), 禁凭空许愿。"
                                 f"本期开头 20-30 秒预告系列：{prev_txt}"
                                 "（引导关注/追更，具体不空洞，禁止'记得点赞关注'式直白求关）。\n")
        # 系列收益承诺+各集钩子料 (导览总起/每行一钩的料源): 灵魂三问❸是导演提炼的
        # 收益链 (比临场现编强), 黄金三秒钩子是各集现成钩子句 — 导览禁目录腔裸报名
        _soul = inp.get("灵魂三问") if isinstance(inp.get("灵魂三问"), dict) else {}
        _gain = str(_soul.get("gain") or "")
        _hook_lines = []
        for e in sorted(book.episodes, key=lambda x: x.ep_index):
            if not _is_tool_ep_of(e.ep_index):
                continue
            h3 = str((e.roadmap_json or {}).get("黄金三秒钩子") or "")
            sec = str((e.roadmap_json or {}).get("本集秘籍") or "")[:30]
            if h3 or sec:
                _hook_lines.append(f"第{e.ep_index}集({sec}): {h3[:80]}")
        if _gain:
            series_inject += f"\n【系列收益承诺 · 导览总起/收尾承诺必用它的收益链】{_gain}\n"
        if _hook_lines:
            series_inject += ("\n【各集钩子料 · 导览每行一钩从这取 (改写成'第X集, 动词+工具——半句为什么要听')】\n"
                              + "\n".join(_hook_lines) + "\n")

    # 2026-08-22: facing-hooks 注入 (开篇钩子/结尾互动/下集预告) + kernel.why_read (E1 导读)
    hook_block = ""
    try:
        from app.services.book_service.l0 import _l0_dir
        facing_d = _l0_dir(book.book_title) / "facing"
        hooks = json.loads((facing_d / "facing-hooks.json").read_text(encoding="utf-8")).get("hooks", [])
        uid = (ep.roadmap_json or {}).get("unit_id")
        hk = next((h for h in hooks if h.get("unit_id") == uid), None) or (hooks[0] if hooks else None)
        if hk:
            parts = []
            if hk.get("opening_hook"):
                parts.append(f"开篇钩子(3秒): {hk['opening_hook']}")
            if hk.get("closing_question"):
                parts.append(f"结尾互动: 抛生活化问题引导评论→{hk['closing_question']}")
            if hk.get("next_teaser"):
                parts.append(f"下集预告: {hk['next_teaser']}")
            if parts:
                hook_block = "\n【本集钩子·design】\n" + "\n".join(parts) + "\n"
    except Exception:
        pass
    kernel_why = ""
    if ep.ep_index == 1:
        try:
            from app.services.book_service.l0 import _l0_dir
            k = json.loads((_l0_dir(book.book_title) / "facing" / "facing-kernel.json").read_text(encoding="utf-8"))
            if k.get("why_read"):
                kernel_why = f"\n【为什么值得读 · E1 导读必带】{k['why_read']}\n"
        except Exception:
            pass

    # 书三件套实料 (0912 用户令: ep1 书/作者/解决的问题说太少): 作者喂 DB 字段,
    # 元问题喂蒸馏节 — 没实料生成器只能编或略
    book_meta_ep1 = ""
    if ep.ep_index == 1:
        _mq = ""
        try:
            from .distiller import load_section as _ls2
            _mq = (_ls2(book.book_title, "元问题") or "").strip()
        except Exception:
            pass
        if _mq:
            book_meta_ep1 = f"\n【本书元问题 · E1 元问题拍必用】{_mq[:200]}\n"

    # 0913 废料清理 (用户令: 料9a豆瓣/料9b关系意图/料6 L0节选/料5方法清单 全集零用 —
    # 网页版四模块优选全扫零命中): 料8缩成核心主张+关键概念清单, legacy路径冻结不动
    _inp_core = (inp.get("全书核心主张") or {})
    _core_claim = _inp_core.get("value") if isinstance(_inp_core, dict) else str(_inp_core)
    _concepts_top = inp.get("关键概念清单")
    _concepts_s = "、".join(str(x) for x in _concepts_top[:20]) if isinstance(_concepts_top, (list, tuple)) else str(_concepts_top or "")
    _book_brief = ""
    if _core_claim or _concepts_s:
        _book_brief = "\n【全书底座 (概念锚, 非内容源)】"
        if _core_claim:
            _book_brief += f"核心主张：{str(_core_claim)[:150]}\n"
        if _concepts_s:
            _book_brief += f"关键概念：{_concepts_s[:200]}\n"

    # 0912 L0 节选收敛: 切片模式只喂本集命中章节自带文本 (cap 3000); legacy 保持从头 8000 字
    # 0913: 料6 全集零用 → 切片模式停喂 (块保留但置空), legacy 冻结
    _l0_src_block = ""
    if not _fd_slice_out and book.source_path:
        _l0_src_block = (f"\n【L0 来源节选】\n"
                         f"{wrap_source(source_context(book, cap=8000), label='L0原文')}")

    # 0912 修: 剥 _checks/_issues — 上轮生成的体检报告不再回喂下轮提示词 (污染)
    _roadmap_feed = {k: v for k, v in (ep.roadmap_json or {}).items() if not k.startswith("_")}
    # 0913 宪法落地: 料包总则 (user_p 顶部) + ban_list 注入 (sys_p 尾部)
    from .feed_registry import REGULA_BLOCK, REGULA_LAOTAN_LINE, load_ban_list
    _ban_block = load_ban_list()
    if _ban_block:
        sys_p += _ban_block
    # 樊登开局逐字段块 (ep1 拼装式开局): 前三段 ⟦⟧ 锁死 + 后续段降级背景参考
    _fd_open_block = ""
    if _fd_open_paras:
        _ref_tail = ""
        try:
            from .fandeng_full import _paragraphs, load_fandeng_full
            _ref_tail = "\n\n".join(_paragraphs(load_fandeng_full(book.book_title) or "")[3:13])
        except Exception:
            pass
        _fd_open_block = (
            "\n【开局逐字段 · 一字不改 (已成稿全书开场, 质量已验收, ⟦⟧=原话保护标记)】\n"
            + "\n\n".join(f"⟦{p}⟧" for p in _fd_open_paras) + "\n"
            "摆放: 第1段=权威梯六拍之后的故事钩子 (开场口播); 第2-3段=拆解区元问题深挖骨架。"
            "禁增删改一字/换词/压缩/拆段重排; **数字形态原样** (原文数字禁改汉字写法, "
            "如 90% 禁写百分之九十 — TTS 自己会念); "
            "段落标签行只许插在句号处 (标签行不算改动)。\n"
            + (f"\n【全书开场后续段 · 仅背景参考 (是工具集的正菜, 禁整段复述/禁展开论证, "
               f"取一句悬念最多)】\n{_ref_tail}\n" if _ref_tail else ""))
    # 0926 论证骨架层 (用户令"加" — 系统稿与我手写稿差一截的根因: 缺"先想清楚"步):
    # 成稿前一次小 LLM 调用出本集论证设计, 成稿严格按骨架填肉 (动画线两级化同哲学)
    _sk_kept = ""     # 1126: 采纳的骨架 — 落库 roadmap_json._skeleton (手改稿时校验可取) + 留档 03b
    if _is_tool_ep:
        try:
            _SKELETON_SYS = (
                "你是纪录片论证设计师。给这集拆书短视频先做论证设计, 禁写成稿。"
                "输出骨架 (每项一两句, 共300-500字):\n"
                "1. 核心命题: 本集一句话立论, 全稿为证明它;\n"
                "2. 主案例: 是谁、承担什么教学角色; 为什么起效(因果链两三步)、什么时候失效;\n"
                "3. 反面/格局案例: 是谁、证什么边界(前提不满足时的死法);\n"
                "4. 原书锚: 从素材原句里选1-2句, 指向陈述怎么写(用书的论点把案例收拢);\n"
                # 1126 裁决 (拆解三步三种规定打架 → 骨架 > 总纲拆解三步 > 通用形状): 步骤名照总纲,
                # 只有判定类秘籍才套 是什么/判定/话术 — 旧版一刀切, 清单/三条线类秘籍被硬掰
                "5. 三步骨架: 每步教什么、每步一句教学目标; 步骤名照【拆解三步】的叫法 (拆解一/二/三各一步); "
                "判定类秘籍可按 是什么+怎么操作/判定条件/话术模板 分步, 其余形态按秘籍自己的走法分步;\n"
                "6. 个人锚: 人设的哪个实战场景配哪一步。\n"
                "铁律: 案例从素材的案例库匹配项里选(中国品牌优先, 主案例只准国民级), "
                "禁发明素材外案例; 每集至少 1 条案例落进拆解一/二/三 (贴合度选位, 1019 用户令①); "
                "每案必答两问(为什么起效/什么时候失效); "
                "大厂案例口径三则: 只述管理动作禁评企业好坏、引入句带信源限定词且口播化带出"
                "(当年/早期/媒体报道过/财报披露, 禁「公开报道显示，」式论文腔开头)、"
                "只用2020年前大量公开报道事件 (2021+一律不收, 北斗星第8条); "
                "直接输出骨架, 不写口播。")
            _steps_txt = (" / ".join(f"第{'一二三'[i]}步·{s}" for i, s in enumerate(_steps))
                          if isinstance(_steps, list) and len(_steps) == 3 else "(总纲未给, 按秘籍形态分)")
            _sk = _llm().chat(
                _SKELETON_SYS,
                f"【本集主题】{(_rm.get('主题') or '')}\n【概念】{('、'.join(str(k) for k in (_rm.get('概念') or [])))}\n"
                f"【工具名】{(_rm.get('工具名') or '')}\n【拆解三步】{_steps_txt}\n"
                f"【素材(金句/案例库/原句)】\n{unit_quotes_cases[-3500:]}",
                model="pro", temperature=0.4, tag="epgen:skeleton")
            _sk = (str(_sk or "")).strip()
            if 200 <= len(_sk) <= 1500:
                unit_quotes_cases = ("\n【本集论证骨架 (先想清楚再写 — 成稿严格按此填肉: "
                                     "案例与锚句禁现场更换, 每步教学目标禁偏移)】\n" + _sk + "\n"
                                     + unit_quotes_cases)
                _sk_kept = _sk      # 1126: 落库 roadmap_json._skeleton + 留档 03b (见下方生成留档块)
                logger.info("[book] ep%d 论证骨架 ✓ (%d字)", ep.ep_index, len(_sk))
            else:
                logger.warning("[book] ep%d 论证骨架长度异常 (%d字), 降级直出", ep.ep_index, len(_sk))
        except Exception as _exc_sk:  # noqa: BLE001 — 骨架失败不阻断, 降级直出
            logger.warning("[book] ep%d 论证骨架失败 (降级直出): %s", ep.ep_index, _exc_sk)
    user_p = (
        TRUST_DECL + "\n"
        + REGULA_BLOCK
        + _case_ban_text
        + (REGULA_LAOTAN_LINE if _is_laotan else "")
        + f"书名：《{book.book_title}》 第{ep.ep_index}集：{ep.title}\n"
        f"作者：{book.author or '未知'}\n"
        f"本集路线图：{json.dumps(_roadmap_feed, ensure_ascii=False)}\n"
        # 0913 废料清理 (用户令): 全书输入4000字dict dump→缩成核心主张+关键概念清单;
        # _relations_block/_douban_block (料9b) 与 素材精华 (料9a) 零用摘除
        + _book_brief
        + unit_block
        + unit_quotes_cases
        + series_inject
        + _fd_open_block
        + kernel_why
        + book_meta_ep1
        + hook_block
        + f"前序覆盖清单：{json.dumps(coverages, ensure_ascii=False)[:1500]}\n"
        + (f"上集尾部：{(prev.script_text or '')[-200:]}\n本集【回顾+引入】须与之咬合。\n" if prev and prev.script_text else "")
        + _l0_src_block
    )
    # ── 两步生成 (0909 用户令: 樊登讲故事→老谭改稿) ──
    # 0912 拐棍切换: 有全书稿切片直接用 (零 LLM 调用); 无切片走 legacy 逐集樊登
    # 0912 A/B 开关: BOOK_DISABLE_FANDENG=1 关樊登层 (b 变体, 留档比对判生死)
    _fd_out = ""
    if _fd_slice_out:
        _fd_out = _fd_slice_out
        logger.info("[book] 拐棍=樊登全书稿切片, 跳过逐集樊登: %d 字", len(_fd_out))
    elif _is_laotan and not __import__("os").environ.get("BOOK_DISABLE_FANDENG"):
        try:
            _fd_path = Path(__file__).resolve().parents[3] / "config" / "fandeng_storyteller.txt"
            if _fd_path.exists():
                _fd_sys = _fd_path.read_text(encoding="utf-8")
                from .distiller import load_section as _ls
                _story_parts = []
                for _sn, _cap in (("故事库", 3000), ("方法与清单", 2000),
                                   ("成功路径", 1500), ("概念与机制", 2000)):
                    _t = _ls(book.book_title, _sn)
                    if _t:
                        _story_parts.append(_t[:_cap])
                _story_mat = "\n\n".join(_story_parts) if _story_parts else (inp.get("全书核心主张") or {}).get("value", "")
                # 1018 C2 (R1): 补书名/作者 — 旧版无此字段, fdopen 凭书内容意译书名
                # 《被信任的专业顾问》(ep1 01_fd_draft.txt 第3段实锤)。
                _fd_user = (f"【书名】《{book.book_title}》(提及一律用此名, 禁意译)\n"
                            f"【作者】{book.author or '未知'}\n"
                            f"【本集】第{ep.ep_index}集 | {ep.title or ''}\n"
                            f"秘籍: {_rm_hint(ep)}\n\n【书的蒸馏材料】\n{_story_mat}")
                _fd_out = _llm().chat(_fd_sys, _fd_user, model="pro", temperature=0.6, timeout=600, tag="epgen:fdopen")
                logger.info("[book] 樊登讲故事完成: %d 字", len(_fd_out))
        except Exception as exc:
            logger.warning("[book] 樊登步骤跳过: %s", exc)
            _fd_out = ""
    if _fd_out:
        # 1018 C2 (R1): 拐棍双真相源仲裁 — 拐棍稿内书名/作者与 user_p 顶部分义时, 以顶部为准
        user_p = (f"【樊登讲述参考 (拐棍 — 保持故事质量: 场景/对话/心理变化/流畅口语), "
                  f"但用你老谭的方式重讲: 你的决策场景/金句/工具/互动照常加。"
                  f"拐棍稿内如出现书名/作者与本提示词顶部【书名】【作者】不一致, 一律以顶部为准】\n"
                  f"{_fd_out[:6000]}\n\n"
                  f"---\n{user_p}")

    # ── 生成留档 (0912 用户令: 每层留档, 改提示词→看效果要有证据链) ──
    # outputs/拆书/{书}/ep{N}/gen_{ts}/: 分层快照 + meta。只写盘不改流程, 失败不阻断生成。
    import time as _time
    _book_dir = re.sub(r'[\\/:*?"<>|\s]+', "_", book.book_title).strip("_") or "unnamed"
    _gen_dir = (Path(__file__).resolve().parents[3] / "outputs" / "拆书" / _book_dir
                / f"ep{ep.ep_index}" / _time.strftime("gen_%Y%m%d_%H%M%S"))
    try:
        _gen_dir.mkdir(parents=True, exist_ok=True)
        (_gen_dir / "01_fd_draft.txt").write_text(_fd_out or "(未跑/跳过)", encoding="utf-8")
        (_gen_dir / "02_sys.txt").write_text(sys_p, encoding="utf-8")
        (_gen_dir / "03_user.txt").write_text(user_p, encoding="utf-8")
        # 1126: 骨架留档 — 旧版在 _gen_dir 赋值之前写 (UnboundLocalError 被吞, 249 次生成零存档)
        if _sk_kept:
            (_gen_dir / "03b_skeleton.txt").write_text(_sk_kept, encoding="utf-8")
        # 0913 料包台账 (feed_registry): 每包实喂字数落盘, 反查零人肉
        try:
            import json as _json

            from .feed_registry import feed_ledger
            (_gen_dir / "03_feeds.json").write_text(
                _json.dumps({"total": len(user_p), "feeds": feed_ledger(user_p)},
                            ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass
        logger.info("[book] 生成留档: %s", _gen_dir)
    except Exception as _exc:
        logger.warning("[book] 生成留档失败 (不阻断): %s", _exc)

    out = _llm().chat(sys_p, user_p, model="pro", temperature=0.8, tag="epgen:draft")
    try:
        (_gen_dir / "04_raw_main.txt").write_text(out, encoding="utf-8")
    except Exception:
        pass

    m = re.search(r"\{[\s\S]*\"coverage\"[\s\S]*\}\s*$", out)
    coverage: list = []
    if m:
        try:
            coverage = _parse_json(m.group(0)).get("coverage") or []
            out = out[:m.start()].rstrip()
        except Exception:
            pass

    # 0913 打字卡出稿 (用户令: 打字卡=视频层0-2s静音打字效果, 禁入口播稿 — TTS会念):
    # 首行「打字卡：…」确定性摘出 → roadmap_json.打字卡 (导演步/视频层取), 校验前摘=字数不带它算
    _card_txt = ""  # 本次出稿的打字卡 (空=本稿未出卡行, 陈旧 roadmap 卡不算数)
    _mcard = re.match(r"\s*打字卡[：:]\s*(.+?)(?:\n|$)", out)
    if _mcard:
        _card_txt = _mcard.group(1).strip()
        out = out[:_mcard.start()] + out[_mcard.end():]
        out = out.lstrip("\n")
        _rm_card = dict(ep.roadmap_json or {})
        _rm_card["打字卡"] = _card_txt
        ep.roadmap_json = _rm_card
        logger.info("[book] 打字卡出稿→roadmap_json.打字卡 (视频层用, 不入口播): %s", _card_txt[:40])
        # 书级无卡时冻结为系列固定卡 — 骨架合规才冻 (0914 守门: 自产卡也须三件套,
        # 旧版只查长度把不合规卡冻进去的实锤修复)
        if not (inp.get("系列打字卡") or {}).get("card") and not typing_card_issues(_card_txt):
            inp = dict(inp)
            inp["系列打字卡"] = {"card": _card_txt, "tier": "L0"}
            book.input_json = inp

    # 硬校验: 不达标带 issues 重试一次; 灵性金句未锚定也触发重写 (2026-08-21)
    # 0912 概念词频检 (车轱辘机器层): 本集核心概念名 >6 次 = 论点复读, 确定性打回
    # 0913 CTA 集间差异化: 老谭非收官集收尾段须有现造转发/收藏 CTA (系统结尾只剩品牌句)
    _req_cta = _is_laotan and not (ep.ep_index >= _total_eps and _total_eps > 1)
    _concept_issues: list[str] = []
    for _cw in [str(c) for c in (_rm.get("概念") or []) if str(c)] or [str(_rm.get("主题") or "")[:4]]:
        _cw_n = out.count(_cw)
        if _cw_n > 6:
            _concept_issues.append(f"概念「{_cw}」出现 {_cw_n} 次 >6 (论点复读=车轱辘, 立论+收尾点题外禁再提)")
    # 0930 贯穿人物出场配额 (用户实锤"反复讲太啰嗦") — 实现迁 passes.fig_quota_issues
    # (快照/去重触发/终稿复检共用); 闸必须挂每层 (首版只挂首稿, 终稿5次无issue实锤)
    def _fig_quota(text: str) -> list[str]:
        return passes_mod.fig_quota_issues(text, _figure)
    _concept_issues.extend(_fig_quota(out))
    # 1018 C4c: 黄金三秒钩子落位闸 — 工具集/收官集才查 (ep1 豁免: 六拍+打字卡扛前3秒)
    _hook_ref = str(_rm.get("黄金三秒钩子") or "") if ep.ep_index > 1 else ""
    _concept_issues.extend(hook_position_issues(out, _hook_ref))
    # 1103 S2 概念覆盖闸 (阻断级): roadmap 概念核心词须落稿 — ep2「包容的专业」全稿
    # 0 次、核心任务整段没落地实锤 (1019 删掉的 theme_in_script 死检查的正确重立)
    _concept_issues.extend(concept_coverage_issues(out, _rm.get("概念") or []))
    # 1018 件序闸 (ID-112④ 清账; ep2 两轮一错一对=50%漂移实锤): 工具件序公式=
    # ep_index-1 (ep2=第1件…ep6=第5件); 稿内"第N件工具/第N步转型"数字须吻合
    _CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    _want_n = ep.ep_index - 1 if (_is_tool_ep or ep.ep_index == 1) else None
    for _m in re.finditer(r"第([一二三四五六七八九\d]+)件工具|第([一二三四五六七八九\d]+)步转型", out or ""):
        _got = _m.group(1) or _m.group(2)
        _got_n = int(_got) if _got.isdigit() else _CN_NUM.get(_got)
        if _want_n and _got_n and _got_n != _want_n:
            _concept_issues.append(f"件序错写: 「{_m.group(0)}」应为 第{_cn(_want_n)}件/步 "
                                   f"(件序=集数-1: 第{ep.ep_index}集=第{_want_n}件工具; 回顾段与总结段口径统一)")
            break
    ok, issues = validate_script(out, ep.target_duration_sec, book_title=book.book_title, series_word=_series_word,
                                 require_cta=_req_cta)
    # 六拍模块总线 (0917 架构令): 标记解析不足 6 段 = 结构不合规, 进打回链自动重试
    from .module_map import parse_modules
    if len(parse_modules(out)) < 6:
        issues = list(issues) + [f"六拍标记解析仅 {len(parse_modules(out))} 段 (需 6) — 模块总线断"]
        ok = False
    # 樊登开局逐字段校验 (ep1 拼装式开局): 前三段一字不改, 缺段/改写打回
    _fd_open_chk = fandeng_opening_issues(out, _fd_open_paras)
    if _fd_open_chk:
        issues = list(issues) + _fd_open_chk
        ok = False
    # ep1 开场秩序 (0914 六拍+钩子后移): 打字卡骨架/冻结一致 + 报书名先于逐字段
    if ep.ep_index == 1:
        _persona_chk = persona_anchor_issues(out)
        if _persona_chk:
            issues = list(issues) + _persona_chk
            ok = False
        _card_out = _card_txt
        _ord_chk = (typing_card_issues(_card_out, _card)
                    + ep1_opening_order_issues(out, book.book_title, _fd_open_paras))
        if _ord_chk:
            issues = list(issues) + _ord_chk
            ok = False
    # 0913b 段间承接检测 (确定性): 拆解块首句路标/咬合 + 工具名配额 + 系列句配额 —
    # 句级校验管不到的语篇层, 割裂稿在这里打回
    _flow_issues = section_flow_issues(out, book_title=book.book_title, ep_index=ep.ep_index,
                                        flow_check=_is_tool_ep)
    if _flow_issues:
        issues = list(issues) + _flow_issues
        ok = False
    if _concept_issues:
        issues = _concept_issues + list(issues)
        ok = False
    # 0926 硬核层执法: 中国品牌案例视角硬指标 (ep2 零中国案例多连实锤 — 宪法+user
    # 注入+编辑层全链路都可能丢, 进确定性闸与字数闸同族, 首稿/重试/编辑后三点齐查)
    if _is_tool_ep and _zh_brand_issues(out):
        issues = list(issues) + _zh_brand_issues(out)
        ok = False
    occult_issues = _scan_occult_quotes(out)
    if occult_issues:
        issues = list(issues) + occult_issues
        ok = False
    if not ok:
        retry = _llm().chat(
            sys_p, user_p + f"\n\n上一版问题，请修正：{'; '.join(issues)}",
            model="pro", temperature=0.6, tag="epgen:retry")
        try:
            (_gen_dir / "05_raw_retry.txt").write_text(
                f"issues: {issues}\n\n{retry}", encoding="utf-8")
        except Exception:
            pass
        m2 = re.search(r"\{[\s\S]*\"coverage\"[\s\S]*\}\s*$", retry)
        if m2:
            try:
                coverage = _parse_json(m2.group(0)).get("coverage") or coverage
                retry = retry[:m2.start()].rstrip()
            except Exception:
                pass
        # 0913 打字卡出稿 (重试稿同规): 卡更新进 roadmap, 稿内删除
        _mcard2 = re.match(r"\s*打字卡[：:]\s*(.+?)(?:\n|$)", retry)
        if _mcard2:
            _card2 = _mcard2.group(1).strip()
            retry = retry[:_mcard2.start()] + retry[_mcard2.end():]
            retry = retry.lstrip("\n")
            _rm2 = dict(ep.roadmap_json or {})
            _rm2["打字卡"] = _card2
            ep.roadmap_json = _rm2
        out2_ok, issues2 = validate_script(retry, ep.target_duration_sec, book_title=book.book_title, series_word=_series_word,
                                           require_cta=_req_cta)
        # 0926 硬核层: 中国品牌闸在重试稿同规 (ep2 实锤: 品牌在重试轮进了、其它校验
        # 未全过回退首稿时被丢弃 → 终稿零品牌)
        if _zh_brand_issues(retry, book.book_title):
            issues2 = list(issues2) + _zh_brand_issues(retry, book.book_title)
        # 0913b: 重试稿承接检测同规 (重试只顾字数/车轱辘、割裂照旧 = 白重试)
        _flow2 = section_flow_issues(retry, book_title=book.book_title, ep_index=ep.ep_index,
                                     flow_check=_is_tool_ep)             + fandeng_opening_issues(retry, _fd_open_paras)
        issues2 = list(issues2) + _flow2 + hook_position_issues(retry, _hook_ref)
        # 1018 C1a (北斗星源头闸): 重试全有全无 → 病族不新增 且 字数距带不倒退 即接受;
        # 残余病 (软带字数/CTA/复读) 交给后置 pass 收尾 — ep1 实锤: 重试修好 5/6 病
        # (书名✓CTA✓钩子秩序✓) 因字数爆 2728 被整稿弃用, 修好的全被扔 (05_raw_retry.txt)。
        # 验收复用 passes 现成 family_new + word_band_ok (与 CTA/去重 pass 同判据)。
        _rn_all = list(issues2) + _scan_occult_quotes(retry)
        _rn_new = passes_mod.family_new(_rn_all, list(issues))
        _rn_wc_ok = (not any("字数" in i for i in _rn_all)
                     or passes_mod.word_band_ok(_rn_all, list(issues), ep.target_duration_sec))
        if (out2_ok or (not _rn_new and _rn_wc_ok)) and not _scan_occult_quotes(retry):
            if not out2_ok:
                logger.info("[book] ep%d 重试按病族放宽接受 (残余=%s, 后置 pass 接手)",
                            ep.ep_index, [i[:24] for i in _rn_all][:4])
            out = retry
        else:
            logger.warning("[book] ep%d 硬校验二次仍不过: %s", ep.ep_index, issues2)
            # 0926 硬核层: 品牌闸是废稿级, 高于其它 polish 级校验 — 重试稿有中国
            # 品牌而首稿没有时, 首稿已经输在更硬的规则上, 选重试稿 (ep2 实锤:
            # 首稿零品牌存活到终稿)
            if _is_tool_ep and _zh_brand_issues(out, book.book_title) \
                    and not _zh_brand_issues(retry, book.book_title):
                out = retry
                logger.info("[book] 品牌闸优先: 重试稿(含中国品牌)替换首稿(零品牌)")

    # 0926 品牌注入 pass (硬核层终局兜底): 首稿+重试双双零中国品牌时 (ep2 第四连实锤
    # — 重试是单掷, 修了字数丢了品牌是采样方差), 定向微注射而非全文重写:
    # 在拆解段嵌一句案例库候选的中国品牌证据句, 禁动其它句子。
    if _is_tool_ep and _zh_brand_issues(out, book.book_title):
        try:
            _cands = ""
            try:
                from app.services.book_service.l0 import _l0_dir as _l0d
                # 1019 一案一库补线: 候选先本书库后公共库 — 旧版只读公共库, 本书定制案例
                # 从未进过注入候选 (ep2 三连缺中国案例主因之一)
                _cases_in = []
                for _cp in (_l0d(book.book_title) / "案例库-本书.json",
                            _l0d(book.book_title).parent / "案例库.json"):
                    if _cp.exists():
                        _cases_in += [c for c in
                                      (json.loads(_cp.read_text(encoding="utf-8")).get("cases") or [])
                                      if c.get("status") == "可用"]
                # 0928: 候选放开全量 — 旧 [:8] 把排在库尾的字节/华为两案永远挡在
                # 候选外 (ep2 实锤: 8 个不相关旧案 → 模型原稿退回 长度差=0)
                _cands = "\n".join(f"- {c['name']} ({c.get('role')}): "
                                   f"{'；'.join(c.get('facts') or [])[:120]}" for c in _cases_in)
            except Exception:  # noqa: BLE001
                _cands = ""
            # 1009 P5: 行级 patch 优先 (未动行零漂移), 失败回退全稿
            inj = _llm().edit_patch(
                out,
                "你是口播稿植入编辑。任务: 只在稿件的【核心概念拆解】段内嵌入 1-2 句"
                "中国品牌案例证据句 (从候选案例选, 只用候选里给出的事实口径, 禁编数字), "
                "句内必带信源限定词且口播化带出 (当年/早期/媒体报道过/财报披露, "
                "禁「公开报道显示，」式论文腔开头), 只述管理动作不评企业好坏, "
                "位置=紧贴它支撑的那个论断 (改写该行, 把证据句并入); 同时把稿内出现的"
                "英文品牌名改成中文说法 (有则改, 无则跳过)。禁动段落标签与⟦⟧原话, 总字数变化 ≤120。",
                f"\n候选案例:\n{_cands or '(缺库 — 按铁律提名: A股/港股绝对龙头+2020年前大量公开报道事件, 黑名单不收)'}",
                model="pro", max_tokens=2000, tag="epgen:inject")
            if inj is None:
                inj = _llm().chat(
                    "你是口播稿植入编辑。任务: 只在稿件的【核心概念拆解】段内嵌入 1-2 句"
                    "中国品牌案例证据句 (从候选案例选, 只用候选里给出的事实口径, 禁编数字), "
                    "句内必带信源限定词且口播化带出 (当年/早期/媒体报道过/财报披露, "
                    "禁「公开报道显示，」式论文腔开头), 只述管理动作不评企业好坏, "
                    "位置=紧贴它支撑的那个论断; 同时把稿内出现的英文品牌名改成"
                    "中文说法或删除 (有则改, 无则跳过)。铁律: 禁改其它任何句子、禁动段落标签、禁动⟦⟧原话、"
                    "总字数变化 ≤120。直接输出改后的完整稿。",
                    f"候选案例:\n{_cands or '(缺库 — 按铁律提名: A股/港股绝对龙头+2020年前大量公开报道事件, 黑名单不收)'}\n\n稿件:\n{out}",
                    model="pro", temperature=0.3, tag="epgen:inject")
            inj = (inj or "").strip()
            # 1019 ② 号令: 字数不是硬伤 (7 分钟包络内随意) — 旧验收 长度差≤80 把
            # 含品牌=True 的好修复因 98 字差拒收 (ep2 三连缺中国案例主因之二);
            # 放宽为 长度差≤240 (仍拦全稿重写漂移) 且不超 7 分钟包络
            if inj and not _zh_brand_issues(inj, book.book_title) \
                    and abs(len(inj) - len(out)) <= 240 and len(inj) <= _WORD_ENV[1]:
                out = inj
                logger.info("[book] ep%d 品牌注入 pass ✓ (%d→%d字)", ep.ep_index, len(out), len(inj))
                try:
                    (_gen_dir / "05c_brand_injected.txt").write_text(out, encoding="utf-8")
                except Exception:
                    pass
            else:
                logger.warning("[book] ep%d 品牌注入 pass 未过 (含品牌=%s, 长度差=%d), 人闸留意",
                               ep.ep_index, not _zh_brand_issues(inj, book.book_title) if inj else False,
                               abs(len(inj or "") - len(out)))
                try:  # 1018 C5: 未过也留档 (R7)
                    (_gen_dir / "05c_brand_injected_rejected.txt").write_text(
                        f"未过原因: 含品牌={not _zh_brand_issues(inj, book.book_title) if inj else False}, "
                        f"长度差={abs(len(inj or '') - len(out))}\n\n{inj or '(空返回)'}", encoding="utf-8")
                except Exception:
                    pass
        except Exception as _exc8:  # noqa: BLE001
            logger.warning("[book] ep%d 品牌注入 pass 异常: %s", ep.ep_index, _exc8)

    # 0928 口播卫生定向修 pass (用户实锤"书里写"成口头禅 + 判定钉黑话渗稿): 校验器抓到
    # 而单掷重试常修不完 — 定向替换非全文重写, 品牌注入 pass 同架构 (只动病灶句)
    if _is_tool_ep:
        _hyg = [i for i in validate_script(out, ep.target_duration_sec,
                                           book_title=book.book_title, require_cta=_req_cta,
                                           series_word=_series_word)[1]
                if "归因句堆叠" in i or "内部黑话渗稿" in i]
        if _hyg:
            try:
                # 1009 P5: 行级 patch 优先, 失败回退全稿
                fix = _llm().edit_patch(
                    out,
                    "你是口播稿卫生编辑。只做两类替换, 禁改其它任何句子、禁动段落标签、禁动⟦⟧原话: "
                    "①'书里写/书里说/书里警告'类起手只保留直引锚段处的 (全篇≤3处), 其余换成"
                    "互不相同的变奏 (作者在书里举了个例子 / 书里那位X / 按作者的诊断 / 这在书里叫…, "
                    "同款变奏禁连用); ②管线黑话 (判定钉/反馈钉/指向陈述等) 说成人话。"
                    "总字数变化 ≤40。",
                    "\n待修问题:\n" + "\n".join(_hyg),
                    model="pro", max_tokens=2000, tag="epgen:hygiene")
                if fix is None:
                    fix = _llm().chat(
                        "你是口播稿卫生编辑。只做两类替换, 禁改其它任何句子、禁动段落标签、禁动⟦⟧原话: "
                        "①'书里写/书里说/书里警告'类起手只保留直引锚段处的 (全篇≤3处), 其余换成"
                        "互不相同的变奏 (作者在书里举了个例子 / 书里那位X / 按作者的诊断 / 这在书里叫…, "
                        "同款变奏禁连用); ②管线黑话 (判定钉/反馈钉/指向陈述等) 说成人话。"
                        "总字数变化 ≤40。直接输出改后的完整稿。",
                        "待修问题:\n" + "\n".join(_hyg) + f"\n\n稿件:\n{out}", model="pro", temperature=0.3, tag="epgen:hygiene")
                fix = (fix or "").strip()
                _hyg2 = [i for i in validate_script(fix, ep.target_duration_sec,
                                                    book_title=book.book_title, require_cta=_req_cta,
                                                    series_word=_series_word)[1]
                         if "归因句堆叠" in i or "内部黑话渗稿" in i]
                if fix and not _hyg2 and abs(len(fix) - len(out)) <= 80 \
                        and not _zh_brand_issues(fix, book.book_title):
                    out = fix
                    logger.info("[book] ep%d 口播卫生 pass ✓ (归因/黑话清零)", ep.ep_index)
                    try:
                        (_gen_dir / "05d_hygiene.txt").write_text(out, encoding="utf-8")
                    except Exception:
                        pass
                else:
                    logger.warning("[book] ep%d 口播卫生 pass 未过, 人闸留意: %s", ep.ep_index, _hyg2)
                    try:  # 1018 C5: 未过也留档 (R7)
                        (_gen_dir / "05d_hygiene_rejected.txt").write_text(
                            f"未过原因: {_hyg2}\n\n{fix or '(空返回)'}", encoding="utf-8")
                    except Exception:
                        pass
            except Exception as _exc9:  # noqa: BLE001
                logger.warning("[book] ep%d 口播卫生 pass 异常: %s", ep.ep_index, _exc9)

    # 0929e 收尾修复双 pass (生稿顽疾: 转发CTA五连缺/系列句双现/复读段反复 — 合并修
    # 实锤"治复读造出新复读" → 拆开: CTA=纯追加近零风险必落地, 去重=合并且严闸;
    # 均在幽默 pass 前清场)
    # 0930 快照 (passes.py): CTA+去重共享 pre-CTA 基线 (压测实锤 — 各自重算会漂)
    _fx_base = passes_mod.snap_issues(passes_mod.snapshot(
        out, target=ep.target_duration_sec, book_title=book.book_title, require_cta=_req_cta,
        series_word=_series_word or "",
        ep_index=ep.ep_index, flow_check=_is_tool_ep, figure=_figure,
        include=("validate", "flow", "fig")))
    if _is_laotan and any("缺转发CTA" in i or "缺收藏CTA" in i for i in _fx_base):
        try:
            # 1009 P5: 行级 patch 优先; 1018 C1b 拆指令/闸错位 (R3b) — 旧版只让加
            # "一句转发号召", 验收却要转发+收藏双 CTA (过闸全靠模型顺手=采样运气,
            # ep1 实锤未过); 且"理由带工具名全称"撞 6-gram 复读检测+工具名≤2配额
            # (模板旧例'这张三面墙定位表'自身即会触发) → 统一改回指; 1018 视听一致:
            # 画面无表格, 回指禁'表'字 ('这套问话/这三句'式)。
            cta = _llm().edit_patch(
                out,
                "你是口播稿CTA编辑。任务只有一个: 在收尾段内、以'下一集/下集/下期'开头的"
                "下集预告行之前, 插入现造的转发号召与收藏号召 (各一句) — 把该预告行改为"
                "'转发句\\n收藏句\\n原预告行原样保留在最后', 其余任何行禁改、禁动段落标签与⟦⟧原话。"
                "转发句: 对象=本集秘籍对应的痛点人群, 理由用本集工具的**回指** ('这套问话'/"
                "'这套问话'式, 禁工具名全称《…》再出现, 禁'转给那个…的人'句式); "
                "收藏句: 给场景理由挂钩本集工具使用场景, 形态禁与相邻集同款 "
                "('下次X前翻出来过一遍'/'存下这条，X的时候照着走'/'做X前翻一眼这页'式轮换)。"
                "两句都禁复用稿内任何已有连续6字 (复读检测会打回)。",
                "", model="pro", max_tokens=1500, tag="epgen:cta")
            if cta is None:
                cta = _llm().chat(
                    "你是口播稿CTA编辑。任务只有一个: 在收尾段内、下集预告行之前, 追加现造的"
                    "转发号召与收藏号召各一句。转发句: 对象=本集秘籍对应的痛点人群, 理由用"
                    "本集工具的**回指** ('这套问话'式, 禁工具名全称《…》再出现, 禁'转给那个…的人'句式); "
                    "收藏句: 给场景理由挂钩本集工具使用场景, 形态禁与相邻集同款 "
                    "('下次X前翻出来过一遍'/'存下这条，X的时候照着走'式轮换)。"
                    "两句都禁复用稿内任何已有连续6字 (复读检测会打回)。"
                    "铁律: 只在收尾段内追加这两句, 禁改稿内任何已有句子、禁动段落标签与⟦⟧原话。"
                    "直接输出追加后的完整稿。",
                    "稿件:\n" + out, model="pro", temperature=0.4, tag="epgen:cta")
            cta = (cta or "").strip()
            _cta_after = passes_mod.snap_issues(passes_mod.snapshot(
                cta, target=ep.target_duration_sec, book_title=book.book_title,
                require_cta=_req_cta, series_word=_series_word or "", include=("validate",)))
            _cta_new = passes_mod.family_new(_cta_after, _fx_base)
            if (cta and not any("缺转发CTA" in i or "缺收藏CTA" in i for i in _cta_after)
                    and not _cta_new and 0 <= len(cta) - len(out) <= 130):
                out = cta
                logger.info("[book] ep%d CTA 追加 pass ✓", ep.ep_index)
                try:
                    (_gen_dir / "05f_cta.txt").write_text(out, encoding="utf-8")
                except Exception:
                    pass
            else:
                logger.warning("[book] ep%d CTA 追加 pass 未过 (新问题=%s), 人闸留意",
                               ep.ep_index, _cta_new)
                try:  # 1018 C5: 未过也留档 — 裸启动无日志时 verdict 不丢 (R7)
                    (_gen_dir / "05f_cta_rejected.txt").write_text(
                        f"未过原因: 新问题={_cta_new}\n\n{cta or '(空返回)'}", encoding="utf-8")
                except Exception:
                    pass
        except Exception as _exc11:  # noqa: BLE001
            logger.warning("[book] ep%d CTA 追加 pass 异常: %s", ep.ep_index, _exc11)
    _dedup_trig = [i for i in _fx_base if any(k in i for k in ("系列句", "复读段", "车轱辘话", "贯穿人物"))]
    if _is_laotan and _dedup_trig:
        try:
            # 1009 P5: 行级 patch 优先, 失败回退全稿
            # 1018 C1d 解禁 (R3c): 删"以改代删禁越修越短" — 双开篇级重复段 156 字,
            # 旧令 Δ≤60 永远删不动 (ep1 实锤 + ep4/ep7 日志"去重未过 剩2/2"连发);
            # 跨⟦⟧锁段与非锁段的重复 → 裁非锁段那处; 字数交给其后的压缩 pass 兜底。
            fix = _llm().edit_patch(
                out,
                "你是口播稿去重编辑。只修列出的问题, 禁改其它任何句子、禁动段落标签、"
                "禁动⟦⟧原话: ①系列句出现2次 → 总结段保留行动册预告原句, 回顾段那处改成"
                "钦定框架词说法; ②复读段/车轱辘话 → 优先把重复的两句合并成一句更满的; "
                "整段级重复 (同一信息两遍介绍) → 整删其中一处, 重复信息跨⟦⟧锁段与非锁段时"
                "只删/改**非锁段**那处 (锁段一字不动); ③贯穿人物出场超额 → 合并到职能配额: "
                "钩子只留反差结论两三句, 完整故事只在中段讲一次, 拆解三改成拿工具"
                "拿工具量化 (维度/刻度/判定, 禁重述故事), 总结只留身份重述一句。"
                "总字数变化 ≤250。",
                "\n待修问题:\n" + "\n".join(_dedup_trig),
                model="pro", max_tokens=2500, tag="epgen:dedup")
            if fix is None:
                fix = _llm().chat(
                    "你是口播稿去重编辑。只修列出的问题, 禁改其它任何句子、禁动段落标签、"
                    "禁动⟦⟧原话: ①系列句出现2次 → 总结段保留行动册预告原句, 回顾段那处改成"
                    "钦定框架词说法; ②复读段/车轱辘话 → 优先合并成一句更满的; 整段级重复"
                    "→ 整删非锁段那处 (⟦⟧锁段一字不动); ③贯穿人物出场超额 → 合并到职能配额: "
                    "钩子只留反差结论两三句, 完整故事只在中段讲一次, 拆解三改成拿工具"
                    "拿工具量化 (维度/刻度/判定, 禁重述故事), 总结只留身份重述一句。"
                    "总字数变化 ≤250。直接输出改后的完整稿。",
                    "待修问题:\n" + "\n".join(_dedup_trig) + "\n\n稿件:\n" + out,
                    model="pro", temperature=0.3, tag="epgen:dedup")
            fix = (fix or "").strip()
            _dd_after = passes_mod.snap_issues(passes_mod.snapshot(
                fix, target=ep.target_duration_sec, book_title=book.book_title,
                require_cta=_req_cta, series_word=_series_word or "",
                ep_index=ep.ep_index, flow_check=_is_tool_ep,
                figure=_figure, include=("validate", "flow", "fig")))
            _dd_left = [i for i in _dd_after if any(k in i for k in ("系列句", "复读段", "车轱辘话", "贯穿人物"))]
            _dd_new = passes_mod.family_new(_dd_after, _fx_base)
            _b_fig = next((i for i in _fx_base if "贯穿人物" in i), None)
            _a_fig = next((i for i in _dd_after if "贯穿人物" in i), None)
            _fig_improved = passes_mod.fig_better(_a_fig, _b_fig)
            if (fix and (len(_dd_left) < len(_dedup_trig) or _fig_improved) and not _dd_new
                    and abs(len(fix) - len(out)) <= 250
                    and not (_is_tool_ep and _zh_brand_issues(fix, book.book_title))):
                out = fix
                logger.info("[book] ep%d 去重 pass ✓ (%d→%d项)", ep.ep_index,
                            len(_dedup_trig), len(_dd_left))
                try:
                    (_gen_dir / "05g_dedup.txt").write_text(out, encoding="utf-8")
                except Exception:
                    pass
            else:
                logger.warning("[book] ep%d 去重 pass 未过 (剩%d/%d, 新增%s), 人闸留意",
                               ep.ep_index, len(_dd_left), len(_dedup_trig), _dd_new)
                try:  # 1018 C5: 未过也留档 (R7)
                    (_gen_dir / "05g_dedup_rejected.txt").write_text(
                        f"未过原因: 剩{len(_dd_left)}/{len(_dedup_trig)}, 新增={_dd_new}\n\n{fix or '(空返回)'}",
                        encoding="utf-8")
                except Exception:
                    pass
        except Exception as _exc12:  # noqa: BLE001
            logger.warning("[book] ep%d 去重 pass 异常: %s", ep.ep_index, _exc12)

    # 1018 C1c 压缩pass重定位 (R3a, 北斗星4裁决序): 从重试else分支移出 — 旧位触发
    # 要求重试稿"只剩字数族" (多病族永不触发), 且验收 require_cta 全过但指令"禁新增"
    # 无法补CTA = DOA。新位=去重之后/幽默之前 (去重先并重复段, 压缩最后兜底收带 —
    # 去重若在压缩后, 删 156 字重复段必破带下限, ep1 双开篇实锤; CTA 已在稿内受禁删令保护)。
    # 触发放宽为"当前稿出软带即压"; 验收=字数落带(或距带更近)+病族不新增
    # (require_cta=False — CTA 缺失归 CTA pass 管, 压缩只删不加不背别家的闸)。
    _cpr_base = passes_mod.snap_issues(passes_mod.snapshot(
        out, target=ep.target_duration_sec, book_title=book.book_title,
        require_cta=False, series_word=_series_word or "",
        ep_index=ep.ep_index, flow_check=_is_tool_ep, figure=_figure,
        include=("validate", "flow", "fig")))
    _cpr_wc = next((i for i in _cpr_base if i.startswith("字数")), "")
    if ("超出" in _cpr_wc or "超硬线" in _cpr_wc):
        _wb7 = word_band(float(ep.target_duration_sec or 300))
        _tgt7 = (_wb7[0] + _wb7[1]) // 2
        try:
            # 1009 P5 (设计§七): 先走行级 patch — 未动行由代码逐字保留
            # (段落标签/coverage JSON 零漂移是构造保证), 失败回退全稿重写
            comp = _llm().edit_patch(
                out,
                "你是口播稿压缩师。只删不改, 按可牺牲度从高到低删 (六层裁决序链底向上): "
                "人设修饰(口头禅/自指) → 案例次要细节(保主案例骨架) → 趣味修饰/连接词; "
                "禁删: 黄金三秒钩子断言、转发/收藏CTA、讲解骨架(立论/判定/步骤)、"
                "⟦⟧原话、段落标签、数字锚(年份/倍数/百分比)。"
                f"把稿压到 ≤{_tgt7}字 (现超软带)。删行用空串或整行压缩, 禁新增任何内容。",
                "", model="pro", max_tokens=3000, tag="epgen:compress")
            if comp is None:
                comp = _llm().chat(
                    "你是口播稿压缩师。只删不改, 按可牺牲度从高到低删: 人设修饰 → "
                    "案例次要细节 → 趣味修饰/连接词; 禁删: 钩子断言、转发/收藏CTA、"
                    "讲解骨架、⟦⟧原话、段落标签、数字锚。"
                    f"把稿压到 ≤{_tgt7}字 (现超软带)。直接输出压缩后全稿。",
                    out, model="pro", temperature=0.3, tag="epgen:compress")
            comp = (comp or "").strip()
            _cpr_after = passes_mod.snap_issues(passes_mod.snapshot(
                comp, target=ep.target_duration_sec, book_title=book.book_title,
                require_cta=False, series_word=_series_word or "",
                ep_index=ep.ep_index, flow_check=_is_tool_ep, figure=_figure,
                include=("validate", "flow", "fig")))
            _cpr_new = passes_mod.family_new(_cpr_after, _cpr_base)
            _cpr_over_left = any(("超出" in i or "超硬线" in i) for i in _cpr_after if i.startswith("字数"))
            _cpr_in = (not any(i.startswith("字数") for i in _cpr_after)
                       or passes_mod.word_band_ok(_cpr_after, _cpr_base, ep.target_duration_sec))
            if comp and _cpr_in and not _cpr_new and not _scan_occult_quotes(comp):
                out = comp
                logger.info("[book] ep%d 压缩pass ✓ (落带/距带更近, 病族不增)", ep.ep_index)
                try:
                    (_gen_dir / "05b_compressed.txt").write_text(comp, encoding="utf-8")
                except Exception:
                    pass
            else:
                logger.warning("[book] ep%d 压缩pass 未过 (字数仍出带=%s, 新病族=%s), 人闸留意",
                               ep.ep_index, _cpr_over_left, _cpr_new)
                try:  # 1018 C5: 未过也留档 (R7)
                    (_gen_dir / "05b_compressed_rejected.txt").write_text(
                        f"未过原因: 字数仍出带={_cpr_over_left}, 新病族={_cpr_new}\n\n{comp or '(空返回)'}",
                        encoding="utf-8")
                except Exception:
                    pass
        except Exception as _exc7:
            logger.warning("[book] ep%d 压缩pass 异常: %s", ep.ep_index, _exc7)

    # 0929 幽默 pass (用户令: 生稿回原方法, 轻松剂独立成遍 — 六律进 104 禁墙后两连零
    # 笑实锤, 中段稀释不可治, 拆出来单独喂): 定向加笑微编辑, 品牌注入/口播卫生同架构
    # (只动说法不动骨架); 验收闸=不引入新问题 (与改前稿对比), 非绝对达标
    if _is_laotan:
        try:
            # 0929d 脱口秀版提示词 (用户令): 变量随稿件注入 — 主题=本集路线图主题,
            # 幽默浓度默认 4 (高风险自动降 2 由提示词自治); 额外素材/禁止未配先不注
            _humor_topic = str((ep.roadmap_json or {}).get("主题") or ep.title or "")
            _humor_user = (f"主题：{_humor_topic}\n受众：{_l1[:60]}\n"
                           f"幽默浓度：4\n\n稿件：\n{out}")
            hum = _llm().chat(_load_prompt_template("laotan-book-humor"), _humor_user,
                              model="pro", temperature=0.75, tag="epgen:humor")
            hum = (hum or "").strip()
            # 0929f 防空转重试: 模型偶发原样退还输入稿 (两连实锤), 提温重催一次
            if not hum or hum == out:
                hum = (_llm().chat(
                    _load_prompt_template("laotan-book-humor")
                    + "\n\n上一版你原样返回了输入稿 = 未干活。重做: 按首要硬指标改写 ≥5 处笑点,"
                      "输出改后的完整全稿。",
                    _humor_user, model="pro", temperature=0.9, tag="epgen:humor_retry") or "").strip()
            if not hum or hum == out:
                logger.warning("[book] ep%d 幽默 pass 空转 (返回%s), 人闸留意",
                               ep.ep_index, "空" if not hum else "原稿原样")
            else:
                # 0930 快照+共享闸判据 (passes.py): 幽默基线不含 fig (人物配额归
                # 去重 pass 管 — 压测实锤语义差异); 病族/字数带助手见 passes 文档
                _hs = dict(target=ep.target_duration_sec, book_title=book.book_title,
                           require_cta=_req_cta, series_word=_series_word or "",
                           ep_index=ep.ep_index, flow_check=_is_tool_ep)
                _b_snap = passes_mod.snapshot(out, include=("validate", "flow"), **_hs)
                _h_snap = passes_mod.snapshot(hum, include=("validate", "flow"), **_hs)
                _b_iss = passes_mod.snap_issues(_b_snap)
                _h_iss = passes_mod.snap_issues(_h_snap)
                _new = passes_mod.family_new(_h_iss, _b_iss)
                # 字数豁免双前提: 新问题全为字数族 且 距带更近 (0929b 原语义保真)
                _wc_ok = (all("字数" in i for i in _new)
                          and passes_mod.word_band_ok(_h_iss, _b_iss, ep.target_duration_sec))
                _flow_new = [i for i in _h_snap.get("flow", [])
                             if i not in set(_b_snap.get("flow", []))]
                if (((not _new) or _wc_ok) and not _flow_new
                        and not passes_mod.snap_issues(passes_mod.snapshot(hum, include=("brand",), **_hs))
                        and abs(len(hum) - len(out)) <= (420 if _wc_ok else 240)):
                    out = hum
                    logger.info("[book] ep%d 幽默 pass ✓ (%d→%d字)", ep.ep_index, len(out), len(hum))
                    try:
                        (_gen_dir / "05e_humor.txt").write_text(out, encoding="utf-8")
                    except Exception:
                        pass
                else:
                    logger.warning("[book] ep%d 幽默 pass 未过 (新问题=%s, 长度差=%d), 保留原稿",
                                   ep.ep_index, _new or _flow_new,
                                   abs(len(hum) - len(out)))
                    try:
                        (_gen_dir / "05e_humor_rejected.txt").write_text(
                            f"新问题: {_new or _flow_new}\n\n{hum}",
                            encoding="utf-8")
                    except Exception:
                        pass
        except Exception as _exc10:  # noqa: BLE001
            logger.warning("[book] ep%d 幽默 pass 异常: %s", ep.ep_index, _exc10)

    # 1103 V1: 顺稿 pass — 全部内容改动 pass 跑完后统一顺一遍 (其后只剩确定性
    # 编辑, 不会再破坏顺滑度); 无条件触发, 不过弃用保原稿
    if _is_laotan:
        out = _flow_smooth_pass(out, ep=ep, book=book, req_cta=_req_cta,
                                series_word=_series_word or "", figure=_figure,
                                flow_check=_is_tool_ep, gen_dir=_gen_dir)
        # 1103 W固化: 听感 pass (ep2 十味配方过耳定版) — 顺稿后追加
        out = _listen_pass(out, ep=ep, book=book, req_cta=_req_cta,
                           series_word=_series_word or "", figure=_figure,
                           flow_check=_is_tool_ep, gen_dir=_gen_dir,
                           concepts=[str(c) for c in (_rm.get("概念") or [])])
        # 1103 Z1/Z3: 双维出厂闭环 (推池×听感全过才算出厂, 未过项自动工单修复)
        out = _dual_gate_pass(out, ep=ep, book=book, req_cta=_req_cta,
                              series_word=_series_word or "", figure=_figure,
                              flow_check=_is_tool_ep, gen_dir=_gen_dir,
                              concepts=[str(c) for c in (_rm.get("概念") or [])])

    # 2026-08-23: 编辑层口语化 — 生成层专注创作, 编辑层专职改口语 (身份激活真人口播语感)
    # 0912 合并 (用户令): 独立编辑层调用取消 — 口语化规则已全量在系统栈口播8条, 分层留档
    # 实测编辑层 96% 原样空转 (唯一动作=删 coverage JSON); ⟦⟧原话标记改确定性剥离。
    out = _QUOTE_MARK_RE.sub(lambda m: m.group(1), out)
    # 0913 断言去弱化 (确定性, 不赌模型): 钩子段剥 可能/也许/大概/搞不好/说不定 —
    # 料源「黄金三秒钩子」自带弱化词, 模板禁令拦不住照抄 (ep2 三连实测);
    # 只动钩子段 (叙事段的认知不确定是合法的, 断言段的犹豫才是病)
    _hk = re.search(r"^(【[^】]*】\s*\n)(.*?)(?=\n\s*【|\Z)", out, flags=re.S)
    if _hk:
        _dehedged = re.sub(r"(可能|也许|大概|搞不好|说不定)(恰恰)?", "", _hk.group(2))
        if _dehedged != _hk.group(2):
            out = out[:_hk.start(2)] + _dehedged + out[_hk.end(2):]
            logger.info("[book] 钩子段弱化词已剥离 (确定性)")
    # 1005 风险词降格 (评审实锤, 确定性不赌模型): "操控已有的认知"是《定位》书内核心术语,
    # 口播语境里"操控"带"操纵用户"贬义暗示 — 操控(已有|用户|心智|认知|人心|大众) → 借用;
    # 定位 ep3-7 锚段五连中招实证
    # 1019 去书疤痕: 《定位》术语规则只对《定位》生效 — 其他书"操控"若是中性/书内词
    # 会被误改 (agent 盘点 B/C 档)
    if "定位" in book.book_title:
        _sw = re.sub(r"操控(?=已有|用户|心智|认知|人心|大众)", "借用", out)
        if _sw != out:
            out = _sw
            logger.info("[book] 风险词降格: 操控→借用 (确定性, 仅《定位》)")
    try:
        (_gen_dir / "06_editor_out.txt").write_text(out, encoding="utf-8")
    except Exception:
        pass

    # 1005 尾部件序铁律 (用户实锤: 下一集预告乱插位打断上下文, 手动挪每集一次):
    # 收尾段内以"下一集"起头的预告句确定性移到段尾 (贴品牌句 = 全稿最后一行内容);
    # 件序固定: 站队问句 → 微行动 → 转发CTA → 下集预告 → 品牌句(系统注入)
    _lbls = list(re.finditer(r"【[^】]*】\s*\n", out))
    if _lbls:
        _tail = out[_lbls[-1].end():]
        _lines = _tail.split("\n")
        # 1018 C4c: pattern 扩 下集/下期 — 旧版只认"下一集"开头, "下集聊聊"不匹配
        # (ep1 实锤: 站队问句排在下集预告后, 件序铁律未执法)
        _nxt = [i for i, l in enumerate(_lines)
                if l.strip().startswith(("下一集", "下集", "下期"))]
        if _nxt:
            _line = _lines.pop(_nxt[-1])
            while _lines and not _lines[-1].strip():
                _lines.pop()
            _lines.append(_line)
            out = out[:_lbls[-1].end()] + "\n".join(_lines)

    # 人设后处理注入: 身份段放第二段末尾(钩子+回顾之后, 非段首), 固定结尾收尾
    # (2026-09-07 双人物: 身份/结尾按书的 persona 模板分流)
    _identity, _ending = persona_identity_ending(
        _persona_tpl, finale=(_is_laotan and ep.ep_index >= _total_eps and _total_eps > 1),
        ep_word=_cn(_total_eps))
    if _identity not in out:
        # 第3段标签 = 第2段内容结束点 → 身份插在它前面 (钩子+回顾完成后才自报家门)
        label3 = "【%d-%d秒｜%s】" % labels[2] if len(labels) > 2 else None
        if label3 and label3 in out:
            out = out.replace(label3, _identity + "\n" + label3, 1)
        else:
            # 兜底: 插在第二段标签行后
            out = out.replace("【%d-%d秒｜%s】" % labels[1],
                              "【%d-%d秒｜%s】\n%s" % (*labels[1], _identity), 1)
    if _ending not in out:
        # 剥离模型自写的结尾收束语(照顾好自己/一起成长/下期见/山巅相见), 防与系统结尾重复
        import re as _re
        tail = out.rstrip()
        m = _re.search(
            r"[。！？!?\s]*(照顾好自己[^。！？]*[。！？]?|一起成长[^。！？]*[。！？]?|我们?下期见[^。！？]*[。！？]?|咱们?下一?集见[^。！？]*[。！？]?|山巅[相会]?见[^。！？]*[。！？]?)\s*$",
            tail,
        )
        if m and len(tail) - m.start() < 150:
            tail = tail[: m.start()].rstrip()
        out = tail + "\n" + _ending

    # 1103 S4: Markdown 星号剥除 — ep2 实锤「**专业的门槛是懂行。/**信任的门槛是被
    # 需要。」跨行错位对 3 处进 segments, TTS 三层清洗均不剥会念出 (对照 -0.3s-
    # 控制符先例); 星号在口播稿无合法用途, 全量剥。位次=终检 snapshot 前, 校验与
    # 落库所见即剥后稿。
    if "**" in out or "*" in out or "＊" in out:
        out = out.replace("＊", "").replace("*", "")
        logger.info("[book] ep%d Markdown星号剥除 ✓", ep.ep_index)
    # 1019 字幕限流词主闸 (用户令: LLM 一对一比抖音公开传播松, 出口确定性替换是
    # 唯一安全边界): 平台名缓冲词+暴力词书面化, 命中静默替换+日志; 与操控→借用
    # 同款确定性编辑层位, 且在终检 snapshot 之前 — 校验与落库所见即替换后稿。
    from app.services.compliance import jargon_substitute, series_noun_substitute
    from app.services.compliance import substitute_text as _sub_text, listen_substitute
    out, _sub_hits = _sub_text(out)
    if _sub_hits:
        logger.info("[book] ep%d 限流词替换 ✓ %d类: %s", ep.ep_index, len(_sub_hits),
                    "/".join(_sub_hits[:8]))
    # 1019 纯听听感闸 (精选页纯听用户令): 高置信术语机械替换, 同位双闸
    out, _lt_hits = listen_substitute(out)
    if _lt_hits:
        logger.info("[book] ep%d 听感术语替换 ✓ %s", ep.ep_index, "/".join(_lt_hits))
    # 1019 B2 非钦定名词出口闸 (ep2 冒烟: prompt 钦定后 LLM 仍写五步转型×2 — 减量
    # 不根除, 确定性替换兜底; 泛型第X步不动, 工具内部步骤合法)
    out, _nn = series_noun_substitute(out, _series_word)
    if _nn:
        logger.info("[book] ep%d 非钦定名词替换 ✓ ×%d", ep.ep_index, _nn)
    # 1019 B2 黑话出口闸 (ep7 "下集预告/微行动"渗稿: 检查只报不修 + 卫生pass够不着后注入)
    out, _jg_hits = jargon_substitute(out)
    if _jg_hits:
        logger.info("[book] ep%d 黑话出口替换 ✓ %s", ep.ep_index, "/".join(_jg_hits))
    # 1019 B2 收官集删下集预告 (豆包: 大结局留预告=观众等续集, 预期偏差): 尾段预告行整删
    if _is_laotan and ep.ep_index >= _total_eps and _total_eps > 1:
        _lbls2 = list(re.finditer(r"【[^】]*】\s*\n", out))
        if _lbls2:
            _lines2 = out[_lbls2[-1].end():].split("\n")
            _keep2 = [l for l in _lines2 if not l.strip().startswith(("下一集", "下集", "下期"))]
            if len(_keep2) != len(_lines2):
                out = out[:_lbls2[-1].end()] + "\n".join(_keep2)
                logger.info("[book] ep%d 收官集: 下集预告行已删", ep.ep_index)

    # 1019 B2 终局带闸 (ep1 R2 实锤: 身份/结尾注入在压缩pass之后加字, 2041>2024 落库
    # 无复检) — 编辑层全部换稿完成后出包络再压一搏, 落带或距带更近才收, 否则人闸
    _wc_base = passes_mod.snap_issues(passes_mod.snapshot(
        out, target=ep.target_duration_sec, book_title=book.book_title, require_cta=False,
        series_word=_series_word or "", include=("validate", "flow")))
    _wc_cur = next((i for i in _wc_base if i.startswith("字数")), "")
    if "超出" in _wc_cur or "超硬线" in _wc_cur:
        try:
            _wb8 = word_band(float(ep.target_duration_sec or 300))
            _tgt8 = (_wb8[0] + _wb8[1]) // 2
            _tcomp = (_llm().edit_patch(
                out,
                "你是口播稿压缩师。只删不改, 按可牺牲度从高到低删 (六层裁决序链底向上): "
                "人设修饰(口头禅/自指) → 案例次要细节(保主案例骨架) → 趣味修饰/连接词; "
                "禁删: 黄金三秒钩子断言、转发/收藏CTA、讲解骨架、⟦⟧原话、段落标签、数字锚。"
                f"把稿压到 ≤{_tgt8}字 (编辑层注入超带)。删行用空串或整行压缩, 禁新增任何内容。",
                "", model="pro", max_tokens=3000, tag="epgen:compress_final") or "").strip()
            if not _tcomp or _tcomp == out:
                _tcomp = (_llm().chat(
                    "你是口播稿压缩师。只删不改, 按可牺牲度从高到低删: 人设修饰 → 案例次要细节 → "
                    "趣味修饰/连接词; 禁删: 钩子断言、转发/收藏CTA、讲解骨架、⟦⟧原话、段落标签、数字锚。"
                    f"把稿压到 ≤{_tgt8}字 (编辑层注入超带)。直接输出压缩后全稿。",
                    out, model="pro", temperature=0.3, tag="epgen:compress_final") or "").strip()
            _tc_iss = passes_mod.snap_issues(passes_mod.snapshot(
                _tcomp, target=ep.target_duration_sec, book_title=book.book_title,
                require_cta=False, series_word=_series_word or "", include=("validate", "flow")))
            _tc_new = passes_mod.family_new(_tc_iss, _wc_base)
            _tc_in = (not any(i.startswith("字数") for i in _tc_iss)
                      or passes_mod.word_band_ok(_tc_iss, _wc_base, ep.target_duration_sec))
            if _tcomp and _tc_in and not _tc_new and not _scan_occult_quotes(_tcomp):
                out = _tcomp
                logger.info("[book] ep%d 终局压缩 ✓ (编辑层注入超带已收回)", ep.ep_index)
                try:
                    (_gen_dir / "06f_terminal_compress.txt").write_text(out, encoding="utf-8")
                except Exception:
                    pass
            else:
                logger.warning("[book] ep%d 终局压缩未过 (仍超带=%s, 新病族=%s), 人闸留意",
                               ep.ep_index,
                               next((i for i in _tc_iss if i.startswith("字数") and ("超出" in i or "超硬线" in i)), "否"),
                               _tc_new)
                try:
                    (_gen_dir / "06f_terminal_compress_rejected.txt").write_text(
                        f"未过原因: 仍超带/新病族={_tc_new}\n\n{_tcomp or '(空返回)'}", encoding="utf-8")
                except Exception:
                    pass
        except Exception as _exc13:  # noqa: BLE001
            logger.warning("[book] ep%d 终局压缩异常: %s", ep.ep_index, _exc13)
        # 1126: 终局压缩是 LLM 改稿, 可能把已替换的限流词/黑话带回来 — 而它跑在出口四闸之后,
        # 旧序不复检 (探查实锤的顺序漏洞)。四闸幂等, 在它之后再过一遍; 未压缩/未采纳 = 空转。
        _out_rg = out
        _out_rg, _rg_hits = _sub_text(_out_rg)
        _out_rg, _rg_lt = listen_substitute(_out_rg)
        _out_rg, _rg_nn = series_noun_substitute(_out_rg, _series_word)
        _out_rg, _rg_jg = jargon_substitute(_out_rg)
        if _out_rg != out:
            logger.info("[book] ep%d 终局压缩后出口闸复跑 ✓ 命中: %s", ep.ep_index,
                        "/".join(_rg_hits + _rg_lt + _rg_jg)[:80] or f"系列名词×{_rg_nn}")
            out = _out_rg

    # 三项自检 (记录, 不阻塞)
    checks: dict[str, Any] = {}
    # 0929 终稿复检 (修预存显示bug): 首稿 issues 在重试/压缩/注入/卫生/幽默各 pass
    # 换稿后从不清零, UI 一直显示首稿旧账 (ep4 "字数960/缺中国案例"在终稿早已不成立
    # 实锤) — 以终稿为真相源重新校验, 显示与稿一致; 0930 快照化 (validate+flow+fig,
    # 工具集加 brand), validate_script 调用 11→5
    # 1018 C4b (R5): include 补 opening (樊登逐字+ep1开场秩序) — 旧终检不含开局类
    # 检查, 人闸问题单漏报 (ep1 终稿实犯"fd段被改写"但 _issues 不显示)。
    # 1126: include 补 constitution (宪法四查, 提示级) — 宪法里标「硬闸」却无人查的
    # 书名落位/段欠写/步数对账/预告问句 ep3 全漏实锤; 只进终检与人闸, 不进各 pass 验收
    # 1126: include 再补 scene (场面密度两查, 提示级) — 对白场面/列表口播 (ep5 摘要流+矩阵实锤)
    _n_all = len(book.episodes) or 6          # _total_eps 只在老谭分支里定义, 这里自算
    _finale_flag = _n_all > 1 and ep.ep_index >= _n_all
    _fin = passes_mod.snapshot(
        out, target=ep.target_duration_sec, book_title=book.book_title, require_cta=_req_cta,
        series_word=_series_word or "",
        ep_index=ep.ep_index, flow_check=_is_tool_ep, figure=_figure,
        verbatim_paras=_fd_open_paras, hook_ref=_hook_ref,
        concepts=[str(c) for c in (_rm.get("概念") or [])],
        is_finale=_finale_flag,
        include=("validate", "flow", "fig", "opening", "hook", "concepts", "constitution", "scene")
        + (("brand",) if _is_tool_ep else ()))
    issues = passes_mod.snap_issues(_fin)
    # 1019 排重令③: 案例跨集重复兜底闸 — 喂料层已剔已用, 此处拦拐棍层 [:3000] 直喂
    # 与 LLM 自选漏网 (ep7 看着覆盖清单仍复用梅斯特遗嘱实锤); 工具集(阻断)/头尾集(提示)
    issues += _story_dup_issues(book, ep, out)
    # 1019 升格: coverage 自报知识点模糊查重 — 故事库 fail-open 条目 (主体只剩大卫/律师
    # 类通用名) 的确定性兜底 (梅斯特被解雇/遗嘱律师 ×3 集实锤)
    # 1019 修序: coverage 先落再查 — 旧序赋值在查重后, 本集新清单从不参战
    # (收官集回收费五件工具=重灾区, R4 后置刷新才暴露真提示 ×2)
    # 1103 Z2: coverage 保真清洗 — 自报未命中正文的幽灵申报剔除 (ep4 海尔砸冰箱
    # 正文0处实锤; 申报干净, 排重比对才不作假)
    _cov_kept, _cov_drop = _coverage_fidelity(out, coverage)
    if _cov_drop:
        logger.warning("[book] ep%d coverage 幽灵申报清洗 %d 项: %s",
                       ep.ep_index, len(_cov_drop), _cov_drop[:4])
    ep.coverage_json = _cov_kept
    issues += _coverage_dup_issues(book, ep)
    # 1103 T2: 预告复读闸 (提示级) — 与双排重同位, 修稿复检同规
    issues += _teaser_repeat_issues(book, ep, out)
    # 1126 预告对账闸 (提示级): 预告自恋 / 预告脱锚 — 与 T2 同源同规 (死正则同批修活)
    issues += _teaser_next_issues(book, ep, out)
    # 1126 跨集模去重闸 (提示级): 钩子痛点同模 / 转发话术同模 — 换皮复用非逐字复用,
    # _sibling_echo_issues (一字不差) 抓不住的那类
    issues += _hook_cta_echo_issues(book, ep, out)
    # 1126 宪法配套跨集两查 (提示级): 回顾咬合 / 跨集同句
    issues += _recap_stitch_issues(book, ep, out)
    issues += _sibling_echo_issues(book, ep, out)
    ok = not issues
    # 1019 清账: 删 theme_in_script/links_prev 死检查 — 总纲"主题"字段实为集标题,
    # 标题前8字逐字进稿恒 false (7集14项全 false 实锤), 人闸自检 tooltip 纯噪音;
    # 主题贴合/承接上集已由北斗星 issues + 模块总线(回顾+引入段)执法。
    # 1018 C4c 记录级 (集型任务卡 ep1 项): 系列导览命中 — 后续集标题头4字在稿率
    if ep.ep_index == 1:
        _guide_eps = [e2 for e2 in book.episodes if e2.ep_index > 1 and (e2.title or "").strip()]
        checks["ep1_guide_hits"] = f"{sum(1 for e2 in _guide_eps if e2.title[:4] in out)}/{len(_guide_eps)}"
    # 1019 B2 收官集预告残留兜底 (确定性删行已跑, 残留=变体形态, 记录级)
    if _is_laotan and ep.ep_index >= _total_eps and _total_eps > 1:
        # 1126 同死正则修活: (?!，?见) 保品牌句「咱们下一集，见」不误报
        if re.search(r"下[一]?集(?!，?见)[^。！？\n]{4,60}|下期[^。！？\n]{4,60}",
                     re.sub(r"【[^】]*】", "", out)):
            checks["finale_tease_left"] = True
    if coverage and coverages:
        flat = [c for cs in coverages for c in cs]
        dup = [c for c in coverage if c in flat]
        checks["coverage_dup"] = dup[:5]

    # 六拍模块总线 (0917 架构令): 结构真相源落库 (定稿后重解析, 与最终稿一致) —
    # 正文标签只是人读视图, TTS 模块墙/切场/分镜全取 ep.module_json
    modules = parse_modules(out)
    checks["modules"] = [m["name"] for m in modules]

    ep.script_text = out
    ep.module_json = modules or None
    ep.status = "draft"
    ep.script_generated_at = _now()  # 成稿时间 (0912): 测试期分辨各集版本
    # 0912: 新稿基于当前总纲 → 清 stale 标记 (rerun-outline 时打的旧总纲稿警示)
    _rm_out = {k: v for k, v in (ep.roadmap_json or {}).items() if k not in ("_stale_outline", "_skeleton")}
    if _sk_kept:
        _rm_out["_skeleton"] = _sk_kept   # 1126: 骨架落库 (下划线键不进喂料; 人闸回看/手改稿校验可取)
    ep.roadmap_json = {**_rm_out, "_checks": checks, "_issues": issues if not ok else []}
    try:
        (_gen_dir / "07_final.txt").write_text(out, encoding="utf-8")
        (_gen_dir / "meta.json").write_text(json.dumps({
            "ep": ep.ep_index, "title": ep.title, "chars": len(out),
            "issues": issues if not ok else [], "checks": checks,
            "coverage": coverage, "fd_used": bool(_fd_out),
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass
    db.commit()
    return ep


def _blocking_issues(ep: "Episode") -> list[str]:
    """阻断级问题 (1103 S3 严重度后缀约定): issue 文本含 "(阻断)" = confirm 硬拦.

    半角括号与 1019 案例排重 "案例跨集重复(阻断)" 同源兼容; S2 概念覆盖闸为首个
    新住户。提示级 (无后缀) 仍走人闸弹窗。"""
    return [str(i) for i in (ep.roadmap_json or {}).get("_issues") or []
            if "(阻断)" in str(i)]


def auto_confirm_if_anim_done(db: Session, ep: Episode) -> bool:
    """1004 用户令: 动画全生成完 → 逐集确认默认自过 (讲书页停在"确认第N集"
    与产线实况脱节, 操作以 API 实况为准)。

    判据: shots.json 存在且非空且全镜 anim_done, 且稿子未在动画之后重生成过
    (重稿 = 人工过稿语义回归, 不自动过)。幂等, 返回是否本次转 confirmed。"""
    if ep.status != "draft" or not ep.script_id:
        return False
    try:
        import json as _json

        from app.services.anim_pipeline.shots import shots_path

        p = shots_path(ep.book.book_title, ep.ep_index)
        if not p.exists():
            return False
        ss = (_json.loads(p.read_text(encoding="utf-8")).get("shots")) or []
        if not ss or not all(s.get("status") == "anim_done" for s in ss):
            return False
        if ep.script_generated_at and p.stat().st_mtime < ep.script_generated_at.timestamp():
            return False  # 稿子在动画之后重生成 → 回人工过稿
    except Exception:  # noqa: BLE001 — 判据失败不炸调用方 (页面照常)
        return False
    # 1103 S3: 阻断闸同规 — 旧版"预览产线豁免"直置 confirmed 绕过确认闸
    # (ep2 实锤: _issues 记录不拦照样出库), 豁免废止; 阻断未清留 draft 回人工
    _blocks = _blocking_issues(ep)
    if _blocks:
        logger.warning("[story] ep%d 阻断项未清, 动画完成自动确认跳过: %s",
                       ep.ep_index, _blocks[0][:80])
        return False
    ep.status = "confirmed"
    if all(e.status == "confirmed" for e in ep.book.episodes):
        ep.book.status = "done"
    db.commit()
    logger.info("[story] ep%d 动画全生成完 → 逐集确认自动通过 (%s)", ep.ep_index, ep.book.book_title)
    return True


def auto_confirm_by_anim(book_id: str, ep_index: int) -> bool:
    """无会话版 (GPU 批终点调用): 按书ID+集号自动过确认。"""
    from contextlib import closing

    from app.database import get_session_maker

    if get_session_maker() is None:
        return False
    with closing(get_session_maker()()) as db:
        ep = (db.query(Episode).join(BookProject)
              .filter(BookProject.id == book_id, Episode.ep_index == ep_index).first())
        if not ep:
            return False
        return auto_confirm_if_anim_done(db, ep)


def confirm_episode(db: Session, ep: Episode) -> Episode:
    # 1019 排重令③: 阻断式闸 — 工具集案例跨集重复未解决禁确认 (头尾集为提示, 不拦);
    # 1103 S3: 泛化为严重度后缀约定 "(阻断)" 一律禁确认 (S2 概念覆盖闸入住了),
    # auto_confirm_if_anim_done 已同闸 (预览产线豁免废止)
    _block = _blocking_issues(ep)
    if _block:
        raise ValueError("确认被阻断: " + " | ".join(_block[:3]))
    ep.status = "confirmed"
    if all(e.status == "confirmed" for e in ep.book.episodes):
        ep.book.status = "done"
    db.commit()
    return ep


# ── 级联重跑: 重跑 N 作废 N..末集 ───────────────────────────────────
def rerun_cascade(db: Session, book: BookProject, ep_index: int) -> BookProject:
    """作废 N..末集: 清稿 + 连产线链接一起作废.

    1019 清账: 只清稿不清 script_id 时, produce 命中 _existing already 分支把
    旧 Script 冒充新稿产物; module/bs1/导演链接同源旧稿, 留着误导消费端。
    旧 Script 级联删 (segments/audio_jobs/audio_files 随删, 磁盘 wav 留底 —
    同 produce force 语义); roadmap 旧稿问题单快照 (_issues/_checks) 随稿作废,
    重生成时三点齐查重落。
    """
    for e in book.episodes:
        if e.ep_index >= ep_index:
            if e.script_id:
                old = db.get(Script, e.script_id)
                if old:
                    db.delete(old)
            e.status = "pending"
            e.script_text = None
            e.script_generated_at = None
            e.coverage_json = []
            e.script_id = None
            e.module_json = None
            e.director_job_id = None
            e.bs1_pages_json = None
            rm = dict(e.roadmap_json or {})
            if "_issues" in rm or "_checks" in rm or "_skeleton" in rm:
                rm.pop("_issues", None)
                rm.pop("_checks", None)
                rm.pop("_skeleton", None)     # 1126: 骨架随稿作废 (下一版重生成)
                e.roadmap_json = rm
    book.status = "writing"
    db.commit()
    return book
