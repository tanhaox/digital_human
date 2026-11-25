# -*- coding: utf-8 -*-
"""1125 v3 导演改造 C: ③ 分镜对案例弧按节拍写画面句.

实锤 (高效能 ep3 A3): 画面句是给每段口播配一张图 — 口播讲「怒气冲天」画面句写
「嘴角沉稳微笑收敛」, 刺激源 (吵闹的孩子) 不在画里, 转折行 (母亲刚去世) 那镜
与前后无别。案例弧镜多三列 (本镜节拍|转折行|站位) + 案例弧规则 + 心理词出口闸;
非案例弧/存量: 提示词字节与行为不变。"""
import sys

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.services.anim_pipeline.v3_pipeline import beats as B
from app.services.anim_pipeline.v3_pipeline import redo as v3redo
from app.services.anim_pipeline.v3_pipeline import shots as v3shots

_TXT = {1: "先看第一步，识别刺激源。",
        3: "书里讲了个事，柯维在纽约地铁，几个孩子吵闹，他怒气冲天。",
        5: "后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。",
        7: "这就是刺激源——你以为是孩子吵，其实是你不知道的背景。",
        9: "书里提出，刺激与回应之间存在一段距离。",
        11: "成长和幸福的关键，就在于我们如何利用这段距离。"}
_GEO = "柯维坐画左靠窗；孩子们在过道里；父亲坐柯维身旁靠过道一侧"


def _lines():
    return [{"no": n, "mode": "comm" if n in _TXT else "unknown", "text": _TXT.get(n, "")}
            for n in range(1, 12)]


def _arc(case=True, **kw):
    a = {"arc_id": "A1", "type": "narr", "mode": "comm", "no_start": 1, "no_end": 11,
         "world": "行驶中的地铁车厢", "narrative": "柯维地铁见闻：从愤怒到同情的刺激源反转",
         "metaphor": "刺激源=看不见的乘客背景", "cast": ["史蒂芬·柯维"], "vocab": []}
    if case:
        a.update(beats={"1": "讲解", "3": "刺激", "5": "转折", "7": "落点",
                        "9": "概念", "11": "概念"},
                 turn_no=5, geography=_GEO, audience_first="", cast_wanted=[])
    else:
        a.update(beats={}, turn_no=None, geography="", audience_first="", cast_wanted=[])
    a.update(kw)
    return a


def _shot(sid, refs, kf="", est=5.0, arc_id="A1"):
    return {"sid": sid, "arc_id": arc_id, "arc_type": "narr", "line_refs": list(refs),
            "est_s": est, "narration": "".join(_TXT.get(n, "") for n in refs),
            "keyframe_zh": kf, "in_image_text": [], "text_layer": []}


_KF_BAD = ("全景地铁车厢：史蒂芬·柯维坐在地铁座椅上，他怒气冲天地瞪着过道另一头，"
           "其他乘客只是背景轮廓，车窗外隧道灯光流成光带，车厢纵深由近处座椅延伸到"
           "远处车门，前景地铁扶手吊环随晃动轻摆，景深深远。")
_KF_OK = ("全景地铁车厢：安静的车厢里史蒂芬·柯维闭目坐在画左窗侧，深炭灰西装袖口"
          "搭在膝上，过道另一头几个孩子在座椅间追逐，前景地铁扶手吊环随晃动轻摆，"
          "车窗外隧道灯光流成光带，车厢纵深由近处座椅延伸到远处车门，景深深远。")
_KF_BIG_OK = ("大场景地铁车厢俯瞰：车厢辽阔纵深，史蒂芬·柯维坐在画左窗侧闭目，"
              "搭在膝上的手收紧，过道另一头几个孩子在座椅间追逐，头顶地铁扶手吊环"
              "成排轻晃，车窗外隧道灯光流成光带，主体占比小，纵深由近处座椅延伸到"
              "远处车门，景深深远。")


# ── 批提示: 三列 ─────────────────────────────────────────────────

def test_batch_prompt_non_case_arc_bytes_unchanged():
    """非案例弧: 行格式与旧版完全一致 (存量提示词零扰动)。"""
    shots = [_shot("s1", [1, 3], est=7.7)]
    line_of = {ln["no"]: ln for ln in _lines()}
    p = v3shots._batch_prompt(shots, {"A1": _arc(case=False)}, line_of, {}, None)
    assert "本镜节拍" not in p
    assert p.splitlines()[-1] == "s1|行驶中的地铁车厢|刺激源=看不见的乘客背景|柯维地铁见闻：从愤怒到同情的刺激源反转|史蒂芬·柯维||先看第一步，识别刺激源。书里讲了个事，柯维在纽约地铁，几个孩子吵闹，他怒气冲天。|7.7s"


def test_batch_prompt_case_arc_gets_three_columns():
    """案例弧镜: 表头与行尾多 本镜节拍|转折行|站位; 混批非案例镜留空对齐。"""
    line_of = {ln["no"]: ln for ln in _lines()}
    arc_of = {"A1": _arc(), "A2": _arc(case=False, arc_id="A2")}
    shots = [_shot("s1", [1, 3]), _shot("s2", [5]), _shot("s3", [1], arc_id="A2")]
    p = v3shots._batch_prompt(shots, arc_of, line_of, {}, None)
    lines = p.splitlines()
    head = next(ln for ln in lines if ln.startswith("镜号|"))
    assert head.endswith("|口播原文|目标时长|本镜节拍|转折行|站位")
    r1, r2, r3 = [ln for ln in lines if ln[:1] == "s"]
    assert r1.endswith("|5.0s|刺激|L5 后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。|" + _GEO)
    assert r2.endswith("|5.0s|转折|L5 后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。|" + _GEO)
    assert r3.endswith("|||")                      # 非案例镜: 三列留空
    for r in (r1, r2, r3):
        assert r.count("|") == head.count("|")     # 列数对齐


# ── 出口闸 ───────────────────────────────────────────────────────

def test_case_arc_issues_blocks_mental_words_only_in_case_arcs():
    iss = v3shots.case_arc_issues(
        [_shot("s1", [1, 3], _KF_BAD), _shot("s2", [5], _KF_OK)], [_arc()])
    assert "s2" not in iss
    assert "s1" in iss and "心理/结果词" in iss["s1"][0] and "怒气" in iss["s1"][0]
    assert "翻成手/眼/肩/嘴的动作" in iss["s1"][0]
    # 存量/非案例弧: 同一句话零执法
    assert v3shots.case_arc_issues([_shot("s1", [1, 3], _KF_BAD)], [_arc(case=False)]) == {}
    assert v3shots.case_arc_issues([_shot("s1", [1, 3], _KF_BAD)], None) == {}
    assert v3shots.case_arc_issues([_shot("s1", [1, 3], _KF_BAD)], []) == {}
    # 品牌镜豁免 (镜级心理词不查; 弧级「转折镜缺失」照报 — 这里只放了它一个镜)
    brand = [dict(_shot("s1", [1, 3], _KF_BAD), brand_card=True)]
    assert "s1" not in v3shots.case_arc_issues(brand, [_arc()])
    assert v3shots.case_arc_issues(brand + [_shot("s2", [5], _KF_OK)], [_arc()]) == {}


def test_case_arc_issues_flags_missing_turn_shot():
    a = _arc()
    ok = [_shot("s1", [1, 3], _KF_OK), _shot("s2", [5], _KF_OK), _shot("s3", [7, 9, 11], _KF_OK)]
    assert v3shots.case_arc_issues(ok, [a]) == {}
    # 转折行 L5 不在任何镜内 → 弧级提醒 (不拦闸)
    no_turn = [_shot("s1", [1, 3], _KF_OK), _shot("s3", [7, 9, 11], _KF_OK)]
    iss = v3shots.case_arc_issues(no_turn, [a])
    assert list(iss) == [v3shots.ARC_LEVEL_KEY] and "转折行 L5 不在任何镜内" in iss["弧级"][0]
    assert v3shots.has_blocking_issues(iss) is False
    # 转折镜被屏弃 = 同样没有转折镜
    muted = [ok[0], dict(ok[1], audio_muted=True), ok[2]]
    assert "转折行 L5" in v3shots.case_arc_issues(muted, [a])["弧级"][0]
    # 没有转折行的案例弧 / 非案例弧不报
    assert v3shots.case_arc_issues(no_turn, [_arc(turn_no=None)]) == {}
    assert v3shots.case_arc_issues(no_turn, [_arc(case=False)]) == {}


def test_merge_case_issues_dedup_and_arc_level_last():
    base = {"s1": ["s1 旧条目"], "弧级": ["景深配额: 全集 0/2 (需≥1)"]}
    out = v3shots.merge_case_issues(base, [_shot("s1", [1, 3], _KF_BAD)], [_arc()])
    assert out["s1"][0] == "s1 旧条目" and len(out["s1"]) == 2
    assert list(out) == ["s1", "弧级"]                 # 弧级仍排后
    v3shots.merge_case_issues(out, [_shot("s1", [1, 3], _KF_BAD)], [_arc()])
    assert len(out["s1"]) == 2                         # 同文去重
    assert v3shots.merge_case_issues({}, [_shot("s1", [1])], None) == {}


def test_text_layer_issues_plus_case_gate_blocks():
    """页面条目 = 文字层 + 案例弧闸: 心理词是镜级 → 拦闸。"""
    shots = [_shot("s1", [1, 3], _KF_BAD)]
    issues = v3shots.text_layer_issues(shots, "")
    v3shots.merge_case_issues(issues, shots, [_arc()])
    assert v3shots.has_blocking_issues(issues) is True
    assert any("心理/结果词" in t for t in issues["s1"])


# ── 生成时批内自检 ────────────────────────────────────────────────

def _llm(monkeypatch, replies, seen):
    from app.services import llm_service

    def fake_chat(sys_p, prompt, **kw):
        seen.append((sys_p, prompt, kw.get("tag")))
        import json
        kf = replies[min(len(seen) - 1, len(replies) - 1)]
        return json.dumps({"shots": [{"sid": "s1", "keyframe_zh": kf}]}, ensure_ascii=False)
    monkeypatch.setattr(llm_service.get_llm_service().__class__, "chat",
                        staticmethod(fake_chat), raising=False)


def test_llm_fill_retries_once_on_mental_words(monkeypatch):
    """案例弧批: 首投带心理词 → 带反馈重投一次, 干净版胜出; 规则与三列进提示。"""
    seen: list = []
    _llm(monkeypatch, [_KF_BAD, _KF_BIG_OK], seen)       # _KF_BAD 带「全景」= 配额达标, 只因心理词重投
    shots = [_shot("s1", [1, 3])]
    n = v3shots._llm_fill(shots, [_arc()], {ln["no"]: ln for ln in _lines()}, None, None)
    assert n == 1 and shots[0]["keyframe_zh"] == _KF_BIG_OK
    assert len(seen) == 2
    sys_p, prompt, tag = seen[0]
    assert tag == "v3_shots" and "案例弧规则" in sys_p and "刺激源入画" in sys_p
    assert "|本镜节拍|转折行|站位" in prompt and prompt.splitlines()[-1].endswith("|" + _GEO)
    assert "含心理/结果词" in seen[1][1] and "怒气" in seen[1][1]


def test_llm_fill_non_case_arc_no_case_rules(monkeypatch):
    """非案例弧批: 不追加案例弧规则、提示词无三列、心理词不触发重投。"""
    seen: list = []
    _llm(monkeypatch, [_KF_BAD], seen)
    v3shots._llm_fill([_shot("s1", [1, 3])], [_arc(case=False)],
                      {ln["no"]: ln for ln in _lines()}, None, None)
    assert len(seen) == 1
    assert "案例弧规则" not in seen[0][0] and "本镜节拍" not in seen[0][1]


# ── 一键修同尺 ───────────────────────────────────────────────────

def test_fix_shot_text_carries_drama_columns_and_gate(monkeypatch):
    monkeypatch.setattr(v3shots, "text_layer_issues", lambda sh, book_title="": {})
    monkeypatch.setattr(v3shots, "cast_gate_issues", lambda *a, **k: {})
    doc = {"book_title": "测试书", "v3": {"lines": _lines(), "arcs": [_arc()],
                                          "shots": [_shot("s1", [5], _KF_BAD)]}}
    seen: list = []
    _llm(monkeypatch, [_KF_OK], seen)
    r = v3shots.fix_shot_text(doc, ["s1"], "测试书")
    sys_p, prompt, tag = seen[0]
    assert tag == "v3_fix" and "案例弧规则" in sys_p
    head = next(ln for ln in prompt.splitlines() if ln.startswith("镜号|"))
    assert "|目标时长|本镜节拍|转折行|站位|旧画面句|质检问题" in head
    row = next(ln for ln in prompt.splitlines() if ln.startswith("s1"))
    assert "|转折|L5 后来他才知道" in row and "心理/结果词" in row   # 问题逐字上桌
    assert "s1" in r["fixed"] and "s1" not in r["unfixed"] and r["gate"] is True


def test_fix_shot_text_still_mental_stays_unfixed(monkeypatch):
    """补投后仍带心理词 → 复检不过, 不谎报 fixed (闸与条目同宇宙)。"""
    monkeypatch.setattr(v3shots, "text_layer_issues", lambda sh, book_title="": {})
    monkeypatch.setattr(v3shots, "cast_gate_issues", lambda *a, **k: {})
    doc = {"book_title": "测试书", "v3": {"lines": _lines(), "arcs": [_arc()],
                                          "shots": [_shot("s1", [5], _KF_BAD)]}}
    _llm(monkeypatch, [_KF_BAD], [])          # LLM 两次都交带心理词的句子
    r = v3shots.fix_shot_text(doc, ["s1"], "测试书")
    assert "s1" in r["unfixed"] and any("心理/结果词" in t for t in r["unfixed"]["s1"])
    assert r["gate"] is False


# ── 拆行: 节拍跟着行号走 ─────────────────────────────────────────

def test_apply_splits_remaps_beats_and_turn(monkeypatch):
    """超长槽拆行后行号重排 — beats/turn_no 同步漂移, 拆出的后半仍是转折镜。"""
    monkeypatch.setattr(v3shots, "_llm_fill", lambda *a, **k: 0)      # 不调 LLM
    monkeypatch.setattr(v3shots, "text_layer_issues", lambda sh, book_title="": {})
    monkeypatch.setattr(v3shots, "cast_gate_issues", lambda *a, **k: {})
    lines = _lines()
    long_txt = "后来他才知道，孩子们的妈妈一个小时前刚刚过世，" + "他们一家人是从医院里直接出来的。" * 4
    for ln in lines:
        if ln["no"] == 5:
            ln["text"] = long_txt                          # 单行 ~15s+ → 必须拆
    doc = {"book_title": "测试书", "ep": 1, "v3": {
        "lines": lines, "arcs": [_arc()], "cards": [],
        "shots": [_shot("s1", [1, 3], _KF_OK), _shot("s2", [5], _KF_OK),
                  _shot("s3", [7, 9, 11], _KF_OK)]}}
    v3shots._apply_splits(doc, {5: ("后来他才知道，孩子们的妈妈一个小时前刚刚过世，",
                                   long_txt[len("后来他才知道，孩子们的妈妈一个小时前刚刚过世，"):])},
                          "测试书")
    a = doc["v3"]["arcs"][0]
    assert a["beats"] == {"1": "讲解", "3": "刺激", "5": "铺垫", "6": "转折",
                          "8": "落点", "10": "概念", "12": "概念"}   # L5 之后整体后移一位
    assert a["turn_no"] == 6
    by_sid = {s["sid"]: s for s in doc["v3"]["shots"]}
    assert B.shot_beat(by_sid["s2"]["line_refs"], a) == "铺垫"      # 前半
    assert B.shot_beat(by_sid["s3"]["line_refs"], a) == "转折"      # 后半 = 转折镜
    assert not any("转折行" in t for t in (doc["v3"]["shot_issues"].get("弧级") or []))


# ── ♻️ 重做同尺 ──────────────────────────────────────────────────

def test_redesign_carries_drama_columns_only_for_case(monkeypatch):
    from app.services import llm_service
    seen: list = []

    def fake_chat(sys_p, body, **kw):
        seen.append((sys_p, body))
        import json
        return json.dumps({"shots": [{"sid": "s1", "keyframe_zh": _KF_OK, "motion": "手收紧"}]},
                          ensure_ascii=False)
    monkeypatch.setattr(llm_service.get_llm_service().__class__, "chat",
                        staticmethod(fake_chat), raising=False)
    base = {"book_title": "测试书", "v3": {
        "lines": _lines(), "arcs": [_arc()], "direct": {"s1": {"motion": "旧运动"}},
        "shots": [_shot("s1", [5], _KF_BAD)]}}
    v3redo.redesign(base, ["s1"])
    sys_p, body = seen[-1]
    assert "案例弧规则" in sys_p
    h, row = body.splitlines()
    assert h.endswith("|重做原因|本镜节拍|转折行|站位")
    assert "|转折|L5 后来他才知道" in row and row.endswith("|" + _GEO)
    # 非案例弧: 无表头行、无案例规则、行格式同旧版
    plain = {"book_title": "测试书", "v3": {
        "lines": _lines(), "arcs": [_arc(case=False)], "direct": {"s1": {"motion": "旧运动"}},
        "shots": [_shot("s1", [5], _KF_BAD)]}}
    v3redo.redesign(plain, ["s1"])
    sys_p2, body2 = seen[-1]
    assert "案例弧规则" not in sys_p2 and len(body2.splitlines()) == 1
    assert "本镜节拍" not in body2 and _GEO not in body2


def test_newspaper_is_a_text_carrier():
    """1125 (ep4 s8 实锤): 「报纸」原不在载体名词表 (只有「报刊」) → 出口闸零命中,
    重做后画面句照旧带着报纸出图。"""
    from app.services.anim_pipeline.scene_writer import TEXT_CARRIER_NOUN_RE
    assert TEXT_CARRIER_NOUN_RE.search("对面空座上放着一份折起的报纸")
    assert TEXT_CARRIER_NOUN_RE.search("膝上摊着一本杂志")
    iss = v3shots.text_layer_issues([_shot(
        "s1", [1], "近景地铁车厢：观众替身·男坐在靠窗的座椅上，深海军蓝针织开衫，"
        "对面空座上放着一份折起的报纸，车窗外隧道灯光流动成光带，背景座椅与车门"
        "虚化，景深由近及远。")], "")
    assert any("文字载体「报纸」" in t for t in iss.get("s1", [])), iss


def test_redesign_rows_carry_cast_column(monkeypatch):
    """1125 修 (ep4 s27 实锤): 重做提示词带「本弧角色」列 (卡名+剥过表情的 look),
    与 ③ 首写同列 — 此前重做写手看不到选角, 自造「男观众替身, 深灰连帽衫」。"""
    from app.services import llm_service
    monkeypatch.setattr(v3shots, "_look_catalog",
                        lambda bt: {"观众替身·男": "黑色短碎发微分，椭圆脸"})
    seen: list = []

    def fake_chat(sys_p, body, **kw):
        seen.append((sys_p, body))
        import json
        return json.dumps({"shots": [{"sid": "s1", "keyframe_zh": _KF_OK, "motion": "他推开门"}]},
                          ensure_ascii=False)
    monkeypatch.setattr(llm_service.get_llm_service().__class__, "chat",
                        staticmethod(fake_chat), raising=False)
    doc = {"book_title": "测试书", "v3": {
        "lines": _lines(), "arcs": [_arc(case=False, cast=["观众替身·男"])],
        "direct": {"s1": {"motion": "旧运动"}},
        "shots": [_shot("s1", [1], _KF_BAD)]}}
    v3redo.redesign(doc, ["s1"])
    sys_p, body = seen[-1]
    row = body.splitlines()[-1]
    assert "|观众替身·男(黑色短碎发微分，椭圆脸)|" in row        # 卡名 + look 在重做原因之前
    assert "角色卡名制" in sys_p and "本弧角色" in sys_p.splitlines()[0]
    # 空选角弧: 该列留空, 不炸
    doc["v3"]["arcs"][0]["cast"] = []
    v3redo.redesign(doc, ["s1"])
    row2 = seen[-1][1].splitlines()[-1]
    assert row2.split("|")[5] == "" and row2.count("|") == row.count("|")   # 该列留空, 列数不变


def test_redo_qc_includes_cast_gate():
    """重做质检接卡名闸 (与 ③ 首写同宇宙): 卡名没原词入句 → 带反馈补投。"""
    import inspect
    src = inspect.getsource(v3redo.run)
    assert "cast_gate_issues" in src and "dead_shot_issue" in src


def test_framing_gate_rides_merge_for_all_arcs():
    """背影近景闸 (1125 ep4 s11 实锤): 与弧类型无关, 走 merge_case_issues 同一条旁挂
    (③ 首写/手改/拆行/重做质检全覆盖); ③ 与重做提示词同带规则; 批内自检前移到生成时。"""
    import inspect
    s11 = "近景，地铁站台黄线之后，观众替身·男背对轨道而立，椭圆脸转向站台尽头"
    shots = [{"sid": "s11", "arc_id": "A9", "keyframe_zh": s11},
             {"sid": "s9", "arc_id": "A9",
              "keyframe_zh": "地铁站台全景，画面近端是观众替身·男的完整全身背影"}]
    arcs = [_arc(case=False)]                      # 非案例弧 (无 beats) 照样执法
    out = v3shots.framing_issues(shots)
    assert list(out) == ["s11"] and "中景或全景" in out["s11"][0]
    assert list(v3shots.merge_case_issues({}, shots, arcs)) == ["s11"]
    # 提示词只是减量: ③ 与重做两套写手规则同带
    assert "不标近景/特写/中近景" in v3shots._SYS
    assert "不标近景/特写/中近景" in v3redo._REDO_SYS
    assert "back_close_issue" in inspect.getsource(v3shots._llm_fill)
