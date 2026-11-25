"""conftest.py for digital_human pytest discovery.

Adds the scripts/ directory to sys.path so `import tts_client` works
without installing the package. Also exposes shared fixtures.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# digital_human/scripts/tts_client.py is importable as `tts_client`
_SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))


@pytest.fixture(scope="session", autouse=True)
def _load_app_config():
    """会话级加载 app config (config/app.yaml)。

    get_config() 未加载即 RuntimeError — 全量跑时靠前序测试的导入副作用碰巧
    加载, 单跑子集即炸 (2026-09-04 实证)。此处显式加载, 测试不再依赖顺序。
    """
    try:
        from app.config import load_config, set_config

        set_config(load_config())
    except Exception:
        pass  # 配置异常不阻断收集; 需要配置的测试自会暴露
    yield


@pytest.fixture(autouse=True)
def _k2_en_disk_cache_off(monkeypatch):
    """1125 书级 EN 串落盘缓存: 测试里的假译文不许写进真实 `_资产/`。

    落盘层上线当天 tests 跑一遍就在产线目录留下假译文 (k2_en_通用.json) — 下次
    真渲染若 sha 撞上 = 假英文进提示词。专测落盘的 test_k2_lang_disk_cache 自己
    把真函数换回来。"""
    try:
        from app.services.anim_pipeline import k2_lang
    except Exception:  # noqa: BLE001 — 该测试不碰 K2 翻译层
        return
    monkeypatch.setattr(k2_lang, "_disk_all", lambda book_title: {})
    monkeypatch.setattr(k2_lang, "_disk_put", lambda *a, **k: None)