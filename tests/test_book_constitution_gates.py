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
    _recap_stitch_issues,
    _sibling_echo_issues,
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
