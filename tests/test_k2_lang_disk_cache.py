# -*- coding: utf-8 -*-
"""1125 书级 EN 串落盘缓存 (用户令): 此前 look 锚/风格头尾/纪律/弧隐喻只有进程内 dict,
后端每次重启都重译一遍 (≈15 次 LLM), 措辞每次不同 — 同粒种子跨重启不是同一张图。
冷层 = `_资产/k2_en_<书>.json` (look/替身 look 进通用文件); 键 = sha(中文源);
翻译提示词版本盐失配即整文件作废; 只落译成了的串。"""
import json
import sys

sys.path.insert(0, ".")

from app.config import load_config, set_config

set_config(load_config())

from app.services.anim_pipeline import config as k2config
from app.services.anim_pipeline import h3, k2_lang
from app.services.anim_pipeline import llm as _llm
from app.services.anim_pipeline import shots as shots_mod

_HOT = ("_BOOK_HEAD", "_BOOK_HEAD_EMPTY", "_BOOK_TAIL", "_ARC_THESIS",
        "_BOOK_POLICY", "_STANDIN_EN", "_LOOK_EN", "_DISK")
_STYLE = {"style_prompt_head": "柔光渐变风格的三维卡通人物",
          "style_prompt_tail": "横幅十六比九构图",
          "style_prompt_head_empty": "空镜专用的柔光风格头"}
POLICY = "画法: 三维卡通人物, 全部人物露脸且有表情。皮肤为实色哑光。"
# conftest 的 autouse 闸默认关掉落盘层 (假译文不进真实 _资产/); 本文件专测落盘, 换回真函数
_REAL = (k2_lang._disk_all, k2_lang._disk_put)


def _restart() -> None:
    """模拟后端重启: 清空全部进程内 dict (落盘文件不动)。"""
    for name in _HOT:
        setattr(k2_lang, name, {})


def _fresh(monkeypatch, tmp_path):
    """临时落盘目录 + 计数假 LLM (译文纯 ASCII, 够长)。"""
    monkeypatch.setattr(k2_lang, "_disk_all", _REAL[0])
    monkeypatch.setattr(k2_lang, "_disk_put", _REAL[1])
    monkeypatch.setattr(shots_mod, "anim_output_root", lambda: tmp_path)
    monkeypatch.setattr(k2config, "resolve_style", lambda bt: dict(_STYLE))
    _restart()
    calls = {"n": 0}

    def fake_chat(user: str) -> str:
        calls["n"] += 1
        return f"EN-{calls['n']}-translated prompt text"

    monkeypatch.setattr(k2_lang, "_chat", fake_chat)
    return calls


def _assets(tmp_path):
    return tmp_path / "_资产"


def test_survives_restart_and_saves_llm_calls(monkeypatch, tmp_path):
    calls = _fresh(monkeypatch, tmp_path)
    got = (k2_lang.thesis_en("测试书", "梯子靠对墙"),
           k2_lang.style_head_en("测试书"),
           k2_lang.style_head_empty_en("测试书"),
           k2_lang.style_tail_en("测试书"),
           k2_lang.standin_look_en("黑色短碎发，深蓝开衫"))
    assert calls["n"] == 5
    names = sorted(p.name for p in _assets(tmp_path).glob("k2_en_*.json"))
    assert names == sorted([f"k2_en_{shots_mod._safe('测试书')}.json", "k2_en_通用.json"])
    # 模拟重启: 清空进程内 dict → 全部命中冷层, 零 LLM, 字节相同
    _restart()
    again = (k2_lang.thesis_en("测试书", "梯子靠对墙"),
             k2_lang.style_head_en("测试书"),
             k2_lang.style_head_empty_en("测试书"),
             k2_lang.style_tail_en("测试书"),
             k2_lang.standin_look_en("黑色短碎发，深蓝开衫"))
    assert again == got and calls["n"] == 5


def test_source_change_retranslates(monkeypatch, tmp_path):
    calls = _fresh(monkeypatch, tmp_path)
    a = k2_lang.thesis_en("测试书", "梯子靠对墙")
    k2_lang.thesis_en("测试书", "宪法是地基")
    assert calls["n"] == 2 and a != k2_lang.thesis_en("测试书", "宪法是地基")
    # 圣经/风格卡改了中文源 → sha 变 → 重译 (新措辞), 旧条目留着不碍事
    _restart()
    style2 = dict(_STYLE, style_prompt_head="改过的风格头")
    monkeypatch.setattr(k2config, "resolve_style", lambda bt: style2)
    k2_lang.style_head_en("测试书")
    assert calls["n"] == 3


def test_version_salt_invalidates_whole_file(monkeypatch, tmp_path):
    calls = _fresh(monkeypatch, tmp_path)
    k2_lang.thesis_en("测试书", "梯子靠对墙")
    p = _assets(tmp_path) / f"k2_en_{shots_mod._safe('测试书')}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["v"] == k2_lang._CACHE_VER and list(d["en"]) == [
        f"thesis:{k2_lang._sha('梯子靠对墙')}"]
    d["v"] = k2_lang._CACHE_VER - 1          # 翻译提示词法变了 (升盐) → 旧措辞作废
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    _restart()
    k2_lang.thesis_en("测试书", "梯子靠对墙")
    assert calls["n"] == 2


def test_failures_are_never_persisted(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path)
    book_file = _assets(tmp_path) / f"k2_en_{shots_mod._safe('测试书')}.json"
    # LLM 回显中文 (= 没译成): 热层照旧收下, 冷层不收 → 重启后再试一次
    n = {"echo": 0}

    def echo(user: str) -> str:
        n["echo"] += 1
        return user
    monkeypatch.setattr(k2_lang, "_chat", echo)
    assert k2_lang.thesis_en("测试书", "梯子靠对墙") == "梯子靠对墙"
    assert not book_file.exists()
    _restart()
    assert k2_lang.thesis_en("测试书", "梯子靠对墙") == "梯子靠对墙"
    assert n["echo"] == 2                                  # 冷层没收 → 重启后重试

    def boom(_user):
        raise RuntimeError("429")
    monkeypatch.setattr(k2_lang, "_chat", boom)
    assert k2_lang.style_head_en("测试书") == _STYLE["style_prompt_head"]   # 退中文原串
    assert k2_lang.character_policy_en("测试书") == ""                      # 退空
    assert not book_file.exists()                                           # 一次失败不落盘


def test_corrupt_or_foreign_file_is_ignored(monkeypatch, tmp_path):
    calls = _fresh(monkeypatch, tmp_path)
    _assets(tmp_path).mkdir(parents=True, exist_ok=True)
    (_assets(tmp_path) / f"k2_en_{shots_mod._safe('测试书')}.json").write_text(
        "{not json", encoding="utf-8")
    assert k2_lang.thesis_en("测试书", "梯子靠对墙").startswith("EN-1-")
    # 结构不对的合法 JSON 同样当空
    (_assets(tmp_path) / f"k2_en_{shots_mod._safe('测试书')}.json").write_text(
        json.dumps({"v": k2_lang._CACHE_VER, "en": "不是字典"}), encoding="utf-8")
    _restart()
    k2_lang.thesis_en("测试书", "地基没打")
    assert calls["n"] == 2


def test_char_look_round_trips_as_tuple(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path)
    seen = {"n": 0}

    def fake_chat_json(*_a, **_k):
        seen["n"] += 1
        return {"name_en": "Lao Tan", "look_en": "a middle-aged man in a red windbreaker"}
    monkeypatch.setattr(_llm, "chat_json", fake_chat_json)
    a = k2_lang.char_look_en("老谭", "中年男性，穿深红色冲锋衣")
    assert a == ("Lao Tan", "a middle-aged man in a red windbreaker") and seen["n"] == 1
    _restart()
    b = k2_lang.char_look_en("老谭", "中年男性，穿深红色冲锋衣")
    assert b == a and isinstance(b, tuple) and seen["n"] == 1   # JSON list → tuple


def test_character_policy_cached_by_stripped_text(monkeypatch, tmp_path):
    calls = _fresh(monkeypatch, tmp_path)
    monkeypatch.setattr(h3, "character_policy", lambda bt: POLICY)
    a = k2_lang.character_policy_en("测试书")
    assert a.startswith("EN-1-")
    _restart()
    assert k2_lang.character_policy_en("测试书") == a and calls["n"] == 1
    # 圣经改了纪律 → 文本变 → 重译 (mtime 守卫之外的第二道失译)
    monkeypatch.setattr(h3, "character_policy", lambda bt: POLICY + "服装细节到位。")
    _restart()
    assert k2_lang.character_policy_en("测试书").startswith("EN-2-") and calls["n"] == 2
