"""拆书线字数带三档测试 (2026-10-18 C4a, 北斗星第3/5条; 1103 精简令带重标):
语速 5.0 实测锚 (《定位》7 集 full_paragraph.wav, median 4.974) + 平台包络 3:00-5:30
(1103 用户令⑤: 5+min→3-5min, 时长越长越拿不到完播率标签; 上界 330 容存量 300s)。
"""
from __future__ import annotations

from app.services.book_service.creation_common import (
    PLATFORM_DURATION_BAND,
    RATE_FAST,
    RATE_SLOW,
    SPEECH_RATE,
    hook_position_issues,
    validate_script,
    word_band,
)
from app.services.book_service.passes import word_band_ok

_LABELS = ("【0-28秒｜钩子】", "【28-56秒｜回顾+引入】", "【56-117秒｜核心概念拆解（一）】",
           "【117-178秒｜核心概念拆解（二）】", "【178-233秒｜核心概念拆解（三）】",
           "【233-300秒｜总结+下期预告】")


def _script(chars: int, title: str = "值得信赖的顾问：成为客户心中无可替代的人") -> str:
    """六标签 + 均分填充到指定净字数 (标签不计字数)。"""
    body = "字" * chars
    per = chars // 6 + 1
    parts, i = [], 0
    for lab in _LABELS:
        parts.append(lab)
        parts.append(body[i:i + per])
        i += per
    return title.join(["", ""]) + "\n".join(parts)


# ── word_band: 相对带 ∩ 平台包络 ──

def test_band_300s():
    """300s 集: cap=1500 → 软带 [1350,1620]∩包络[956,1590] = [1350,1590] (上限吃包络)。"""
    assert word_band(300) == (1350, 1590, 1200, 1590)


def test_band_platform_envelope_floor_lifts_short_targets():
    """短目标集 (195s): 相对下限 877 被包络抬到 956 — 最快语速 5.31 下仍 >3:00。"""
    lo, hi, hlo, hhi = word_band(195)
    assert lo == 956 and hlo == 956
    assert lo / RATE_FAST > 180 and hhi / RATE_SLOW < 330


def test_band_long_target_ceiling_capped_by_envelope():
    """长目标集 (330s): 相对上限 1782 被包络压到 1590 — 最慢语速 4.82 下仍 <5:30。"""
    lo, hi, hlo, hhi = word_band(330)
    assert hi == 1590 and hhi == 1590
    assert lo / RATE_FAST > 180 and hhi / RATE_SLOW < 330


def test_band_nonempty_across_platform_band():
    """平台带内任意目标, 修复带必非空 (180s 与 330s 两端点也成立)。"""
    for t in (180.5, 210, 260, 329.5):
        lo, hi, _, _ = word_band(t)
        assert lo <= hi, f"target={t} 带子为空"


def test_speech_rate_constants_match_measurement():
    """实测锚: median 4.974≈5.0, 区间 [4.82, 5.31]; 平台带 (180, 330)s — 1103 精简令。"""
    assert SPEECH_RATE == 5.0 and RATE_FAST == 5.31 and RATE_SLOW == 4.82
    assert PLATFORM_DURATION_BAND == (180.0, 330.0)


# ── validate_script: 三档判定 ──

def test_validate_soft_over_band_1400_at_240s():
    """1019 用户令① (字数执法降级) + 1103 带: 1400 字超 240s 软带 (1296) 但在硬线 (1440) 内
    → 不报字数 issue (超带=板块预算弹性, 非硬伤)。300s 档软硬上限同吃包络 1590,
    软带专区间只在 ≤~295s 目标存在, 故用 240s 验软带语义。"""
    issues = validate_script(_script(1400), 240)[1]
    assert not [i for i in issues if i.startswith("字数")]


def test_validate_hard_line_over_1800():
    """1019 用户令① + 1103 带重标: 1650 字 (300s) 破 5分半包络 (1590) → "超出5分半包络" 硬伤
    issue (压缩 pass 靠"超出"触发); 2100 字同理。"""
    issues = validate_script(_script(1650), 300)[1]
    wc = [i for i in issues if i.startswith("字数")]
    assert len(wc) == 1 and "超出5分半包络 1590" in wc[0]
    issues = validate_script(_script(2100), 300)[1]
    assert len([i for i in issues if i.startswith("字数")]) == 1


def test_validate_in_band_clean():
    """1500 字 (300s, 带 1350-1590) 落带内 → 无字数 issue。"""
    issues = validate_script(_script(1500), 300)[1]
    assert not [i for i in issues if i.startswith("字数")]


def test_validate_under_envelope_floor():
    """1019 用户令② (时长松绑): 900 字破包络下限 (956) → 不再报 (表达优先,
    完播阈值不约束; >3:00 平台门归人闸自查)。"""
    issues = validate_script(_script(900), 300)[1]
    assert not [i for i in issues if i.startswith("字数")]


# ── word_band_ok: 距带比较用新带 ──

def test_word_band_ok_uses_new_band():
    """1560 (带外近) 距带近于 1700 (带外远) → True; 反向 False。"""
    base = ["字数 1700 超出 1590 (目标300s → 1350-1590)"]
    closer = ["字数 1560 超出 1590 (目标300s → 1350-1590)"]  # 假设文案, 只取数字
    assert word_band_ok(closer, base, 300) is True
    assert word_band_ok(base, closer, 300) is False


# ── C2 书名错写闸 (1018; fdopen 无书名字段意译《被信任的专业顾问》实锤) ──

_BOOK = "值得信赖的顾问：成为客户心中无可替代的人"


def test_bookname_gate_flags_paraphrase():
    t = _script(1500).replace("字" * 50, "《被信任的专业顾问》" + "字" * 38, 1)
    issues = validate_script(t, 300, book_title=_BOOK)[1]
    assert any(i.startswith("书名错写") and "被信任的专业顾问" in i for i in issues)


def test_bookname_gate_allows_full_and_main():
    t = _script(1500).replace("字" * 50, f"《{_BOOK}》主名《值得信赖的顾问》" + "字" * 10, 1)
    issues = validate_script(t, 300, book_title=_BOOK)[1]
    assert not [i for i in issues if i.startswith("书名错写")]


def test_bookname_gate_tool_name_not_flagged():
    t = _script(1500).replace("字" * 50, "《付费主体判定表》" + "字" * 36, 1)
    issues = validate_script(t, 300, book_title=_BOOK)[1]
    assert not [i for i in issues if i.startswith("书名错写")]


# ── C4c 收尾计数收口闸 (1018; ep1 "这7集一集一件工具…第7集装订" 穿透禁令实锤) ──

_TAIL_OK = "下集聊聊：为什么把自己活成百科全书。转给还在硬扛的朋友，这张表能帮他。收藏起来，下次立项前翻出来过一遍。"


def _tail_script(tail: str) -> str:
    t = _script(1500, title=_BOOK)
    return t[: t.rfind("字")] + tail


def test_counting_gate_flags_series_count_wrap():
    tail = "这7集一集一件工具，完整行动册在第7集装订。\n" + _TAIL_OK
    issues = validate_script(_tail_script(tail), 300, book_title=_BOOK, require_cta=True)[1]
    assert any(i.startswith("收尾计数收口") for i in issues)


def test_counting_gate_allows_normal_preview_and_cta():
    issues = validate_script(_tail_script(_TAIL_OK), 300, book_title=_BOOK, require_cta=True)[1]
    assert not [i for i in issues if i.startswith("收尾计数收口")]


def test_counting_gate_finale_exempt():
    tail = "这套7集拼完了，行动册齐了。\n转给朋友。收藏起来翻出来用。"
    issues = validate_script(_tail_script(tail), 300, book_title=_BOOK,
                             require_cta=True, finale=True)[1]
    assert not [i for i in issues if i.startswith("收尾计数收口")]


# ── C4c 黄金三秒钩子落位闸 (1018; ep1 钩子埋 ~25s 实锤, 工具集/收官集适用) ──

_HOOK = "你的方案被毙掉，根本不是因为不专业，而是因为你没拿到信任这张底牌。"


def test_hook_position_pass_when_leading():
    """1212 病灶①后: 落位+答案锚 齐、开场断言直出 (问句/断言皆可, 禁「为什么说，」问壳) 才清零。
    (旧 1018 版要求首句疑问式 — 该规则 1212 用户令作废, 问壳反成违规。)"""
    t = ("【0-28秒｜钩子】\n你的方案被毙掉，根本不是因为不专业？\n"
         "这集把答案拆成三个判定刻度。\n" + "字" * 120
         + "\n【28-56秒｜回顾+引入】\n回顾。你是第几年看破的？\n")
    assert hook_position_issues(t, _HOOK) == []


def test_hook_position_flag_when_buried():
    t = "【0-28秒｜钩子】\n" + "字" * 200 + "\n" + _HOOK[:20] + "\n【28-56秒｜回顾+引入】\n回顾。"
    assert any("黄金三秒钩子未落位" in i for i in hook_position_issues(t, _HOOK))


def test_hook_position_ep1_exempt_via_empty_ref():
    assert hook_position_issues("任意稿", "") == []


# ── 1018 用户令: 评论钩禁贬收藏 (ep2 "收藏夹吃灰" 实锤, 互动链收藏>评论) ──

def test_comment_hook_devaluing_save_flagged():
    t = _script(1500).replace("字" * 50, "上集那张表还在收藏夹吃灰的，评论区报个到。" + "字" * 20, 1)
    issues = validate_script(t, 300, book_title=_BOOK)[1]
    assert any(i.startswith("评论钩贬收藏") for i in issues)


def test_comment_hook_usage_based_not_flagged():
    t = _script(1500).replace("字" * 50, "上集那张表用上的，评论区说说卡在哪一步。" + "字" * 22, 1)
    issues = validate_script(t, 300, book_title=_BOOK)[1]
    assert not [i for i in issues if i.startswith("评论钩贬收藏")]


# ── 1018 v3 互动钩: 钩≠邀请 + 1:30 在场闸 + 控制符渗稿 (17集2评论实锤) ──

_L6 = ("【0-28秒｜钩子】", "【28-56秒｜回顾+引入】", "【56-117秒｜核心概念拆解（一）】",
       "【117-178秒｜核心概念拆解（二）】", "【178-233秒｜核心概念拆解（三）】", "【233-300秒｜总结+下期预告】")


def _hook_script(recap: str, extra: str = "") -> str:
    return "\n".join([_L6[0], "断言开头。", "字" * 150, _L6[1], recap, "字" * 80,
                      _L6[2], "概念一。", "字" * 300, _L6[3], "概念二。", "字" * 300,
                      _L6[4], "概念三。", "字" * 300, _L6[5], "转给他。收藏起来翻出来。"]) + extra


def test_hard_invitation_banned():
    t = _hook_script("上集那张表用上的，评论区说说卡在哪一步。")
    issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
    assert any(i.startswith("硬邀请无效") for i in issues)


def test_itch_hook_missing_flagged():
    t = _hook_script("方向有了，这是第1件工具。")
    issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
    assert any(i.startswith("1:30战区缺痒点钩") for i in issues)


def test_itch_hook_legal_variants_pass():
    for recap in ("这一层我是第八年才看破的，你是第几年？",
                  "二三线的办公室有条暗规律：活最重的人，往往不是明年升的那个。",
                  "我第一次汇报，开场白练了一晚上。"):
        t = _hook_script(recap)
        issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
        assert not [i for i in issues if i.startswith(("1:30战区", "硬邀请"))], recap


def test_ctrl_marker_leak_flagged():
    t = _hook_script("这是第1件工具。你是第几年？", extra="-0.3s-A：专注")
    issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
    assert any(i.startswith("控制符渗稿") for i in issues)


def test_gates_scoped_to_laotan_only():
    t = _hook_script("上集那张表用上的，评论区说说。")
    issues = validate_script(t, 300, book_title=_BOOK, require_cta=False)[1]
    assert not [i for i in issues if i.startswith(("硬邀请", "1:30战区"))]


# ── 1018 视听一致 (用户令: 画面无表格) — 口播禁开"表"的视觉支票 ──

def test_table_reference_flagged():
    for s in ("把这张表转给还在硬扛的朋友。", "工具定名：这张定位表叫《空位判定表》。",
              "这张三面墙定位表，能帮他省半年弯路。"):
        t = _hook_script("这一层我是第八年才看破的，你是第几年？").replace(
            "转给他。收藏起来翻出来。", s + " 转给他。收藏起来翻出来。")
        issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
        assert any(i.startswith("视听不一致·表") for i in issues), s


def test_table_gate_clean_wording_passes():
    t = _hook_script("这一层我是第八年才看破的，你是第几年？").replace(
        "转给他。收藏起来翻出来。", "把这套问话转给还在硬扛的朋友。收藏起来翻出来。")
    issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
    assert not [i for i in issues if i.startswith("视听不一致·表")]


def test_table_gate_excludes_common_words():
    """代表/表达/时间表等常用词不误伤 (窄pattern: 表格/指示词+表/《…表》)。"""
    t = _hook_script("这一层我是第八年才看破的，你是第几年？").replace(
        "转给他。收藏起来翻出来。", "他能代表团队表达立场。转给他。收藏起来翻出来。")
    issues = validate_script(t, 300, book_title=_BOOK, require_cta=True)[1]
    assert not [i for i in issues if i.startswith("视听不一致·表")]


# ── 1018 钩子结构三律: 首句疑问式 + 30s 答案锚 (ep2 旧稿留存跑80%实锤) ──

def test_hook_shell_flagged_and_assertion_legal():
    """1212 病灶①: 「为什么说，」统一问壳=房式腔中镖; 断言直出合法 (旧「首句非疑问式」检查作废)。"""
    shell = ("【0-28秒｜钩子】\n为什么说，把自己活成百科全书的顾问，是客户最先淘汰的人？\n" + "字" * 140
             + "\n【28-56秒｜回顾+引入】\n这集把答案拆成三个判定刻度。你是第几年看破的？\n")
    issues = hook_position_issues(shell, "把自己活成百科全书的顾问，是客户最先淘汰的人。")
    assert any("钩子问壳" in i for i in issues)
    assert not any("30秒无答案锚" in i for i in issues)
    plain = ("【0-28秒｜钩子】\n把自己活成百科全书的顾问，是客户最先淘汰的人。\n" + "字" * 140
             + "\n【28-56秒｜回顾+引入】\n这集把答案拆成三个判定刻度。你是第几年看破的？\n")
    issues2 = hook_position_issues(plain, "把自己活成百科全书的顾问，是客户最先淘汰的人。")
    assert not any(("钩子问壳" in i or "钩子首句非疑问式" in i) for i in issues2)
    assert not any("30秒无答案锚" in i for i in issues2)


def test_hook_answer_anchor_missing_flagged():
    t = ("【0-28秒｜钩子】\n把自己活成百科全书的顾问，是客户最先淘汰的人，为什么？\n" + "字" * 140
         + "\n【28-56秒｜回顾+引入】\n上集我们问了个问题。方向有了。\n")
    issues = hook_position_issues(t, "把自己活成百科全书的顾问，是客户最先淘汰的人。")
    assert any("30秒无答案锚" in i for i in issues)
    assert not any("钩子问壳" in i or "钩子首句非疑问式" in i for i in issues)


def test_hook_question_form_with_anchor_clean():
    t = ("【0-28秒｜钩子】\n把自己活成百科全书的顾问，为什么是客户最先淘汰的人？\n"
         "这集把答案拆成三个判定刻度。\n" + "字" * 120
         + "\n【28-56秒｜回顾+引入】\n方向有了，你是第几年看破的？\n")
    assert hook_position_issues(t, "把自己活成百科全书的顾问，是客户最先淘汰的人。") == []
