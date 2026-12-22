# -*- coding: utf-8 -*-
"""1125 v3 导演改造 B/C/D 共用尺 + ② 立意的「戏」(节拍/转折/站位/选角核对).

审计实锤 (高效能 ep3 A3 地铁弧): 立意层只有一句「本弧讲什么」+ 隐喻 → 没人决定
转折在哪一句、谁看得见谁; 口播「几个孩子吵闹」被绑了「柯维儿子」(棒球衣卡),
故事里的父亲没有卡全程不出现。"""
import sys

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.services.anim_pipeline.v3_pipeline import arcs as v3arcs
from app.services.anim_pipeline.v3_pipeline import beats as B


# 高效能 ep3 A3 地铁弧真口播 (行号重排为 1..6, 空行夹在中间)
def _lines():
    txt = {1: "先看第一步，识别刺激源。",
           3: "书里讲了个事，柯维在纽约地铁，几个孩子吵闹，他怒气冲天。",
           5: "后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。",
           7: "这就是刺激源——你以为是孩子吵，其实是你不知道的背景。",
           9: "书里提出，刺激与回应之间存在一段距离。",
           11: "成长和幸福的关键，就在于我们如何利用这段距离。"}
    return [{"no": n, "mode": "comm" if n in txt else "unknown", "text": txt.get(n, "")}
            for n in range(1, 12)]


_CASE = {"arc_id": "A1", "type": "narr", "no_start": 1, "no_end": 11,
         "cast": ["史蒂芬·柯维", "柯维儿子"],
         "beats": {"1": "讲解", "3": "刺激", "5": "转折", "7": "落点",
                   "9": "概念", "11": "概念"},
         "turn_no": 5, "geography": "柯维坐画左靠窗；孩子们在过道里；父亲坐柯维身旁",
         "audience_first": "先看见父亲的状态, 再听到母亲刚去世"}


# ── 共用尺 (beats.py) ────────────────────────────────────────────

def test_norm_beats_only_valid_lines_and_enum():
    out = B.norm_beats({1: "讲解", 3: "刺激源来了", 5: "转折点", 7: "落点",
                        9: "概念", 11: "概念", 2: "转折", 99: "转折"},
                       {1, 3, 5, 7, 9, 11})
    assert out == {1: "讲解", 3: "刺激", 5: "转折", 7: "落点", 9: "概念", 11: "概念"}
    assert B.norm_beats(None, {1}) == {} and B.norm_beats([1, 2], {1}) == {}
    # 节拍值不在枚举 → 该行丢 (宁缺勿滥), 其余保留
    assert B.norm_beats({1: "高潮", 3: "反应"}, {1, 3}) == {3: "反应"}


def test_norm_beats_single_turn_keeps_earliest():
    out = B.norm_beats({3: "转折", 5: "转折"}, {3, 5})
    assert out == {3: "转折", 5: "反应"}


def test_norm_turn_promotes_trusted_line():
    bt = {1: "铺垫", 3: "反应"}
    assert B.norm_turn(3, bt) == 3 and bt[3] == "转折"      # 信 turn_no, 升为转折
    bt2 = {1: "转折", 3: "反应"}
    assert B.norm_turn(3, bt2) is None                      # 已有转折, 不认第二个
    assert B.norm_turn(None, {}) is None and B.norm_turn("x", {}) is None
    assert B.norm_turn(99, {1: "转折"}) is None             # 不在本弧有效行


def test_shot_beat_takes_most_dramatic():
    assert B.shot_beat([1, 3], _CASE) == "刺激"             # s6 型: 讲解+刺激 → 刺激镜
    assert B.shot_beat([5], _CASE) == "转折"
    assert B.shot_beat([9, 11], _CASE) == "概念"
    assert B.shot_beat([1], {"beats": {}}) == ""            # 非案例弧
    assert B.is_case_arc(_CASE) and not B.is_case_arc({"beats": {}})
    assert not B.is_case_arc(None) and not B.is_case_arc({})


def test_mental_hits_real_ep3_wording():
    """心理词/结果词出口闸: 命中 = 没翻成可见动作; 可见动作不误伤。"""
    assert B.mental_hits("柯维怒气冲天，瞬间从愤怒转为同情") == ["怒气", "愤怒", "同情"]
    assert B.mental_hits("他愣住了，显得很自卑") == ["愣住", "自卑"]
    assert B.mental_hits("她惊讶地意识到自己错了") == ["惊讶", "意识到"]
    # 可见表演 (规则要的写法) 零命中
    for ok in ("搭在膝上的手收紧，下颌绷住", "眉头微蹙，嘴角上扬", "目光从窗外收回，肩膀落下",
               "怒视着前方，眼眶湿润", "深吸一口气，手指松开"):
        assert B.mental_hits(ok) == [], ok
    assert B.mental_hits("") == []


def test_remap_beats_on_split():
    """③ 拆行后行号漂移: 前方拆行整体平移; 拆转折行 → 前半降铺垫, 转折落后半。"""
    a = dict(_CASE, beats=dict(_CASE["beats"]), turn_no=5)
    B.remap_beats_on_split(a, {3: ("x", "y")})              # 转折行之前拆一行
    assert a["beats"] == {"1": "讲解", "3": "刺激", "4": "刺激", "6": "转折",
                          "8": "落点", "10": "概念", "12": "概念"}
    assert a["turn_no"] == 6
    b = dict(_CASE, beats=dict(_CASE["beats"]), turn_no=5)
    B.remap_beats_on_split(b, {5: ("后来他才知道，", "孩子们的母亲刚去世。")})
    assert b["beats"]["5"] == "铺垫" and b["beats"]["6"] == "转折" and b["turn_no"] == 6
    c = dict(_CASE, beats=dict(_CASE["beats"]), turn_no=5)
    B.remap_beats_on_split(c, {9: ("x", "y")})              # 转折行之后拆: 转折不动
    assert c["turn_no"] == 5 and c["beats"]["5"] == "转折"
    assert c["beats"]["9"] == "概念" and c["beats"]["10"] == "概念"   # 拆出的两半同承
    assert c["beats"]["12"] == "概念"                         # 其后的行后移一位 (11→12)
    d = {"beats": {}, "turn_no": None}
    B.remap_beats_on_split(d, {3: ("x", "y")})              # 非案例弧零扰动
    assert d == {"beats": {}, "turn_no": None}


def test_drama_cols_same_three_columns():
    line_of = {ln["no"]: ln for ln in _lines()}
    beat, turn, geo = B.drama_cols([3], _CASE, line_of)
    assert beat == "刺激" and turn.startswith("L5 后来他才知道，孩子们的母亲刚去世") \
        and turn.endswith("转为同情。")
    assert geo.startswith("柯维坐画左靠窗")
    assert B.drama_cols([3], {"beats": {}}, line_of) == ("", "", "")
    # 无转折的案例弧: 转折列留空, 节拍/站位照给
    n = dict(_CASE, turn_no=None, beats={k: ("反应" if v == "转折" else v)
                                         for k, v in _CASE["beats"].items()})
    assert B.drama_cols([5], n, line_of)[0] == "反应" and B.drama_cols([5], n, line_of)[1] == ""


# ── ② 选角核对 (确定性) ──────────────────────────────────────────

def test_name_mentioned_forms():
    t = "书里讲了个事，柯维在纽约地铁，一位教授走过来"
    assert v3arcs.name_mentioned("史蒂芬·柯维", t)            # 名/姓段命中
    assert v3arcs.name_mentioned("柯维", t)                  # 全名命中
    assert v3arcs.name_mentioned("大学教授", t)              # 角色卡名尾「教授」
    assert not v3arcs.name_mentioned("柯维儿子", t)
    assert not v3arcs.name_mentioned("桑德拉", t)
    assert not v3arcs.name_mentioned("", t) and not v3arcs.name_mentioned("柯维", "")


def test_cast_mismatch_ep3_real_case():
    text_of = {ln["no"]: ln["text"] for ln in _lines()}
    assert v3arcs.cast_mismatch(_CASE, text_of) == ["柯维儿子"]   # 口播「几个孩子」≠ 棒球衣儿子卡
    # 替身卡 (口播的「你」) 与 老谭 豁免; 钩子/行动召/品牌位不核
    assert v3arcs.cast_mismatch(dict(_CASE, cast=["观众替身·男"]), text_of) == []
    assert v3arcs.cast_mismatch(dict(_CASE, type="persona", cast=["老谭"]), text_of) == []
    assert v3arcs.cast_mismatch(dict(_CASE, type="cta", cast=["柯维儿子"]), text_of) == []


def _skeleton():
    return v3arcs.build_skeleton(v3arcs.merge_narr_modules(v3arcs.modules_of(_lines())))


def _svc(responses, calls):
    """假 LLM: responses 依次出; calls 记 (tag, body)。"""
    class _LLM:
        def chat(self, sys_p, body, **kw):
            calls.append((kw.get("tag"), sys_p, body))
            return responses[min(len(calls) - 1, len(responses) - 1)]

    class _Svc:
        @staticmethod
        def get_llm_service():
            return _LLM()

        @staticmethod
        def _parse_json(raw):
            import json
            return json.loads(raw)
    return _Svc


_CARDS = {"史蒂芬·柯维": "银灰短发", "柯维儿子": "条纹衫", "观众替身·男": "灰西装"}
_R1 = ('{"arcs":[{"arc_id":"A1","narrative":"柯维地铁见闻","world":"行驶中的地铁车厢",'
       '"metaphor":"刺激源=看不见的背景","cast":["史蒂芬·柯维","柯维儿子"],'
       '"beats":{"1":"讲解","3":"刺激","5":"转折","7":"落点","9":"概念","11":"概念","99":"概念"},'
       '"turn_no":5,"geography":"柯维坐画左靠窗；孩子们在过道里",'
       '"audience_first":"先看见父亲的状态","cast_wanted":["地铁上的父亲","柯维"]}],"hints":[]}')
_R2 = ('{"arcs":[{"arc_id":"A1","cast":["史蒂芬·柯维"],'
       '"cast_wanted":["地铁上的父亲","孩子们"]}]}')


def test_llm_fill_case_arc_fields_and_cast_refill(monkeypatch):
    """案例弧四样落盘 + 选角不符补投一次修好 (EP3 A3 实锤形)。"""
    monkeypatch.setattr(v3arcs, "_card_catalog", lambda bt: dict(_CARDS))
    calls: list = []
    monkeypatch.setitem(sys.modules, "app.services.llm_service", _svc([_R1, _R2], calls))
    sk = _skeleton()
    assert sk[0]["type"] == "narr" and sk[0]["beats"] == {}     # 骨架默认空
    out, hints = v3arcs._llm_fill(sk, _lines(), "测试书", 3)
    a = out["A1"]
    assert a["beats"] == {"1": "讲解", "3": "刺激", "5": "转折", "7": "落点",
                          "9": "概念", "11": "概念"}             # 弧外行号 99 剔除
    assert a["turn_no"] == 5
    assert a["geography"] == "柯维坐画左靠窗；孩子们在过道里"
    assert a["audience_first"] == "先看见父亲的状态"
    assert a["cast"] == ["史蒂芬·柯维"]                           # 补投后改对
    assert a["cast_wanted"] == ["地铁上的父亲", "孩子们"]
    # 补投: 同一提示词 + 反馈块点名未选对的卡
    assert len(calls) == 2 and calls[1][0] == "v3_arcs"
    assert "选角与口播不符" in calls[1][2] and "柯维儿子 (本弧口播未点名)" in calls[1][2]
    assert not any("选角与口播不符" in h for h in hints)         # 修好就不留红字
    assert any("建议建卡: 地铁上的父亲、孩子们" in h for h in hints)
    # 首投正文: 叙事弧附全弧逐行口播 (旧版只喂摘录前 140 字 = 标不了节拍)
    body = calls[0][2]
    assert "    L3|书里讲了个事，柯维在纽约地铁" in body
    assert "    L11|成长和幸福的关键" in body and "    L2|" not in body   # 空行不喂


def test_llm_fill_cast_still_mismatched_keeps_for_human(monkeypatch):
    """补投仍不符: 不替人删卡, 留 hint 给人闸 (人闸语义)。"""
    monkeypatch.setattr(v3arcs, "_card_catalog", lambda bt: dict(_CARDS))
    calls: list = []
    monkeypatch.setitem(sys.modules, "app.services.llm_service", _svc([_R1], calls))
    out, hints = v3arcs._llm_fill(_skeleton(), _lines(), "测试书", 3)
    assert out["A1"]["cast"] == ["史蒂芬·柯维", "柯维儿子"]
    assert len(calls) == 2
    assert any("A1 选角与口播不符: 柯维儿子 (本弧口播未点名)" in h for h in hints)


def test_llm_fill_refill_failure_keeps_first_version(monkeypatch):
    monkeypatch.setattr(v3arcs, "_card_catalog", lambda bt: dict(_CARDS))

    class _LLM:
        n = 0

        def chat(self, sys_p, body, **kw):
            _LLM.n += 1
            if _LLM.n > 1:
                raise RuntimeError("llm down")
            return _R1

    class _Svc:
        @staticmethod
        def get_llm_service():
            return _LLM()

        @staticmethod
        def _parse_json(raw):
            import json
            return json.loads(raw)
    monkeypatch.setitem(sys.modules, "app.services.llm_service", _Svc())
    out, hints = v3arcs._llm_fill(_skeleton(), _lines(), "测试书", 3)
    assert out["A1"]["cast"] == ["史蒂芬·柯维", "柯维儿子"]      # 首版保持, 不炸
    assert any("选角与口播不符" in h for h in hints)


def test_llm_fill_non_case_arc_and_no_cast_no_refill(monkeypatch):
    """非案例弧 (beats 空) 四样为空; cast 全被点名 → 零补投; 非叙事弧不收节拍。"""
    monkeypatch.setattr(v3arcs, "_card_catalog", lambda bt: dict(_CARDS))
    calls: list = []
    r = ('{"arcs":[{"arc_id":"A1","narrative":"n","world":"w","metaphor":"m",'
         '"cast":["史蒂芬·柯维"],"beats":{},"turn_no":null,"cast_wanted":[]}],"hints":[]}')
    monkeypatch.setitem(sys.modules, "app.services.llm_service", _svc([r], calls))
    out, hints = v3arcs._llm_fill(_skeleton(), _lines(), "测试书", 3)
    a = out["A1"]
    assert a["beats"] == {} and a["turn_no"] is None
    assert a["geography"] == "" and a["audience_first"] == "" and a["cast_wanted"] == []
    assert len(calls) == 1 and not any("不符" in h or "建卡" in h for h in hints)


def test_cast_wanted_drops_names_covered_by_cards():
    assert v3arcs._norm_cast_wanted(
        ["地铁上的父亲", "柯维", "史蒂芬·柯维", "孩子们", "", "x", "工人", "路人", "路人乙"],
        _CARDS) == ["地铁上的父亲", "孩子们", "工人", "路人"]   # ≤4, 去空/单字/已有卡
    assert v3arcs._norm_cast_wanted("父亲", _CARDS) == []     # 非 list 容错
    assert v3arcs._norm_cast_wanted(None, _CARDS) == []


def test_prompts_carry_case_arc_and_cast_rules():
    """提示词层 (减量): ② 有案例弧判读 + 选角点名律。"""
    assert "案例弧" in v3arcs._SYS and "turn_no" in v3arcs._SYS
    assert "选角必须被本弧口播点名" in v3arcs._SYS
    for b in B.BEATS:
        assert b in v3arcs._SYS


# ── 废镜闸 / 相邻镜雷同闸 (1125 用户看片判词: 什么都不动、只有衣服在动的镜 = 废镜) ──

def test_dead_shot_rule_catches_real_ep4_event_slots():
    """ep4 首版事件槽原话: 只有衣服动 / 一切静止 / 只写运镜 / 看梯不爬 / 眼神 / 细微变化。"""
    dead = [
        "男子静立于黄线之后，邮差包带随呼吸轻晃，开衫衣角被隧道涌来的风轻轻掀动，"
        "头部微仰，目光沿轨道投向远处停稳的列车",                               # s9 只有衣服动
        "跑步机与木质标尺静立画面中央，冷白顶灯在标尺表面投下固定的淡影，"
        "落地镜映出空无一人的器械区，一切静止",                                 # s27 一切静止
        "镜头缓缓推向跑步机与标尺，成排器械与落地镜在纵深里层层后退",           # s28 只写运镜
        "替身双手扶住木梯横档，仰头望向墙顶，喉结微动，扶梯的手指收紧。",       # s40 看梯不爬
        "目光从熄屏手机上抬起，眼睫抬得慢了半拍，望向车窗外",                   # 眼神 (手机不是手)
        "总裁扶树皮的手稳住身体，握绳的手收紧，目光从脚下枝干移向整片绿海。",   # s36 细微变化
        "立在栏杆旁远眺，冲锋衣帽檐被山风掀动，目光沿层叠山脊推向远方",         # 眼神「推」
        "王石立于围挡内侧，身体正对工地，随后缓缓抬头望向横跨画面上部的塔吊吊臂",  # 「横跨」不是动作
    ]
    for m in dead:
        assert B.dead_shot_issue(m), m
    assert B.dead_shot_issue("") and B.dead_shot_issue(None)


def test_dead_shot_rule_passes_visible_actions():
    live = [
        "总裁握刀的手举至肩高，叉腰的左手收紧，下颌绷住",          # 举
        "老谭站在窗边背对书桌，抬手把空白笔记本合上拿在手里",       # 抬手 / 合上
        "转过身，一只手搭在椅背上，另一手朝画面侧方自然递出",       # 句中「画面」不是运镜句
        "他抬手压了一下衬衫下摆",                                   # 风句之外的主动动作
        "一只手从膝上抬起悬在半空",                                 # 手部「抬起」
        "传送带缓缓向前送动，前景三只机械臂依次下探对准包裹",       # 空镜的物件事件
        "车厢顶灯熄灭又亮起",
    ]
    for m in live:
        assert B.dead_shot_issue(m) is None, m
    assert "看得见的动作" in B.DEAD_SHOT_MSG            # 报病也给药


def test_adjacent_dup_rule():
    msg = B.adjacent_dup_issue("替身双手扶住木梯横档，仰头望向墙顶",
                               "双手扶住梯框，仰头望向墙顶，肩线绷紧")
    assert msg and "仰头望向墙顶" in msg                  # s40/s41
    assert "静立于黄线之后" in B.adjacent_dup_issue(
        "男子静立于黄线之后", "男子背对画面静立于黄线之后")   # s9/s10
    # 相同的只是名词 / 角色卡名, 动作不同 → 不算雷同
    assert B.adjacent_dup_issue("总裁握刀的手垂在身侧", "总裁握刀的手举至肩高") is None
    assert B.adjacent_dup_issue("翻开空白笔记本", "合上空白笔记本") is None
    assert B.adjacent_dup_issue("观众替身·男推开门", "观众替身·男转过身",
                                ["观众替身·男"]) is None
    assert B.adjacent_dup_issue("", "转身") is None
    # 1125 补漏 (ep4 s9/s10 重掷后实锤): 动作短语重叠也是雷同 — 眼神/站姿词表一个不沾
    msg2 = B.adjacent_dup_issue("他双脚并立在黄线后，随后抬脚向前迈出半步又停住",
                                "替身从安全区边缘抬脚向前迈出半步，鞋尖压近黄线")
    assert msg2 and "抬脚向前迈出半步" in msg2
    # 名词短语重叠不算 (上面「总裁握刀的手」一组仍放行), 整个动作重叠才算
    assert B.adjacent_dup_issue("他伸手推开公司大门", "他伸手推开公司大门") is not None


def test_dead_shot_rule_body_open_is_not_an_action():
    """「双肩打开」= 坐直, 不是「打开门」(ep4 s8 重做版事件槽实锤)。"""
    assert B.dead_shot_issue("他身体从前倾缓缓坐直，双肩向后打开，头随着坐直的动作抬正")
    assert B.dead_shot_issue("他伸手打开车门，迈步走上站台") is None
    assert B.dead_shot_issue("老谭伸手推开门") is None


def test_dead_shot_person_in_frame_needs_the_person_to_act():
    """1125 补漏 (ep4 s9 重出后抽看实锤): 人物在画的镜, ④ 写「列车车头灯亮起…缓缓减速
    停稳」过了废镜闸 — 画面主角替身照样站着不动。闸此前分不清「人物在画」与「空镜」。"""
    man = ["观众替身·男"]
    train = "隧道深处列车车头灯亮起，车身在信号灯前缓缓减速停稳"
    assert B.dead_shot_issue(train) is None                       # 旧口径: 有动作就算过
    assert B.dead_shot_issue(train, man) == B.PERSON_SUBJECT_MSG  # 人物在画: 物件事件不算
    assert "以画面里的人为主语" in B.PERSON_SUBJECT_MSG            # 报病也给药
    assert B.dead_shot_issue("替身从安全区边缘抬脚向前迈出半步", man) is None
    assert B.dead_shot_issue("他抬手推开站台护栏的门", man) is None
    # 中文事件槽常省主语: 身体部位 / 姿态词做主语也是「这个人」(ep4 盘上 8 镜实弹, 首版误伤)
    for zero_subject in ("转过身正对前方，双手撑住身后桌沿，身体前倾",
                         "垂在身侧的手臂向上抬起，手伸向墙顶边沿，身体随之前倾",
                         "侧身转向镜头方向，抬起一只手伸出三根手指停在胸前",
                         "身体前倾、膝盖微屈，双手伸向鞋面后停在鞋带上"):
        assert B.dead_shot_issue(zero_subject, man) is None, zero_subject
    # 卡名原词不在事件槽, 名段在也算 (石油公司总裁 → 总裁)
    boss = B.dead_shot_issue("总裁在树干分叉处双臂用力攀上更高一层枝干，随即直起身",
                             ["石油公司总裁"])
    assert boss is None
    # 「人物在画」只认卡名原词出现在画面句里
    kf = "地铁站台全景，画面近端是观众替身·男的完整全身背影"
    assert B.person_subjects(kf, ["观众替身·男", "史蒂芬·柯维"]) == ["观众替身·男"]
    assert B.person_subjects("传送带上的机械臂抓起纸箱", man) == []
    assert B.person_subjects(None, man) == []


def test_offscreen_person_rule():
    """1223 空镜添人闸 (ep6 s37 实锤: 画面句无人, 掷后 motion 写「他拿起滴管」
    — 废镜闸只查「有没有动作」漏网, 视频冒路人)。"""
    # 空镜 (画面句无人体词) + motion 添人 → 拦, 且报病给药
    kf = "全景玻璃鱼缸置于明亮房间一角，一条鱼在水中游动，滴管与营养液瓶整齐摆放在鱼缸旁。"
    assert B.offscreen_person_issue("他拿起滴管探入鱼缸水面，随后直起身", kf) \
        == B.EMPTY_SHOT_PERSON_MSG
    assert "冒出路人" in B.EMPTY_SHOT_PERSON_MSG
    # 空镜 + 纯物件事件 → 放行
    assert B.offscreen_person_issue("一滴营养液从滴管尖端坠落，淡绿在水中晕开", kf) is None
    # 画面句有人 (含局部: 画外伸入的一只手/人物只露一截手腕) → 不拦 (忠实于画面)
    kf_hand = "大厅中央一台黄铜存款机，摇柄正被一只从画面外伸入的手缓缓摇动，人物只露一截手腕"
    assert B.offscreen_person_issue("一只手腕从画面外探入，缓缓摇动摇柄", kf_hand) is None
    # 物件部件不误伤: 椅脚 / 机械臂 / 手机 先挖掉再判
    kf_chair = "空旷会议室一角，一把椅子刚被挪动，地面拖出两道弧线"
    assert B.offscreen_person_issue("椅脚擦着地面拖出最后一段弧线", kf_chair) is None
    kf_belt = "传送带向前送动，包裹整齐排列"
    assert B.offscreen_person_issue("前景机械臂依次下探对准包裹", kf_belt) is None
    assert B.offscreen_person_issue("手机屏幕亮起，光照亮桌面", kf_belt) is None
    # 卡名常无人体词 (柯维/老谭): cast 原词上桌 = 画面有人; cast 缺失则仍拦
    kf_named = "全景地铁车厢，柯维坐在车门边的座位上"
    assert B.entity_ground_warnings("他攥紧拳砸在扶手上", kf_named, ["史蒂芬·柯维"]) == []
    assert B.offscreen_person_issue("他攥紧拳砸在扶手上", kf_named, ["史蒂芬·柯维"]) is None
    assert B.offscreen_person_issue("他攥紧拳砸在扶手上", kf_named) \
        == B.EMPTY_SHOT_PERSON_MSG


def test_entity_ground_warnings():
    """1223 实体同构 (警告级, 预研拍板): motion 实体 ⊆ 画面句实体 — 物件添类盲区。"""
    kf_office = "大场景俯瞰深夜办公室，整层楼只亮着长桌一端的三盏台灯，观众替身·男坐在台灯下"
    # ep6 s1 稿纸实锤: 画面句没有稿纸, motion 凭空推一叠 → 报 (实体闸独有捕获)
    w = B.entity_ground_warnings("他双手把一叠改过的稿纸用力推向桌子对面", kf_office)
    assert w and "稿纸" in w[0] and "警告级" in w[0]
    # 实体上桌 → 不报 (1222 实拍收敛路径: ③ 把实体写进画面句即合法)
    kf2 = kf_office + "，他双手把一叠稿纸按在桌上"
    assert B.entity_ground_warnings("他双手把一叠稿纸用力推向桌子对面", kf2) == []
    # 衍生微实体豁免 (水珠/影子/缝隙 — 画面实体的自然视觉后果)
    assert B.entity_ground_warnings("杯壁的水珠缓缓滑下，积成一道水痕", "桌上立着一只杯子") == []
    # 材质属性词豁免 (胶木手柄: 手柄实体已在画面, 胶木是它的材质; 向下扳=方位介词+动词)
    assert B.entity_ground_warnings("他握住方向杆的胶木手柄向下扳", "他右手握住方向杆的手柄") == []
    # 人称泛称: 画面有人 = 指代画面人 (少年=柯维儿子 措辞漂移不报)
    assert B.entity_ground_warnings("少年拎着手套走到网前",
                                    "柯维儿子拎着棒球手套站在投球练习网前的场边") == []
    # 干净句不报 (ep1-6 实测残渣类: 动词/副词/拟声/量词/跨词切片)
    assert B.entity_ground_warnings(
        "史蒂芬·柯维静立于巨岩旁，右手缓缓抬起轻触书脊，随后垂手站稳",
        "开阔山地岩石台地，一本深色布面精装书直立在巨岩上，书脊厚重朝外，史蒂芬·柯维站在岩台旁") == []
    assert B.entity_ground_warnings(
        "长板一端被大砝码压得低垂触地，另一端高高翘起，板身在微风中轻轻颤动后停稳",
        "山坡草地上的木质跷跷板，长板架在石砌支点上，两端各悬一只铸铁砝码") == []
    # 空镜场景上下文微添 (轨道) → 报 (预研实测的 1.1% 硬误伤, 警告级噪音可忍)
    assert B.entity_ground_warnings(
        "他背对轨道转身，抬起双手按住胸口",
        "观众替身·男站在老式火车站台黄色安全线内侧") != []


def test_back_close_rule():
    """背影近景闸 (ep4 s11 实锤: 近景+背对+外观锚要脸 = 同角色画成两个, 跨 6 个进程
    26 张仅 2 张单人; 同弧背影全景 s9 张张单人)。只认画面句: 背影词 + 句首近景档。"""
    s11 = "近景，地铁站台黄线之后，观众替身·男背对轨道而立，黑色短碎发微分，椭圆脸转向站台尽头"
    assert B.back_close_issue(s11)
    assert "中景或全景" in B.BACK_CLOSE_MSG                  # 报病也给药
    assert B.back_close_issue("特写：老谭的背影停在脚印旁，冲锋衣下摆被风掀起")
    assert B.back_close_issue(" 中近景，观众替身·男的背影立在黄线之后")
    # 背影中景/全景 → 放行 (ep4 s9 实弹)
    assert B.back_close_issue("地铁站台全景，画面近端是观众替身·男的完整全身背影") is None
    assert B.back_close_issue("中景，观众替身·男背对画面望向窗外") is None
    # 近景但不是背影 (侧脸/露脸) → 放行
    assert B.back_close_issue("近景偏侧，观众替身·男靠在工位椅背上，眉心微蹙") is None
    assert B.back_close_issue("") is None and B.back_close_issue(None) is None


def test_uncarded_person_rule():
    """1125 ep5 首批审图实锤: 画面句里的人不是卡名原词 → 没有外观锚。「闺蜜站在她右侧」
    (该弧选角=桑德拉+观众替身·女) → 生图照桑德拉复制, s21 一张四个桑德拉。
    判据 = 本弧有绑了却没用上的卡 + 句中出现卡名以外的人物指代 (两个条件同时成立)。"""
    cast = ["桑德拉", "观众替身·女"]
    hit = B.uncarded_person_issue("中景双人，桑德拉站在装置中央，闺蜜站在她右侧，闺蜜右手递出邀请函", cast)
    assert hit and "「闺蜜」" in hit and "观众替身·女" in hit and "卡名原词" in hit   # 报病也给药
    hit2 = B.uncarded_person_issue("近景正面，桑德拉面对装置第三象限，模糊人影与闪烁灯光在隔间内晃动", cast)
    assert hit2 and "「人影」" in hit2
    hit3 = B.uncarded_person_issue(
        "侧面中景，观众替身·男坐在圆桌旁，对面一名商店老板端着咖啡杯", ["观众替身·男", "观众替身·女"])
    assert hit3 and "观众替身·女" in hit3
    # 两张卡都用上了 → 句里没有别的人, 放行
    ok = ("中景双人，观众替身·女站在桑德拉右侧，观众替身·女右手递出社区主席邀请函，"
          "桑德拉右手抬起做推辞姿态")
    assert B.uncarded_person_issue(ok, cast) is None
    # 有闲置卡但句里没有别的人 (单人近景) → 放行
    assert B.uncarded_person_issue("近景侧面，桑德拉接过社区主席邀请函，右手捏着邀请函边缘", cast) is None
    # 没有可用的卡就不拦: 匿名人物 (ep3 地铁案例「吵闹的孩子」, 案例弧规则 C1 还要求它入画)
    # 归 ② 选角决定, 这里不越权
    for anon in ("过道另一头几个孩子在座椅间追逐",
                 "一名穿浅蓝衬衫的上班族站在茶水台前",
                 "穿灰色工装的人物前臂从画面右侧伸入"):
        assert B.uncarded_person_issue(anon, []) is None, anon
    # 卡都在句里 + 匿名群像 (ep3 实弹: 柯维在画, 其他乘客是背景) → 没有闲置卡, 放行
    assert B.uncarded_person_issue(
        "全景地铁车厢：史蒂芬·柯维坐在地铁座椅上，其他乘客只是背景轮廓", ["史蒂芬·柯维"]) is None
    assert B.uncarded_person_issue("传送带上的机械臂抓起一只纸箱，灯光亮起", cast) is None
    assert B.uncarded_person_issue("", cast) is None and B.uncarded_person_issue(None, cast) is None


def test_reflection_rule():
    """1125 ep4/ep5 审图实锤: 「玻璃上映出半张脸」→ 半透明人影; 「隔板倒影」→ 第二个桑德拉。"""
    for bad in ("玻璃上隐约映出他紧绷的半张脸，窗台上放着一盆绿植",
                "装置透明隔板反射出她面部无眼镜的侧脸轮廓",
                "两人身影在装置透明隔板上形成重叠倒影"):
        assert B.reflection_issue(bad), bad
    assert "倒影" in B.reflection_issue("两人身影在隔板上形成重叠倒影")
    # 卡名 + 的镜像: 卡名换人物标记后算 (cast 传入才认)
    assert B.reflection_issue("桑德拉的镜像出现在镜面中", ["桑德拉"])
    # 光影 / 物件的映照不算 (test_v3_shots_fixtext 实弹: 「桌面反光里映出波形轮廓」曾被误伤)
    for ok in ("暖黄侧光打在纸面上，桌面反射柔光", "灯光映在桌面，背景是虚化的商场绿植",
               "金属框架在地面投下几何光影", "前景桌面反光里映出波形轮廓",
               "背景磨砂玻璃隔断透出冷白灯光", "湖面上是山峦的倒影", "白板反射冷光"):
        assert B.reflection_issue(ok) is None, ok
    assert B.reflection_issue("", ["桑德拉"]) is None and B.reflection_issue(None) is None
