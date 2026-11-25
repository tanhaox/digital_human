# -*- coding: utf-8 -*-
"""1125 渲染层三处「设计层文字泄漏」收口 (ep4 首帧脏 → 视频继承废, 用户看片判词)。

三个来源各自对到提示词原字节, 相互独立、只摘一个不够 (证据口径如实):
① 替身卡名译成 "audience stand-in" → 模型画一群观众 (见 test_k2_standin_name);
② K2 逐镜注弧主题锚 (整弧隐喻含反题半句: 「有人扫地」→ 清洁工+地图) — h3/r2v
   「批4 立意摘除」早对 v3 镜摘了, K2 漏网; 且首版摘除条件只认 v3_cam_clause 键,
   v3_k2 相位的 _project_shot 镜不带该键 = 永不命中 (本文件用 run_shot 真调用钉死);
   同进程同粒种子 s11: 主题锚在 = 清洁工+地图+人群, 摘 = 单人;
③ 书级角色纪律的出场密度句 (「每集1-3个核心人物 (贯穿人物+情境角色)」= 规划层
   选角方针)。按定义就不该进渲染层; 实测方向一致但隔着进程 (s41 汇总: 在 2/14
   单人 / 不在 8/12), 单因配对因预热缓存串台未测成 — 不当作已证实的疗效。
提示词层清洗消不掉句子设计问题: 近景背影 / 双手摊图 / 服装不符卡 → ③ 层规则与闸。"""
import sys

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.services.anim_pipeline import h3, k2, k2_lang

# 本书圣经 character_policy 开头实弹 (各书同构: 出场密度 → 叙事用法 → 画法)
DENSITY = ("出场密度: 每集1-3个核心人物 (贯穿人物+情境角色), 全书围绕'从个人独立到"
           "协作互赖'的成长弧线, 前期单人困境为主, 中后期多人协作场景渐增。")
USAGE = "叙事用法: 人物作为'原则践行者'的视觉载体, 通过表情/体态/服饰光效变化表现转变。"
PAINT = "画法: 3D卡通人物, 柔光渐变质感, 全部人物含名人露脸且有表情。"
POLICY = DENSITY + USAGE + PAINT


# ── ③ 出场密度句 ─────────────────────────────────────────────────────

def test_strip_cast_density_drops_planner_guidance_only():
    out = h3.strip_cast_density(POLICY)
    assert "核心人物" not in out and "情境角色" not in out and "协作场景" not in out
    assert USAGE in out and PAINT in out            # 渲染规则句原样保留
    # 其余书的同构写法 (圣经实弹)
    assert "固定出场" not in h3.strip_cast_density("每集2-3名Q版角色固定出场：技术专家主角。卡通脸必须有五官。")
    assert "每镜保持" not in h3.strip_cast_density("中密度出场策略：每镜保持2-4个角色，避免拥挤。所有角色必须有清晰五官。")
    assert h3.strip_cast_density("") == ""
    # 渲染规则句带「出场」但无选角结构词 → 不剥 (防误伤露脸规则)
    keep = "人物出场时必须露脸且有表情。"
    assert h3.strip_cast_density(keep) == keep


def test_video_stripper_untouched_pending_video_evidence():
    """视频侧不接出场密度句清洗 (1125 越界实锤: 纪律只有密度一句时人物镜「角色纪律」
    整行消失 / 密度与露脸规则同句时连规则一起剥 — test_h3_hand_person_gate 两道守卫
    拦下); 前两类照旧。视频侧要不要接, 等有一对视频对照再说。"""
    import inspect
    out = h3._strip_policy_summon(POLICY)
    assert "核心人物" in out                           # 密度句留在视频侧 (字节不动)
    assert "胡须" not in h3._strip_policy_summon("名人靠胡须识别，不做写实肖像。皮肤哑光。")
    assert "_CAST_DENSITY_RE" not in inspect.getsource(h3._strip_policy_summon)


def test_k2_policy_translation_goes_through_the_strip(monkeypatch):
    monkeypatch.setattr(h3, "character_policy", lambda bt: POLICY)
    monkeypatch.setattr(k2_lang, "_chat", lambda zh: f"EN<<{zh}>>")
    monkeypatch.setattr(k2_lang, "_BOOK_POLICY", {})
    out = k2_lang.character_policy_en("测试书")
    assert "核心人物" not in out and "EN<<" in out and "视觉载体" in out


# ── ② K2 主题锚 v3-scoped (run_shot 真调用) ──────────────────────────

_STYLE = {"style_prompt_head": "HEAD", "style_prompt_tail": "TAIL",
          "style_prompt_head_empty": ""}


def _run_and_capture(monkeypatch, tmp_path, shot, doc):
    """跑 k2.run_shot, 截获真正交给渲染的工作流 (不渲染、不落盘、零 LLM)。"""
    from app.services.anim_pipeline import ledger, prompt_gate
    seen = {}

    def fake_gated(seed_to_wf, dest, seed, label, **_kw):
        seen["pos"] = seed_to_wf(seed)["264"]["inputs"]["text"]
        return False

    monkeypatch.setattr(k2.shots_mod, "ep_dir", lambda bt, ep: tmp_path)
    monkeypatch.setattr(ledger, "record", lambda *a, **k: None)
    monkeypatch.setattr(k2, "_scene_eff", lambda s, bt: str(s.get("keyframe_en") or ""))
    monkeypatch.setattr(prompt_gate, "scan", lambda *a, **k: {})
    monkeypatch.setattr(k2, "resolve_style", lambda bt: dict(_STYLE))
    monkeypatch.setattr(k2, "_negative_prompt", lambda *a, **k: "")
    monkeypatch.setattr(k2_lang, "style_head_en", lambda bt: "HEAD-EN")
    monkeypatch.setattr(k2_lang, "style_tail_en", lambda bt: "TAIL-EN")
    monkeypatch.setattr(k2_lang, "thesis_en", lambda bt, th: f"ANCHOR[{th}]")
    monkeypatch.setattr(k2_lang, "character_policy_en", lambda bt: "")
    monkeypatch.setattr(k2, "render_gated", fake_gated)
    k2.run_shot(dict(shot), doc)
    return seen["pos"]


def _shot() -> dict:
    return {"shot_id": "s1", "arc_id": "A1", "keyframe_zh": "中景，观众替身·男站在木梯旁",
            "keyframe_en": "Medium shot, the male audience stand-in stands by a ladder",
            "in_image_text": [], "seed": 7, "brand_card": False, "register": None,
            "political_flag": None, "gate_rejects": [], "gate_exempt": False,
            "extra_loras": None, "attempts": {"k2": 0, "h3": 0}, "status": "planned"}


_ARCS = [{"arc_id": "A1", "metaphor_core": "梯子靠对墙"}]


def test_v3_k2_shot_gets_no_theme_anchor(monkeypatch, tmp_path):
    """v3_k2 相位的镜 = v3_pipeline.k2._project_shot 产物 (不带 v3_cam_clause 键),
    只能靠 doc 的 v3 命名空间识别 — 首版只认键 = 摘除空转的回归钉。"""
    pos = _run_and_capture(monkeypatch, tmp_path, _shot(),
                           {"book_title": "测试书", "ep": 4, "v3": {"shots": []}, "arcs": _ARCS})
    assert "Theme anchor" not in pos
    assert "audience" not in pos.lower()       # run_shot 汇流点出口闸 (存量 keyframe_en)


def test_non_v3_shot_keeps_theme_anchor(monkeypatch, tmp_path):
    """无 v3 命名空间的 doc 维持原行为 (与 h3/r2v「v2 镜维持」同尺)。"""
    pos = _run_and_capture(monkeypatch, tmp_path, _shot(),
                           {"book_title": "测试书", "ep": 4, "arcs": _ARCS})
    assert "Theme anchor: ANCHOR[梯子靠对墙]" in pos
    assert "audience" not in pos.lower()       # 译名归一是全局的 (与线无关)
