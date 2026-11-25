# -*- coding: utf-8 -*-
"""1125 v3 导演改造 A: 写手入口的 look 与 K2 锚同一把尺 (先剥定妆照姿态/神态再截).

审计实锤: 出图层 (k2._scene_eff) 1112 起已剥姿态/神态子句, ②③ 写手入口却拿
look 原文截 120 字 — 规则 13「外观与卡 look 一致」+ 括注里的「嘴角带沉稳微笑」
= 写手照抄 (EP1-3 非品牌镜 33 镜带卡内表情词; 柯维 24 镜 22 镜)。"""
import sys

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.services.anim_pipeline import k2, k2_lang
from app.services.anim_pipeline.v3_pipeline import arcs as v3arcs
from app.services.anim_pipeline.v3_pipeline import shots as v3shots

_BOOK = "测书-写手look"
# 真卡形 (高效能 圣经·史蒂芬·柯维, 123 字): 神态子句在前中, 面部锚靠前
_COVEY = ("银灰短发整齐后梳，方脸宽额，浓眉，戴金丝边方框眼镜，嘴角带沉稳微笑；"
          "身穿深炭灰西装外套，内搭白色温莎领衬衫，系一条深酒红斜纹领带；"
          "左手腕戴银色钢带手表；面部无胡须，神态从容笃定，单手自然垂放身侧")
# 尾部面部锚被挤出 120 字的卡形 (高效能·大学教授 同型, 134 字: 眼镜排在 120 字外)
_PROF = ("灰白短发略蓬松，长方脸，眉毛花白，神情温和带学者气质；上身穿深棕色灯芯绒"
         "西装外套，肘部有同色系补丁，内搭浅灰色高领针织衫；下着深灰色毛呢直筒长裤；"
         "脚穿深棕色磨砂皮休闲鞋；右手握一本深绿色布面精装书，书脊无任何文字；"
         "面部无胡须，戴一副深棕色方框眼镜，站姿放松，左手插裤袋")
# 手部姿态写法不在现行关键词表里的卡形 (高效能·维克多·弗兰克尔 同型)
_FRANKL = ("花白短发稀疏后梳，清瘦长脸，颧骨微凸，眼神沉静深邃，表情平和坚毅；"
           "上身穿深灰色粗布立领长袖上衣，布料有细密褶皱，袖口收紧；下着深灰色"
           "粗布直筒长裤；脚穿深棕色旧皮鞋；左手握一本深棕色布面笔记本，"
           "右手自然垂放；面部无胡须，戴一副细边圆框眼镜，站姿挺直，目光平视前方")
_POSE_FREE = "中年男性，深棕短发，穿酒红色连帽冲锋衣，下巴光洁无胡须"
# 替身卡: 兜底路的触发条件是 look 含「皮肤」二字 (退到时代锚的旧替身不前置)
_STANDIN = ("小麦色皮肤，黑色短碎发，穿浅灰色西装，神情专注，站姿端正，"
            "一手插裤袋")


# ── 尺本体 ──────────────────────────────────────────────────────

def test_writer_look_strips_pose_keeps_identity():
    out = k2.writer_look(_COVEY)
    assert "沉稳微笑" not in out and "神态从容" not in out and "垂放身侧" not in out
    assert "戴金丝边方框眼镜" in out and "深炭灰西装外套" in out
    assert "面部无胡须" in out and "银色钢带手表" in out     # 道具/面部锚保留
    assert out == k2._anchor_look(_COVEY)[:k2.WRITER_LOOK_MAX]  # 与 K2 锚同尺


def test_writer_look_strip_first_rescues_tail_face_anchor():
    """先剥后截: 姿态/神态子句占着 120 字预算时, 尾部「戴…眼镜」被截丢 (旧版病;
    高效能 9 卡中大学教授 1 张实锤 — 写手看不到眼镜 = 眼镜漂移上游因)。"""
    assert len(_PROF) > 120
    assert _PROF[:120].endswith("面部无胡须，戴一副深棕色方")   # 旧: 原文直截
    assert "戴一副深棕色方框眼镜" not in _PROF[:120]
    out = k2.writer_look(_PROF)
    assert "戴一副深棕色方框眼镜" in out and "面部无胡须" in out
    assert "神情温和" not in out and "站姿放松" not in out and "插裤袋" not in out
    assert "右手握一本深绿色布面精装书" in out                 # 道具保留
    assert len(out) <= 120


def test_writer_look_byte_stable_without_pose_clause():
    """无姿态/神态子句的 look: 输出与旧版 strip()[:120] 字节一致 (存量卡零扰动)。"""
    assert k2.writer_look(_POSE_FREE) == _POSE_FREE.strip()[:120]
    long_free = ("中年男性，深棕短发，穿酒红色连帽冲锋衣，灰蓝色休闲工装长裤，"
                 "棕黑拼色户外登山鞋，背军绿色大容量户外登山双肩包，下巴光洁无胡须") * 3
    assert k2.writer_look(long_free) == long_free.strip()[:120]
    assert k2.writer_look("") == "" and k2.writer_look(None) == ""


def test_hand_pose_clauses_stripped_identity_kept():
    """1125 用户令「补，连同 K2 锚一起改」: 原词表漏的三种手部姿态写法补全
    (高效能 9 卡 3 张剥后仍带一句手部姿态)。双手做事=姿态。"""
    for look, residue in (
        ("深栗色及肩中长发自然垂落，细眉，神情温和带浅笑；手提一只焦糖色皮质托特包；"
         "站姿自然，双手轻握包带", "双手轻握包带"),
        (_FRANKL, "右手自然垂放"),
        ("深棕色短发，浓眉，神情沉稳带决断感；深藏青西装；"
         "站姿挺拔，双手自然交叠于身前", "双手自然交叠于身前"),
        ("黑色短发；灰色西装；十指交叉置于腹前", "十指交叉置于腹前"),
        ("黑色短发；灰色西装；两手紧紧握着，目光下垂", "两手紧紧握着"),
    ):
        out = k2.writer_look(look)
        assert residue not in out, (residue, out)
        assert "神情" not in out and "眼神" not in out and "目光" not in out
    # 身份与道具全保留
    assert ("手提一只焦糖色皮质托特包" in k2.writer_look(
        "深栗色及肩中长发，细眉，神情温和；手提一只焦糖色皮质托特包；"
        "站姿自然，双手轻握包带"))
    _f = k2.writer_look(_FRANKL)
    assert "左手握一本深棕色布面笔记本" in _f and "戴一副细边圆框眼镜" in _f


def test_single_hand_prop_and_hair_are_not_pose():
    """界线: 单手+道具 (道具锚) 与发型「垂放」不剥 (不裸收「垂放」二字)。"""
    for keep in ("右手拎一只棕色皮质棒球手套", "左手提一只米白色帆布手提袋",
                 "右手握一本深绿色布面精装书", "左手腕戴银色钢带手表",
                 "黑色长发垂放腰间", "深棕色中长发微卷披肩"):
        assert keep in k2.writer_look(f"圆脸，眉眼清秀；{keep}；面部无胡须"), keep


def test_k2_anchor_drops_hand_pose_at_render(monkeypatch, tmp_path):
    """K2 锚同吃新尺: 渲染期 look_en 取译的输入不再带手部姿态 (道具仍在)。"""
    import json

    from app.services.anim_pipeline import director2
    bb = tmp_path / "bible.json"
    bb.write_text(json.dumps({"characters": [{"name": "维克多·弗兰克尔"}]},
                             ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(director2, "_bible_cache_path", lambda bt: bb)
    monkeypatch.setitem(k2._CHAR_LOOKS, _BOOK, [("维克多·弗兰克尔", _FRANKL, [])])
    seen = {}

    def rec(nm, lk):
        seen[nm] = lk
        return (nm, lk)
    monkeypatch.setattr(k2_lang, "char_look_en", rec)
    _quiet_strs(monkeypatch)
    k2._scene_eff({"keyframe_zh": "维克多·弗兰克尔坐在囚室床沿",
                   "keyframe_en": "a man sitting on a bunk"}, _BOOK)
    assert seen["维克多·弗兰克尔"] == k2._anchor_look(_FRANKL)
    assert "右手自然垂放" not in seen["维克多·弗兰克尔"]
    assert "左手握一本深棕色布面笔记本" in seen["维克多·弗兰克尔"]


# ── 写手入口 (② 选角 / ③ 首写 / 一键修 / 拆行补写) 一把尺 ──────────

def _bible(monkeypatch, tmp_path):
    import json

    from app.services.anim_pipeline import director2
    bp = tmp_path / "bible.json"
    bp.write_text(json.dumps({"characters": [
        {"name": "史蒂芬·柯维", "look": _COVEY},
        {"name": "大学教授", "look": _PROF},
        {"name": "老谭", "look": _POSE_FREE},
        {"name": "观众替身·男", "look": _STANDIN},
        {"name": "", "look": "无名卡不进目录"}]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(director2, "_bible_cache_path", lambda bt: bp)
    return bp


def test_catalogs_strip_pose_and_share_one_ruler(monkeypatch, tmp_path):
    """② _card_catalog 与 ③ _look_catalog 同尺: 无表情词, 且 ②③ 两份完全相等。"""
    _bible(monkeypatch, tmp_path)
    m = v3shots._look_catalog(_BOOK)
    assert set(m) == {"史蒂芬·柯维", "大学教授", "老谭", "观众替身·男"}
    joined = "".join(m.values())
    for w in ("沉稳微笑", "神态从容", "垂放身侧", "神情温和", "神情专注"):
        assert w not in joined, w
    assert "戴一副深棕色方框眼镜" in m["大学教授"]        # 尾部面部锚回来
    assert m["老谭"] == _POSE_FREE                        # 无姿态卡字节不变
    assert v3arcs._card_catalog(_BOOK) == m
    assert all(len(v) <= 120 for v in m.values())


def test_batch_prompt_cast_column_carries_no_expression(monkeypatch, tmp_path):
    """③ 批提示的本弧角色列: 卡名(剥过表情的 look) — 写手桌上不再有「沉稳微笑」。"""
    _bible(monkeypatch, tmp_path)
    cards = v3shots._look_catalog(_BOOK)
    a = {"arc_id": "A1", "cast": ["史蒂芬·柯维"], "world": "行驶中的地铁车厢",
         "metaphor": "刺激源=看不见的背景", "narrative": "柯维地铁见闻"}
    shots = [{"sid": "s1", "arc_id": "A1", "narration": "柯维在纽约地铁怒气冲天",
              "est_s": 5.0}]
    p = v3shots._batch_prompt(shots, {"A1": a}, {}, {}, cards)
    row = [ln for ln in p.splitlines() if ln.startswith("s1")][0]
    assert "史蒂芬·柯维(银灰短发整齐后梳，方脸宽额，浓眉，戴金丝边方框眼镜；" in row
    assert "沉稳微笑" not in row and "神态从容" not in row


def test_run_feeds_writer_the_stripped_catalog(monkeypatch, tmp_path):
    """③ 首写 (run) 端到端: 旧版 run() 内联一份原文截断目录 — 写手提示词里
    不得再出现卡内表情词。"""
    import re

    import app.services.anim_pipeline.shots as shots_mod
    from app.services import llm_service
    _bible(monkeypatch, tmp_path)
    doc = {"book_title": _BOOK, "ep": 1, "v3": {
        "gates": {"arcs": True},
        "arcs": [{"arc_id": "A1", "type": "narr", "no_start": 1, "no_end": 2,
                  "world": "行驶中的地铁车厢", "narrative": "柯维地铁见闻",
                  "metaphor": "刺激源=看不见的背景", "cast": ["史蒂芬·柯维"],
                  "vocab": []}],
        "lines": [
            {"no": 1, "mode": "comm",
             "text": "书里讲了个事，柯维在纽约地铁，几个孩子吵闹，他怒气冲天。"},
            {"no": 2, "mode": "comm",
             "text": "后来他才知道，孩子们的母亲刚去世，他瞬间从愤怒转为同情。"}]}}
    seen = {}

    def fake_chat(sys_p, prompt, **kw):
        seen["prompt"] = prompt
        import json
        kf = ("全景地铁车厢：史蒂芬·柯维坐在地铁座椅上，深炭灰西装外套整洁，"
              "左手腕银色钢带手表随车身轻晃，他闭目靠着车窗，前景地铁扶手吊环"
              "随晃动轻摆，车窗外隧道灯光流成光带，远处车门虚化，景深由近及远。")
        return json.dumps({"shots": [{"sid": "s1", "keyframe_zh": kf},
                                     {"sid": "s2", "keyframe_zh": kf}]},
                          ensure_ascii=False)

    monkeypatch.setattr(shots_mod, "load_doc", lambda *a, **k: doc)
    monkeypatch.setattr(shots_mod, "save", lambda d: None)
    monkeypatch.setattr(llm_service.get_llm_service().__class__, "chat",
                        staticmethod(fake_chat), raising=False)
    job = {"book_title": _BOOK, "ep": 1}
    v3shots.run(job)
    rows = [ln for ln in seen["prompt"].splitlines()
            if re.match(r"^s\d+(\[[^\]]*\])?\|", ln)]      # s1[hook]|… / s2|…
    assert len(rows) == 2 and job["result"]["filled"] == 2
    assert all("史蒂芬·柯维(银灰短发整齐后梳" in r for r in rows)
    assert "沉稳微笑" not in seen["prompt"] and "神态从容" not in seen["prompt"]


def test_rule13_says_expression_not_from_look():
    """规则 13 补句 (提示词层减量; 硬闸待重跑③抽镜后再定)。"""
    src = open("app/services/anim_pipeline/v3_pipeline/shots.py",
               encoding="utf-8").read()
    rule13 = src.split("13. **角色外观与卡 look 一致**", 1)[1].split("14. **", 1)[0]
    assert "look 只锁发型、脸、眼镜、胡须、服装" in rule13
    assert "表情与姿态由本镜口播讲到的情节决定" in rule13 and "不从 look 抄" in rule13


# ── K2 批前预热同尺 (预热键 = 渲染期取译键) ────────────────────────

def _quiet_strs(monkeypatch):
    for fn in ("style_head_en", "style_head_empty_en", "style_tail_en",
               "character_policy_en"):
        monkeypatch.setattr(k2_lang, fn, lambda bt: "")
    monkeypatch.setattr(k2, "main_color_tint", lambda hue, lang="zh": "")
    monkeypatch.setattr(k2, "_bible_hue", lambda bt: "")


def test_warm_book_en_keys_match_render_time_keys(monkeypatch, tmp_path):
    """1125: 预热喂 look 原文, 渲染期按 _anchor_look 取译 — 带姿态子句的卡 sha
    错位永不命中 (EP3 账本: 3 次 look 译调用夹在出图之间 = 三张带姿态子句的卡
    首次出场)。修后渲染期取译的每个 (卡名, look) 都已在预热时问过 = GPU 循环内
    零翻译。"""
    import json

    from app.services.anim_pipeline import director2
    bb = tmp_path / "bible.json"
    bb.write_text(json.dumps(
        {"characters": [{"name": "史蒂芬·柯维"}, {"name": "老谭"}]},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(director2, "_bible_cache_path", lambda bt: bb)
    monkeypatch.setitem(k2._CHAR_LOOKS, _BOOK, [
        ("史蒂芬·柯维", _COVEY, []), ("老谭", _POSE_FREE, [])])
    asked = {"warm": set(), "render": set()}
    phase = {"p": "warm"}

    def rec(nm, lk):
        asked[phase["p"]].add((nm, lk))
        return (nm, lk)

    monkeypatch.setattr(k2_lang, "char_look_en", rec)
    _quiet_strs(monkeypatch)
    k2._warm_book_en({"book_title": _BOOK, "shots": []})
    phase["p"] = "render"
    k2._scene_eff({"keyframe_zh": "史蒂芬·柯维坐在地铁座椅上",
                   "keyframe_en": "a man seated in a subway car"}, _BOOK)
    k2._scene_eff({"keyframe_zh": "老谭站在山脊上",
                   "keyframe_en": "a man on a ridge"}, _BOOK)
    # 渲染期取的是剥过的 look (锚只管身份) — 预热必须按同一把尺问过
    assert asked["render"] == {("史蒂芬·柯维", k2._anchor_look(_COVEY)),
                               ("老谭", _POSE_FREE)}
    assert asked["render"] <= asked["warm"]
    # 反证 = 旧病: 原文键在预热集里才叫错尺
    assert ("史蒂芬·柯维", _COVEY) not in asked["warm"]


def test_warm_book_en_standin_same_ruler(monkeypatch, tmp_path):
    """替身兜底预热同尺: 渲染期 standin_look_en 吃 _anchor_look(_sl), 预热也须。
    (本书替身卡 look 无「皮肤」二字 = 兜底路不触发; 本测为同尺的机制钉。)"""
    import json

    from app.services.anim_pipeline import director2
    bb = tmp_path / "bible.json"
    bb.write_text(json.dumps({"characters": [
        {"name": "观众替身·男", "look": _STANDIN}]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(director2, "_bible_cache_path", lambda bt: bb)
    monkeypatch.setitem(k2._CHAR_LOOKS, _BOOK, [("观众替身·男", _STANDIN, [])])
    asked = {"warm": set(), "render": set()}
    phase = {"p": "warm"}

    def rec(sl):
        asked[phase["p"]].add(sl)
        return "a stand-in"
    monkeypatch.setattr(k2_lang, "standin_look_en", rec)
    monkeypatch.setattr(k2_lang, "char_look_en", lambda nm, lk: (nm, lk))
    _quiet_strs(monkeypatch)
    k2._warm_book_en({"book_title": _BOOK, "shots": []})
    phase["p"] = "render"
    # 零身份句 (无卡名/无服装签名/无发型词) → 走替身兜底前置
    k2._scene_eff({"keyframe_zh": "一位中年男士站在落地窗前",
                   "keyframe_en": "a man standing at a window"}, _BOOK)
    assert asked["render"] == {k2._anchor_look(_STANDIN)}
    assert asked["render"] <= asked["warm"]
    assert "插裤袋" not in next(iter(asked["warm"]))
