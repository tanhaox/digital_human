# -*- coding: utf-8 -*-
"""1126 宪法配套闸 — 书名落位 / 段欠写 / 步数对账 / 预告问句 (单稿四查) + 回顾咬合 / 跨集同句
(跨集两查)。全部提示级: 文案不带「(阻断)」→ 进问题单给人看, 不拦确认, 不进 LLM pass 验收。

ep3 实锤 (七集回放): 五个工具集全片不提书名 / ep3 拆解一 137 字对规格 305 / 工具名写「四步」
正文只有三步 / 下集预告是陈述句 / ep4 回顾引的问题在 ep3 现稿里已不存在 / ep3 与 ep4 七句一字不差。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.book_service import passes as P
from app.services.book_service.creation_common import constitution_issues
from app.services.book_service.episode_gen import (
    _hook_cta_echo_issues,
    _recap_stitch_issues,
    _sibling_echo_issues,
    _teaser_next_issues,
    _teaser_repeat_issues,
)

BOOK = "高效能人士的七个习惯"
LABELS = ["钩子", "回顾+引入", "核心概念拆解（一）", "核心概念拆解（二）", "书里怎么说的",
          "核心概念拆解（三）", "总结+下期预告"]
SECS = [(0, 28), (28, 56), (56, 117), (117, 178), (178, 200), (200, 233), (233, 300)]
FILLER = "这一句只是用来把段落凑到规格的长度没有任何实际的意思在里面。"   # 29 字


def _seg(idx: int, ratio: float = 1.0, extra: str = "") -> str:
    """按段规格×ratio 生成填充正文 (ratio<0.6 即触发段欠写)。"""
    a, b = SECS[idx]
    need = int((b - a) * 5 * ratio)
    body = "\n\n".join([FILLER] * max(1, need // len(FILLER)))
    return f"【{a}-{b}秒｜{LABELS[idx]}】\n\n{extra}{body}\n\n"


def _seg_bare(idx: int, body: str) -> str:
    """无垫裸段 (钩子/收尾闸专测: FILLER 跨集一字不差会污染同模比对)。"""
    a, b = SECS[idx]
    return f"【{a}-{b}秒｜{LABELS[idx]}】\n\n{body}\n\n"


def _script(**kw) -> str:
    """s<i>=替换第 i 段正文 (已拼好的段), 未给的段用填满规格的默认段。"""
    return "".join(kw.get(f"s{i}") or _seg(i) for i in range(len(LABELS)))


def _book(eps: dict[int, str]) -> NS:
    return NS(episodes=[NS(ep_index=i, script_text=t, roadmap_json={}) for i, t in sorted(eps.items())])


def _tail(text: str, repl: str) -> str:
    """替换末段最后一行内容 (预告行位置)。"""
    head, _, _ = text.rfind("\n\n"), 0, 0
    return text[:head] + "\n\n" + repl + "\n\n"


# ── ① 书名落位 ────────────────────────────────────────────────────────

def test_book_title_missing_flagged():
    iss = constitution_issues(_script(), book_title=BOOK, ep_index=3)
    assert any(i.startswith("书名缺席") for i in iss), iss
    assert not any(i.startswith(("段欠写", "步数")) for i in iss), iss   # 填满的段不误报


def test_book_title_once_flagged_but_fine_for_ep1():
    once = _script(s1=_seg(1, extra=f"这集接着拿《{BOOK}》当镜子。\n\n"))
    assert any(i.startswith("书名仅 1 处") for i in constitution_issues(once, book_title=BOOK, ep_index=3))
    assert constitution_issues(once, book_title=BOOK, ep_index=1) == []        # 首集只报书名一次


def test_book_title_first_mention_must_land_before_60s():
    late = _script(s2=_seg(2, extra=f"先拿《{BOOK}》说事。\n\n"),
                   s6=_seg(6, extra=f"《{BOOK}》这套我服。\n\n"))
    assert any(i.startswith("书名首现晚于60秒") for i in constitution_issues(late, book_title=BOOK, ep_index=3))
    early = _script(s1=_seg(1, extra=f"这集接着拿《{BOOK}》当镜子。\n\n"),
                    s6=_seg(6, extra=f"《{BOOK}》这套我服。\n\n"))
    assert not any(i.startswith("书名") for i in constitution_issues(early, book_title=BOOK, ep_index=3))


def test_finale_exempt_from_book_title_gate():
    assert constitution_issues(_script(), book_title=BOOK, ep_index=7, is_finale=True) == []


# ── ② 段欠写 ──────────────────────────────────────────────────────────

def test_segment_underfill_names_the_segment():
    iss = constitution_issues(_script(s2=_seg(2, ratio=0.45)), book_title=BOOK, ep_index=3, is_finale=True)
    hit = [i for i in iss if i.startswith("段欠写")]
    assert len(hit) == 1 and "核心概念拆解（一）" in hit[0] and "/规305" in hit[0], iss
    # 0.7 倍不算欠写 (ep5 拆解二 219/305 回放不命中)
    assert not any(i.startswith("段欠写") for i in
                   constitution_issues(_script(s3=_seg(3, ratio=0.7)), book_title=BOOK, ep_index=3))


# ── ③ 步数对账 ────────────────────────────────────────────────────────

def test_step_count_mismatch():
    three = _script(s2=_seg(2, extra="这套问话叫《选择自由四步判定法》。\n\n第一问，先认刺激。\n\n第二问，能管吗？\n\n第三问，选回应。\n\n"))
    assert any(i.startswith("步数不符") and "3 个步骤路标" in i for i in
               constitution_issues(three, book_title=BOOK, ep_index=3, is_finale=True))
    four = _script(s2=_seg(2, extra="这套问话叫《选择自由四步判定法》。\n\n第一问，先认刺激。\n\n第二问，能管吗？\n\n第三问，搬精力。\n\n第四问，选回应。\n\n"))
    assert not any(i.startswith("步数不符") for i in
                   constitution_issues(four, book_title=BOOK, ep_index=3, is_finale=True))
    # 书名号里的书名不算工具; 不用编号路标 (先/再/最后式) 不判
    titled = _script(s1=_seg(1, extra=f"这集拿《{BOOK}》当镜子。\n\n"))
    assert not any(i.startswith("步数") for i in constitution_issues(titled, book_title=BOOK, ep_index=3))


# ── ④ 预告=问句且贴尾 ─────────────────────────────────────────────────

def test_teaser_must_be_question_at_tail():
    stmt = _tail(_script(), "下一集，我们要做一件把终点当起点的事。")
    assert any(i.startswith("预告非问句或未贴尾") for i in constitution_issues(stmt, book_title=BOOK, ep_index=3))
    buried = _script(s6=_seg(6, extra="下一集，手里的方向该由谁来定？\n\n转给那个朋友，能帮他省半年弯路。\n\n"))
    assert any(i.startswith("预告非问句或未贴尾") for i in
               constitution_issues(buried, book_title=BOOK, ep_index=3))
    ok = _tail(_script(), "下一集，手里的方向到底该由谁来定？")
    assert not any(i.startswith("预告") for i in constitution_issues(ok, book_title=BOOK, ep_index=3))


def test_teaser_gate_skips_ep1_and_finale():
    stmt = _tail(_script(), "下一集，我们要做一件把终点当起点的事。")
    assert not any(i.startswith("预告") for i in constitution_issues(stmt, book_title=BOOK, ep_index=1))
    assert not any(i.startswith("预告") for i in
                   constitution_issues(stmt, book_title=BOOK, ep_index=7, is_finale=True))


# ── 快照接线: 可选部件 + 提示级 ────────────────────────────────────────

def test_snapshot_constitution_is_opt_in_and_advisory():
    text = _script()
    assert "constitution" not in P.snapshot(text, target=300, book_title=BOOK, include=("validate", "flow"))
    snap = P.snapshot(text, target=300, book_title=BOOK, ep_index=3, include=("constitution",))
    assert snap["constitution"] and all("(阻断)" not in i for i in snap["constitution"])


# ── ⑤ 回顾咬合 ────────────────────────────────────────────────────────

def test_recap_must_match_previous_episode_current_tail():
    q = "火气上头的那一下，怎么按下暂停键"
    prev_old = _tail(_script(), f"下一集，{q}？")
    prev_new = _tail(_script(), "下一集，手里的方向到底该由谁来定？")
    cur = _script(s1=_seg(1, extra=f"上集我们问：{q}？\n\n差别就在那半秒钟。\n\n"))
    book_ok = _book({2: prev_old, 3: cur})
    assert _recap_stitch_issues(book_ok, book_ok.episodes[1], cur) == []
    book_bad = _book({2: prev_new, 3: cur})
    assert len(_recap_stitch_issues(book_bad, book_bad.episodes[1], cur)) == 1
    assert _recap_stitch_issues(book_bad, NS(ep_index=1, script_text=cur), cur) == []   # 首集无上集
    assert _recap_stitch_issues(book_bad, book_bad.episodes[1], _script()) == []        # 没引上集问题不判


# ── ⑥ 跨集同句 ────────────────────────────────────────────────────────

def test_sibling_echo_merges_and_exempts_labels_injection_recap():
    cta = "转给那个还在硬扛加码的朋友，这套问话能帮他省半年弯路。"
    q = "为什么有人被领导骂完能笑着改方案，有人却当场崩溃"
    a = _script(s6=_seg(6, extra=cta + "\n\n"), s1=_seg(1, extra=f"上集我们问：{q}？\n\n"))
    b = _script(s6=_seg(6, extra=cta + "\n\n"))
    book = _book({2: b, 3: a})
    iss = _sibling_echo_issues(book, book.episodes[1], a)
    assert len(iss) == 1 and iss[0].startswith("跨集同句: 1 句") and "×第2集" in iss[0], iss
    # 回顾段引用上一集预告 (设计好的回声) / 标签行 / 系统注入行 都不算
    prev = _script(s6=_seg(6, extra=f"下一集，{q}？\n\n"))
    cur = _script(s1=_seg(1, extra=f"上集我们问：{q}？\n\n"))
    book2 = _book({2: prev, 3: cur})
    assert _sibling_echo_issues(book2, book2.episodes[1], cur) == []


# ── 端到端补漏 (ep3 新宪法首稿实锤): 受众两层规则的用语「同构」被写进台词 ──

def test_bridge_jargon_is_flagged_and_rewritten():
    from app.services.book_service.creation_common import validate_script
    from app.services.compliance import jargon_substitute
    line = "你做乙方也一样。客户一句话把你点着，本质同构。"
    out, hits = jargon_substitute(line)
    assert out == "你做乙方也一样。客户一句话把你点着，是一回事。" and "本质同构" in hits
    assert any(i.startswith("内部黑话渗稿") and "机制同构" in i for i in
               validate_script("机制同构。", 300, book_title=BOOK)[1])


# ── ⑦ 预告对账 (1126): 死正则修活 + 自恋 + 脱锚 ─────────────────────────

def test_teaser_regex_matches_all_real_formats():
    from app.services.book_service.episode_gen import _TEASE_RE
    for fmt in ("下一集，我们来测测你的成长阶段：你以为的成熟可能只是在假装独立？",
                "下一集给你刺激-回应暂停键，先夺回人生主动权",
                "下一集咱们聊：手里的方向，到底该由谁来定？",
                "下集聊聊：为什么好人缘不是请客吃饭？"):
        assert _TEASE_RE.findall(fmt), fmt
    assert not _TEASE_RE.findall("我是老谭，拆一本书，翻一座山。咱们下一集，见。")
    assert not _TEASE_RE.findall("整套五件工具的行动清单统一放在第七集行动册等你。")


def _book_with_roadmap(eps: dict[int, tuple[str, dict]]) -> NS:
    return NS(episodes=[NS(ep_index=i, script_text=t, roadmap_json=rm)
                        for i, (t, rm) in sorted(eps.items())])


def test_teaser_repeat_fires_on_real_ep5_ep6_verbatim_pair():
    t = "下一集，为什么有人帮你一次就记你十年，有人天天请客吃饭却换不来真心？"
    book = _book({5: _tail(_script(), t), 6: _tail(_script(), t)})
    iss = _teaser_repeat_issues(book, book.episodes[1], book.episodes[1].script_text)
    assert len(iss) == 1 and iss[0].startswith("预告复读上集预告"), iss
    assert _teaser_repeat_issues(book, book.episodes[0], book.episodes[0].script_text) == []  # 首集豁免


def test_teaser_narcissus_fires_on_ep6_real_case():
    hook = "为什么说，你对客户笑脸相迎，对家人却恶语相向？\n\n为什么你天天请客吃饭，关键时刻却没人帮你？"
    t = "下一集，为什么有人帮你一次就记你十年，有人天天请客吃饭却换不来真心？"
    cur = _script(s0=_seg(0, extra=hook + "\n\n"), s6=_seg(6, extra=t + "\n\n"))
    nxt_rm = {"主题": "行动册装订 —— 五件工具一页纸，从明天开始自动驾驶"}
    book = _book_with_roadmap({6: (cur, {}), 7: ("", nxt_rm)})
    iss = _teaser_next_issues(book, book.episodes[0], cur)
    assert any(i.startswith("预告自恋") for i in iss), iss
    assert any(i.startswith("预告脱锚") for i in iss), iss   # 对下集行动册重合≈0
    # 合法预告不误报: ep4 真预告 vs ep5 真 roadmap (校准 0.24)
    ok_t = "下一集，为什么你列了十条待办，完成的永远是那三件急事？"
    ok_cur = _script(s6=_seg(6, extra=ok_t + "\n\n"))
    ok_rm = {"主题": "要事过滤网 —— 第四代时间管理，把伪工作挡在门外",
             "黄金三秒钩子": "为什么说，你的日程表满满当当，年终总结却写不出三件有价值的事？",
             "承上": "宪法有了，方向有了", "启下": "下一集给你要事过滤网——把80%的伪工作挡在门外"}
    book_ok = _book_with_roadmap({4: (ok_cur, {}), 5: ("", ok_rm)})
    assert _teaser_next_issues(book_ok, book_ok.episodes[0], ok_cur) == []


def test_teaser_gates_skip_when_no_teaser_or_no_labels():
    book = _book_with_roadmap({6: (_script(), {}), 7: ("", {"主题": "行动册装订"})})
    assert _teaser_next_issues(book, book.episodes[0], _script()) == []        # 无预告
    hook = "为什么你天天请客吃饭，关键时刻却没人帮你？"
    cur = _script(s0=_seg(0, extra=hook + "\n\n"), s6=_seg(6, extra="下一集，" + hook + "\n\n"))
    book2 = _book_with_roadmap({6: (cur, {}), 7: ("", {})})
    assert any(i.startswith("预告自恋") for i in _teaser_next_issues(book2, book2.episodes[0], cur))
    book3 = _book_with_roadmap({6: ("先讲概念。\n\n下一集，为什么你天天请客吃饭，关键时刻却没人帮你？\n\n", {})})
    assert _teaser_next_issues(book3, book3.episodes[0], book3.episodes[0].script_text) == []  # 旧裸稿无钩子段标签→自指跳过; 无下集→脱锚跳过


# ── ⑧ 跨集模去重: 钩子痛点同模 + 转发话术同模 ────────────────────────────

def test_hook_pain_echo_fires_on_real_ep4_ep5_pair():
    h4 = "为什么说，你每天忙得团团转，却说不清自己在忙什么？\n\n年终总结写不出三件真正重要的事。\n\n这集给你一份宪法撰写器，六步写完，明天就能用。"
    h5 = "为什么说，你的日程表满满当当，年终总结却写不出三件有价值的事？\n\n这集给你一张网，把伪工作挡在门外。"
    cur = _script(s0=_seg_bare(0, h5))
    prev = _script(s0=_seg_bare(0, h4))
    book = _book_with_roadmap({4: (prev, {}), 5: (cur, {})})
    iss = _hook_cta_echo_issues(book, book.episodes[1], cur)
    assert any(i.startswith("钩子痛点同模") and "年终总结" in i for i in iss), iss
    # 房式句模「这集给你X」(覆 0.29) 与不同痛点不误报
    h4b = "为什么说，你每天忙得团团转，却说不清自己在忙什么？\n\n这集给你一份宪法撰写器，六步写完，明天就能用。"
    book_ok = _book_with_roadmap({4: (_script(s0=_seg_bare(0, h4b)), {}), 5: (cur, {})})
    assert _hook_cta_echo_issues(book_ok, book_ok.episodes[1], cur) == []


def test_cta_mold_echo_fires_on_cluster_and_spares_legit_variant():
    cta4 = "转给那个还在硬扛加码的朋友，这套问话能帮他省半年弯路。"
    cta5 = "转给那个还在硬扛加码的朋友，这张网能帮他省半年弯路。"
    cta3 = "转给那个天天陪客户受气的乙方朋友，这四句问话，能帮他少顶十回嘴。"
    far = _script(s6=_seg_bare(6, cta3))
    prev = _script(s6=_seg_bare(6, cta4))
    cur = _script(s6=_seg_bare(6, cta5))
    book = _book_with_roadmap({3: (far, {}), 4: (prev, {}), 5: (cur, {})})
    iss = _hook_cta_echo_issues(book, book.episodes[2], cur)
    assert any(i.startswith("转发话术同模") and "第4集" in i for i in iss), iss
    assert not any(i.startswith("转发话术同模") for i in
                   _hook_cta_echo_issues(book, book.episodes[0], far)), "ep3 合法变体 (J≈0.29) 不误报"


# ── ⑨ 场面密度: 对白场面 + 列表口播 ────────────────────────────────────

def test_scene_dialogue_floor_for_tool_eps():
    from app.services.book_service.creation_common import scene_issues
    dry = _script()   # 填充稿零对白
    assert any(i.startswith("场面密度") for i in scene_issues(dry, ep_index=5))
    live = _script(s2=_seg(2, extra="闺蜜指着计划表问：你希望我放下哪个？\n\n"),
                   s3=_seg(3, extra="她答：先肯定，再拒绝，再感谢。\n\n"))
    assert not any(i.startswith("场面密度") for i in scene_issues(live, ep_index=5))
    one = _script(s2=_seg(2, extra="他厉声呵斥：你上星期也这样。"))
    assert any(i.startswith("场面密度") and "仅 1 处" in i for i in scene_issues(one, ep_index=5))
    # ≥8 字引语算场面, 惊吓短引号「紧急」不算
    quoted = _script(s2=_seg(2, extra="他当场复述：“这个计划听起来不错，确实值得一试。”\n\n"))
    assert any(i.startswith("场面密度") and "仅 1 处" in i for i in scene_issues(quoted, ep_index=5))
    # ep1 导览集 / 收官集豁免
    assert not any(i.startswith("场面密度") for i in scene_issues(dry, ep_index=1))
    assert not any(i.startswith("场面密度") for i in scene_issues(dry, ep_index=7, is_finale=True))


def test_list_recitation_gate_matrix_but_not_tool_steps():
    from app.services.book_service.creation_common import scene_issues
    matrix = _script(s3=_seg(3, extra="\n".join(
        f"第{n}象限，第{n}类的事，比如举例说明范围。" for n in "一二三四") + "\n\n"))
    iss = scene_issues(matrix, ep_index=5)
    assert any(i.startswith("列表口播") and "核心概念拆解（二）" in i and "4 条" in i for i in iss), iss
    steps = _script(s3=_seg(3, extra="\n".join(
        f"第{n}问，先认刺激再谈回应说明。" for n in "一二三四") + "\n\n"))
    assert not any(i.startswith("列表口播") for i in scene_issues(steps, ep_index=5))
    three = _script(s3=_seg(3, extra="\n".join(
        f"第{n}代，代表当时的通行做法。" for n in "一二三") + "\n\n"))
    assert not any(i.startswith("列表口播") for i in scene_issues(three, ep_index=5))


def test_snapshot_scene_is_opt_in_and_advisory():
    text = _script()
    assert "scene" not in P.snapshot(text, target=300, book_title=BOOK, ep_index=5,
                                     include=("validate", "flow"))
    snap = P.snapshot(text, target=300, book_title=BOOK, ep_index=5, include=("scene",))
    assert snap["scene"] and all("(阻断)" not in i for i in snap["scene"])


# ── ⑩ 口径三则口播化 (1212 病灶⑤): 护身符腔 + 收口旧句式 ─────────────────

def test_case_gate_spoken_qualifiers_pass_paper_opener_fires():
    from app.services.book_service.creation_common import _zh_brand_case_issues
    # 口播化限定词全部过闸 (含 1212 扩表: 报道/新闻/书里)
    for line in ("这事当年媒体就报过，海尔1985年当众砸了76台冰箱，推行变革从不留情面。",
                 "海底捞早期有个规矩，员工收入直接跟顾客满意度挂钩，属于内部制度打法。",
                 "媒体当年报道过，海尔把问题冰箱当众砸掉，宣布转型。",
                 "书里写了华为当年提出聚焦主航道，实行资源战略级聚焦。",
                 "财报里披露过蒙牛跟经销商建利益共同体的做法，属于组织战略。"):
        iss = [i for i in _zh_brand_case_issues(line, BOOK) if "限定词" in i or "护身符" in i]
        assert iss == [], (line, iss)
    # 论文腔整句开头中镖 (ep2/ep5 实锤原句)
    paper = _zh_brand_case_issues("公开报道显示，华为当年提出聚焦主航道，把资源做战略级聚焦。", BOOK)
    assert any(i.startswith("护身符腔") for i in paper), paper
    paper2 = _zh_brand_case_issues("公开报道、当年对外披露，海尔1985年当众砸了76台缺陷冰箱。", BOOK)
    assert any(i.startswith("护身符腔") for i in paper2), paper2
    # 口播化改写后即消
    fixed = _zh_brand_case_issues("这事当年媒体就报过——华为提出聚焦主航道，把资源做战略级聚焦。", BOOK)
    assert not any(i.startswith("护身符腔") for i in fixed), fixed


def test_case_gate_flags_old_closing_formula_and_pool_is_clean():
    from app.services.book_service.creation_common import _zh_brand_case_issues
    old = _zh_brand_case_issues("这个动作印证了书中观点：先存后取，账户才能运转。", BOOK)
    assert any(i.startswith("收口旧句式") for i in old), old
    from app.services.book_service.episode_gen import _CLOSING_POOL
    assert len(set(_CLOSING_POOL)) == len(_CLOSING_POOL) == 5
    for line in _CLOSING_POOL:
        assert "印证" not in line and "注脚" not in line, line
    # 池句各自不带品牌判词 (口径①: 只收口不评企业)
    for line in _CLOSING_POOL:
        assert _zh_brand_case_issues("海尔砸了冰箱。" + line, BOOK) == [] or \
            not any("不评企业" in i for i in _zh_brand_case_issues("海尔砸了冰箱。" + line, BOOK))


# ── ⑪ 钩子问壳禁令 (1212 病灶①): 「为什么说，」房式开头作废 ────────────────

def _hook_seg_body(first_line: str) -> str:
    return _script(s0=_seg_bare(0, first_line + "\n\n你不是脾气差，是把遥控器交给了别人。\n\n"
                                          "这集给你一个开关，切断情绪自动驾驶。\n\n"))


def test_hook_shell_opener_fires_but_assertion_passes():
    from app.services.book_service.creation_common import hook_position_issues
    ref = "老板骂你一句，你整天心情糟糕；伴侣一个眼神，你瞬间爆炸"
    shell = _hook_seg_body("为什么说，老板骂你一句，你整天心情糟糕？")
    assert any(i.startswith("钩子问壳") for i in hook_position_issues(shell, ref))
    # 断言直出 (无论问句断言) 都合法 — 原「首句疑问式」检查已废
    assertive = _hook_seg_body("老板骂你一句，你整天心情糟糕。不是你脾气差。")
    assert not any(i.startswith(("钩子问壳", "钩子首句")) for i in hook_position_issues(assertive, ref))
    question = _hook_seg_body("老板骂你一句，你整天心情糟糕吗？不是你脾气差。")
    assert not any(i.startswith(("钩子问壳", "钩子首句")) for i in hook_position_issues(question, ref))
    # 所以说 同壳同禁; 裸「为什么」是自然口语, 不禁
    assert any(i.startswith("钩子问壳") for i in hook_position_issues(_hook_seg_body("所以说，老板骂你一句就崩？"), ref))
    assert not any(i.startswith("钩子问壳") for i in hook_position_issues(_hook_seg_body("为什么老板骂一句你就崩？"), ref))


def test_hook_open_mold_cross_episode_check():
    cur = _script(s0=_seg_bare(0, "你有没有过这种时刻：方案改到第十版，你连字体都不会调了？\n\n这集给你一张过滤网。\n\n"))
    prev_same = _script(s0=_seg_bare(0, "你有没有发现：越是熟练的人，越容易被小事绊倒？\n\n这集给你一个暂停键。\n\n"))
    prev_diff = _script(s0=_seg_bare(0, "老板骂你一句，你整天心情糟糕。不是你脾气差。\n\n这集给你一个开关。\n\n"))
    book = _book_with_roadmap({3: (prev_diff, {}), 4: (prev_same, {}), 5: (cur, {})})
    iss = _hook_cta_echo_issues(book, book.episodes[2], cur)
    assert any(i.startswith("钩子开头同模") and "第4集" in i for i in iss), iss
    book_ok = _book_with_roadmap({4: (prev_diff, {}), 5: (cur, {})})
    assert not any(i.startswith("钩子开头同模") for i in
                   _hook_cta_echo_issues(book_ok, book_ok.episodes[1], cur))


# ── ⑫ 房式骨架关节去同模 (1212 病灶②): 行动册句池 / 收尾关节 / 回顾变体 ────

def test_booklet_pool_rotates_and_dodges_counting_gate():
    import re
    from app.services.book_service.episode_gen import _booklet_sentence
    outs = [_booklet_sentence(i, "五件工具", i - 1) for i in range(2, 8)]
    assert len(set(outs)) == len(outs), "相邻集行动册句必须不同款"
    for s in outs:
        assert "行动册" in s and "末集" in s
        # 收尾计数收口闸三窄 pattern (creation_common.validate_script 同款): 「第X集…装订/行动册」
        assert not re.search(r"第[一二三四五六七八九\d]\s*集[^。！？\n]{0,20}(装订|集齐|拼完|行动册)", s), s


def test_tail_joint_mold_echo_adjacent():
    q = "为什么重要的事总被插队？"
    cta5 = _seg_bare(6, "很多人说要事第一就是列优先级，还有人说关键是学会拒绝，你站哪边？\n\n"
                        "下次制定周计划前，翻出来过一遍再排日程。\n\n"
                        "下一集，为什么有人帮你一次就记你十年？\n\n")
    cta6 = _seg_bare(6, "很多人说要主动付出，还有人说要设立边界，你站哪边？\n\n"
                        "下次想发火前，翻出来过一遍再开口。\n\n"
                        "下一集，五件工具怎么拼成一张行动清单？\n\n")
    cta3 = _seg_bare(6, "这两派你身边各有一个，你押哪边？\n\n"
                        "存下这三句，下次评审方案前照着走一遍。\n\n"
                        "下一集，手里的方向该由谁来定？\n\n")
    prev = _script(s6=cta5)
    cur = _script(s6=cta6)
    far = _script(s6=cta3)
    book = _book_with_roadmap({3: (far, {}), 5: (prev, {}), 6: (cur, {})})
    iss = _hook_cta_echo_issues(book, book.episodes[2], cur)
    assert any(i.startswith("收尾关节同模") and "你站哪边" in i and "第5集" in i for i in iss), iss
    assert any(i.startswith("收尾关节同模") and "翻出来过一遍" in i for i in iss), iss
    # 换款收尾 (ep3) 与相邻不同款 → 不报
    rotated = _script(s6=cta3)
    book_ok = _book_with_roadmap({5: (prev, {}), 6: (rotated, {})})
    assert not any(i.startswith("收尾关节同模") for i in
                   _hook_cta_echo_issues(book_ok, book_ok.episodes[1], rotated))


def test_recap_stitch_accepts_opening_variants():
    q = "火气上头的那一下，怎么按下暂停键"
    prev = _tail(_script(), f"下一集，{q}？")
    variant = _script(s1=_seg(1, extra="上一集结尾留了个扣子：" + q + "？\n\n差别就在那半秒钟。\n\n"))
    book = _book({2: prev, 3: variant})
    assert _recap_stitch_issues(book, book.episodes[1], variant) == []
    stale = _script(s1=_seg(1, extra="上一集结尾留了个扣子：手里的方向到底该由谁来定？\n\n差别就在那半秒钟。\n\n"))
    assert len(_recap_stitch_issues(book, book.episodes[1], stale)) == 1
    # 非问句引导 (「上集说的方法：X」) 不勾进咬合检查
    notq = _script(s1=_seg(1, extra="上集说的那个方法：要事第一。\n\n差别就在那半秒钟。\n\n"))
    assert _recap_stitch_issues(book, book.episodes[1], notq) == []
