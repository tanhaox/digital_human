# -*- coding: utf-8 -*-
"""1125 替身卡名「观众替身」: 译名 "audience stand-in" 里的 audience 被图像模型当真 —
替观众出镜的**一个人**, 模型照 audience 画成一群 (前景背对镜头的人影 / 同角色第二个
全身)。实测口径 (ep4, 人眼逐张): s40/s41 带 audience 的渲染跨进程 23 张零单人;
摘词后 (丁组, 同时不挂书级纪律) 8/8 单人。同进程同粒种子配对两程只摘 audience+
主题锚: 16 张 10 → 11 — 提示词层清洗消得掉系统性召唤, 消不掉句子设计问题
(近景背影/双手摊图/服装不符卡, 见 test_render_layer_leaks 与 ③ 背影近景闸)。

三层同尺: 译名规则 (k2_lang._SYS / direct._EN_SYS) 只是减量, 落盘归一
(direct._clean_en: finalize + redo.retranslate 两写盘点) 与渲染出口闸
(k2.drop_audience: look 锚名 + 画面句) 才是防线。故事里真正的观众不在匹配面内。"""
import inspect
import json
import sys

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.services.anim_pipeline import k2, k2_lang
from app.services.anim_pipeline.v3_pipeline import direct as VD
from app.services.anim_pipeline.v3_pipeline import redo as VR

KF_EN = "Medium shot, the male audience stand-in stands by a ladder"
KF_CLEAN = "Medium shot, the male stand-in stands by a ladder"


# ── 出口闸本体 ───────────────────────────────────────────────────────

def test_drop_audience_only_touches_standin_naming():
    # 替身卡名的各种译形 (ep4 实测词形 + 首字母大写/复数)
    assert k2.drop_audience("Male Audience Stand-in (clean-shaven face") == \
        "Male Stand-in (clean-shaven face"
    assert k2.drop_audience("the male audience stand-in stands midway") == \
        "the male stand-in stands midway"
    assert k2.drop_audience("the audience stand-in man stands with") == \
        "the stand-in man stands with"
    assert k2.drop_audience("male audience surrogate sits") == "male surrogate sits"
    assert k2.drop_audience("And Audience Stand-ins walk") == "And Stand-ins walk"
    # 故事里真正的观众 / 无关词形不在匹配面内
    for keep in ("an audience sat before him",
                 "the audience seating in the deep background",
                 "audience", "the stand-in man", ""):
        assert k2.drop_audience(keep) == keep


def test_scene_eff_drops_audience_in_anchor_and_sentence(monkeypatch):
    """渲染出口闸: look 锚名 (前置 = 主体权重最高) 与画面句同摘。"""
    monkeypatch.setattr(k2, "_char_looks",
                        lambda bt: [("观众替身·男", "黑色短碎发，椭圆脸，深蓝开衫", [])])
    monkeypatch.setattr(k2_lang, "char_look_en",
                        lambda nm, lk: ("Male Audience Stand-in",
                                        "a man in a navy cardigan"))
    monkeypatch.setattr(k2, "_bible_hue", lambda bt: "")
    monkeypatch.setattr(k2, "main_color_tint", lambda h, lang="zh": "")
    shot = {"keyframe_zh": "中景，观众替身·男站在木梯旁", "keyframe_en": KF_EN}
    out = k2._scene_eff(shot, "测试书")
    assert "audience" not in out.lower()
    assert out.startswith("Male Stand-in (") and KF_CLEAN in out


# ── 源头: 译名规则 + 落盘归一 ─────────────────────────────────────────

def test_translators_carry_the_naming_rule():
    # 规则只是减量 (LLM 译名不稳: ep4 18 镜替身镜 11 镜带 audience), 三条翻译提示词同尺
    assert "观众替身" in k2_lang._SYS and "never use the words" in k2_lang._SYS
    assert "观众替身" in VD._EN_SYS and "never use the words" in VD._EN_SYS
    src = inspect.getsource(k2_lang.char_look_en)
    assert "观众替身" in src and "drop_audience" in src


def test_char_look_en_normalizes_anchor_name(monkeypatch):
    from app.services.anim_pipeline import llm as _llm
    monkeypatch.setattr(_llm, "chat_json",
                        lambda *a, **k: {"name_en": "Audience Stand-in Male",
                                         "look_en": "a man"})
    monkeypatch.setattr(k2_lang, "_LOOK_EN", {})
    ne, le = k2_lang.char_look_en("观众替身·男", "黑色短碎发")
    assert ne == "Stand-in Male" and le == "a man"


def test_clean_en_keeps_story_audience():
    assert VD._clean_en(KF_EN) == KF_CLEAN
    assert VD._clean_en("an audience sat before him") == "an audience sat before him"
    # 两个写盘点都过归一 (源码级钉死: 新增第三写盘点时此断言提醒同尺)
    assert "_clean_en(" in inspect.getsource(VD.finalize)
    assert "_clean_en(" in inspect.getsource(VR.retranslate)


class _Svc:
    """finalize / retranslate 共用的假 LLM: 译名带回 audience (ep4 实测词形)。"""

    def chat(self, *_a, **_k):
        return json.dumps({"shots": [
            {"sid": "s1", "keyframe_en": KF_EN,
             "motion_en": "The male audience stand-in lifts his foot onto the rung",
             "light_en": "soft light"}]}, ensure_ascii=False)


def _doc() -> dict:
    return {"v3": {"shots": [{"sid": "s1", "keyframe_zh": "中景，观众替身·男站在木梯旁"}],
                   "direct": {"s1": {"motion": "替身抬脚踩上横档"}},
                   "direct_issues": {}}}


def test_finalize_stores_clean_english(monkeypatch):
    import app.services.llm_service as LS
    monkeypatch.setattr(LS, "get_llm_service", lambda: _Svc())
    doc = _doc()
    out = VD.finalize(doc)
    s = doc["v3"]["shots"][0]
    assert out["frozen"] and out["translated"] == 1
    # keyframe_en 进 K2 首帧, motion_en 进 H3 视频 — 两头落盘都不带 audience
    assert s["keyframe_en"] == KF_CLEAN
    assert s["opening_desc"] == KF_CLEAN
    assert doc["v3"]["direct"]["s1"]["motion_en"] == \
        "The male stand-in lifts his foot onto the rung"


def test_retranslate_stores_clean_english(monkeypatch):
    import app.services.llm_service as LS
    monkeypatch.setattr(LS, "get_llm_service", lambda: _Svc())
    doc = _doc()
    doc["v3"]["shots"][0]["keyframe_en"] = "stale"
    assert VR.retranslate(doc, ["s1"]) == 1
    s = doc["v3"]["shots"][0]
    assert s["keyframe_en"] == KF_CLEAN and s["opening_desc"] == KF_CLEAN
    assert doc["v3"]["direct"]["s1"]["motion_en"] == \
        "The male stand-in lifts his foot onto the rung"
