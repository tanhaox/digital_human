# -*- coding: utf-8 -*-
"""v3 八页线路由 (/api/anim/v3) — 1105 双轨 V0 骨架, 1112 双轨令作废后 v3 为唯一线.

选线闸: pipeline_line() 恒 "v3" (1112) — _line_gate 首查成为防回潮死守卫, 理论不可达。
job/同集互斥/取消/SSE/台账全复用 anim_service.start_phase (零新机制)。
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from pathlib import Path
from typing import Any

from app.services import anim_service
from app.services.anim_pipeline import v3_pipeline
from app.services.anim_pipeline.config import pipeline_line

import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/anim/v3", tags=["anim-v3"])

_V3_PHASES = ("v3_triage", "v3_arcs", "v3_shots", "v3_direct", "v3_k2", "v3_redo", "v3_h3", "v3_stamp")


def _line_gate(book_title: str, ep: int | None = None) -> None:
    if pipeline_line(book_title) != "v3":
        raise HTTPException(
            status_code=409,
            detail=f"《{book_title}》 未开通 v3 线 — 1112 双轨令作废后恒 v3, "
            "此 409 理论不可达; 若见此错 = pipeline_line 被回退, 查 git blame")
    if ep is not None:
        # 源稿指纹闸 (1109): POST 变更操作一律拒老快照 (GET 不拒 — 页面要能开才能看见警告)
        from app.services.anim_pipeline.v3_pipeline import script_stale
        if script_stale(book_title, ep):
            raise HTTPException(
                status_code=409,
                detail="稿件已改 — ① 分诊快照是老稿, ②-⑧ 全链过期; "
                       "请回 ① 文稿分诊页重跑 (改稿=源头, 下游重生成)")


@router.get("/line/{book_id}")
def v3_line(book_id: str):
    """书级选线查询 (讲书页入口分流用, 无需集号)。"""
    try:
        from app.services.anim_pipeline.planner import resolve_book
        from app.services.anim_pipeline.config import load
        _, book_title = resolve_book(load().db_path, book_id)
    except Exception as exc:  # noqa: BLE001 — 解析失败按 v2 (fail-open, 入口不炸)
        raise HTTPException(status_code=404, detail=str(exc))
    return {"line": pipeline_line(book_title), "book_title": book_title}


@router.get("/ep/{book_id}/{ep}/state")
def v3_state(book_id: str, ep: int):
    """v3 线状态: 选线 + 八页放行闸 (轨/页锁数据源)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    line = pipeline_line(book_title)
    gates: dict[str, bool] = {}
    doc_line = None
    if line == "v3":
        from app.services.anim_pipeline import shots as shots_mod
        try:
            doc = shots_mod.load_doc(book_title, ep)
            gates = v3_pipeline.gates_view(doc)
            doc_line = doc.get("v3") or {}
        except FileNotFoundError:
            gates = v3_pipeline.gates_view({})
    # 1106 用户令 (⑤TTS→⑥K2): K2 前置 = 按槽音频包就位 (块数==未屏弃槽数)
    audio_ready = False
    if line == "v3" and gates.get("direct"):
        try:
            from app.services.anim_draft import fetch_episode_audio
            _aud = fetch_episode_audio(book_id, ep)
            _n_slots = sum(1 for s in (doc_line.get("shots") or [])
                           if not s.get("audio_muted"))
            audio_ready = len(_aud.get("files") or []) == _n_slots
        except Exception:  # noqa: BLE001 — 无音频=未就位, 不炸
            audio_ready = False
    running = None
    with anim_service._JOBS_LOCK:
        rj = next((j for j in anim_service._JOBS.values()
                   if j["status"] == "running" and j["book_id"] == book_id
                   and j["ep"] == ep), None)
        if rj:
            running = anim_service._job_view(rj)
    v3d = doc_line or {}
    counts = {"lines": len(v3d.get("lines") or []),
              "arcs": len(v3d.get("arcs") or []),
              "shots": len(v3d.get("shots") or []),
              "cards": len(v3d.get("cards") or []),
              "shot_issues": sum(len(v) for k, v in (v3d.get("shot_issues") or {}).items()
                                 if k != "弧级")}
    script_stale = None
    if line == "v3":
        try:
            from app.services.anim_pipeline.v3_pipeline import script_stale as _stale
            script_stale = _stale(book_id, ep)
        except Exception:  # noqa: BLE001 — 判不了不炸状态页
            script_stale = None
    return {"book_id": book_id, "book_title": book_title, "ep": ep,
            "line": line, "gates": gates,
            "lines_done": bool(v3d.get("lines")),
            "frozen": bool(v3d.get("frozen_at")),
            "audioReady": audio_ready,
            "script_stale": script_stale,
            "counts": counts,
            "running_job": running}


class PhaseStartBody(BaseModel):
    only: list[str] = []            # 单镜重掷 (v3_k2/v3_h3) / 列队重做 (v3_redo)
    to_image: bool = False          # v3_redo: 到生图停 (默认自动过审)
    to_video: bool = False          # v3_redo: ⑧页列队重做 — 重设计→生图→生视频全链
    note: str = ""                  # v3_redo: 重做原因 (带进重设计提示)
    retry_failed: bool = False      # v3_h3: 连败镜重试 (换 h3_seed)
    redo_k2: bool = False           # v3_h3 点名重掷全链: 先 K2 同句换seed重生再视频 (批A-6)


@router.post("/ep/{book_id}/{ep}/{phase}")
def v3_start(book_id: str, ep: int, phase: str, body: PhaseStartBody | None = None):
    """启动 v3 相位 job (复用 start_phase: 同集闸/台账/SSE 全继承)。"""
    if phase not in _V3_PHASES:
        raise HTTPException(status_code=422, detail=f"未知 v3 相位: {phase} (可选 {_V3_PHASES})")
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    # 1212 死锁修: 稿件改后 ① 分诊必须能重跑 — run_phase 层本就豁免 triage
    # (v3_pipeline.run_phase), 路由层漏豁免 → 指纹旧时 ① 的启动 POST 自身 409,
    # 用户永远回不去 ① (高效能 ep4 重生成实锤)。仅 v3_triage 豁免 stale 查, ②-⑧ 照拒。
    _line_gate(book_title, ep if phase != "v3_triage" else None)
    only = set(body.only) if (body and body.only) else None
    if only and phase not in ("v3_k2", "v3_redo", "v3_h3"):
        raise HTTPException(status_code=422, detail="only 仅支持 v3_k2/v3_redo")
    kw = {"only": only}
    if phase == "v3_h3":
        kw["retry_failed"] = bool(body and body.retry_failed)
        kw["redo_k2"] = bool(body and body.redo_k2)
    if phase == "v3_redo":
        kw["to_image"] = bool(body and body.to_image)
        kw["to_video"] = bool(body and body.to_video)
        if body and body.note:
            kw["note"] = str(body.note)[:200]
    try:
        return anim_service.start_phase(book_id, ep, phase, **kw)
    except anim_service.AnimBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


# ── ① 文稿分诊 (V1) ────────────────────────────────────────────────────

def _load_v3_doc(book_title: str, ep: int) -> dict:
    from app.services.anim_pipeline import shots as shots_mod
    return shots_mod.load_doc(book_title, ep)


@router.get("/ep/{book_id}/{ep}/triage")
def v3_triage_get(book_id: str, ep: int):
    """分诊数据源: v3.lines + 路由卡 + 闸态。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    try:
        doc = _load_v3_doc(book_title, ep)
    except FileNotFoundError:
        return {"lines": [], "cards": [], "gates": {}, "triaged": False, "llm_failed": ""}
    v3 = doc.get("v3") or {}
    return {"lines": v3.get("lines") or [], "cards": v3.get("cards") or [],
            "gates": v3_pipeline.gates_view(doc),
            "triaged": bool(v3.get("lines")),
            "edited": bool(v3.get("lines_edited")),   # ① 页有手改 — 重新分诊会覆盖
            "llm_failed": str(v3.get("llm_failed") or "")}  # 1222 三刀: LLM 层降级红条


class TriageSaveBody(BaseModel):
    lines: list[dict[str, Any]] = []


# ── ② 立意 (V2) ─────────────────────────────────────────────────────────

class ArcSaveBody(BaseModel):
    arcs: list[dict[str, Any]] = []


@router.get("/ep/{book_id}/{ep}/concept")
def v3_concept_get(book_id: str, ep: int):
    """立意数据源: v3.arcs + hints/issues + 按弧分组的稿行 + 闸态。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    try:
        doc = _load_v3_doc(book_title, ep)
    except FileNotFoundError:
        return {"arcs": [], "hints": [], "issues": [], "gates": {}, "ready": False}
    v3 = doc.get("v3") or {}
    arcs = v3.get("arcs") or []
    lines = v3.get("lines") or []
    by_arc: dict[str, list[dict]] = {}
    for a in arcs:
        by_arc[a["arc_id"]] = [
            {"no": ln["no"], "text": ln["text"], "mode": ln["mode"]}
            for ln in lines if a["no_start"] <= ln["no"] <= a["no_end"]
            and str(ln.get("text") or "").strip()]
    return {"arcs": arcs, "hints": v3.get("arc_hints") or [],
            "issues": v3.get("arc_issues") or [],
            "lines_of_arc": by_arc,
            "gates": v3_pipeline.gates_view(doc),
            "ready": bool(arcs)}


@router.post("/ep/{book_id}/{ep}/concept/fill-worlds")
def v3_concept_fill_worlds(book_id: str, ep: int):
    """系统自查自补: 叙事/书证/人设弧缺「视觉世界」→ LLM 定点补全 (用户令: 不甩给人)。"""
    from app.services.anim_pipeline.v3_pipeline.arcs import (fill_missing_worlds,
                                                             missing_worlds)
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        arcs = v3.get("arcs") or []
        n = fill_missing_worlds(arcs, v3.get("lines") or [], book_title, ep)
        if n:
            from app.services.anim_pipeline import shots as shots_mod
            shots_mod.save(doc)
    return {"filled": n, "remaining": len(missing_worlds(arcs))}


class ShotSaveBody(BaseModel):
    shots: list[dict[str, Any]] = []
    cards: list[dict[str, Any]] | None = None


@router.get("/ep/{book_id}/{ep}/shots")
def v3_shots_get(book_id: str, ep: int):
    """分镜文字数据源: v3.shots + cards + issues + 按镜分组的句 + 闸态。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    try:
        doc = _load_v3_doc(book_title, ep)
    except FileNotFoundError:
        return {"shots": [], "cards": [], "arcs": [], "issues": {}, "gates": {},
                "ready": False}
    v3 = doc.get("v3") or {}
    lines = {ln["no"]: ln for ln in (v3.get("lines") or [])}
    shots = v3.get("shots") or []
    for s in shots:
        s["sents"] = [{"no": no, "text": str(lines.get(no, {}).get("text") or "")}
                      for no in s.get("line_refs") or [] if no in lines]
    cards = v3.get("cards") or []
    # 弧元信息随包下发: ③页按弧分块要显示 型/行号段/视觉世界 (缺失=写手无世界可继承, 要显形)
    # 1125 B/C: 叙事弧的「戏」(节拍/转折/站位/观众先知/建议建卡) 随包 — ③④ 页按节拍显示
    arcs = [{k: a.get(k) for k in ("arc_id", "type", "mode", "no_start", "no_end",
                                   "line_count", "est_s", "world", "metaphor",
                                   "beats", "turn_no", "geography", "audience_first",
                                   "cast_wanted")}
            for a in (v3.get("arcs") or [])]
    # ④ 导演: 已填数据 + 景别预填 + 词表 (单一事实源 → UI 与 H3 壳同表)
    from app.services.anim_pipeline.v3_pipeline import shots as v3_shots_mod
    from app.services.anim_pipeline.v3_pipeline.shots import suggest_size
    from app.services.anim_pipeline.v3_pipeline.beats import shot_beat
    from app.services.anim_pipeline.v3_pipeline import direct as v3_direct
    direct = v3.get("direct") or {}
    _arc_of = {str(a.get("arc_id") or ""): a for a in (v3.get("arcs") or [])}
    for s in shots:
        d = direct.get(str(s["sid"]))
        s["direct"] = d
        s["size_guess"] = suggest_size(s.get("keyframe_zh"))
        s["beat"] = shot_beat(s.get("line_refs"),
                              _arc_of.get(str(s.get("arc_id") or "")))
    return {"shots": shots, "cards": cards, "arcs": arcs,
            "cam_defs": v3_direct.CAM_DEFS,
            "sizes": v3_direct.SIZES, "no_move": list(v3_direct.NO_MOVE),
            "min_move_slot_s": v3_direct.MIN_MOVE_SLOT_S,
            "issues": v3.get("shot_issues") or {},
            "direct_issues": v3.get("direct_issues") or {},
            "warnings": v3.get("shot_warnings") or [],
            "slot_overs": [{"sid": s.get("sid"), "est_s": s.get("est_s")}
                           for s in shots
                           if float(s.get("est_s") or 0) > v3_shots_mod.SLOT_MAX_S],
            "script_stale": v3_pipeline.script_stale(book_title, ep),
            "gates": v3_pipeline.gates_view(doc), "ready": bool(shots)}


class CardRenderBody(BaseModel):
    cid: str
    size: str = "wide"


@router.get("/ep/{book_id}/{ep}/shots/card/{name}")
def v3_card_image(book_id: str, ep: int, name: str):
    """配图预览 (卡片图在 data/l0/{书名}/cards/, 不在 ep 目录 → 专用端点)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    from app.services.jy_draft_service.quote_card import cards_dir
    safe = name.replace("/", "").replace("\\", "").replace("..", "")
    p = cards_dir(book_title) / f"{safe}.png"
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"图不存在: {safe}")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


class CardDiagramBody(BaseModel):
    cid: str


@router.post("/ep/{book_id}/{ep}/shots/card/diagram")
def v3_card_diagram(book_id: str, ep: int, body: CardDiagramBody):
    """图示补全: 按本条弧整段原文重画结构 (跨行清单漏项是机制问题, 系统自己补)。"""
    from app.services.anim_pipeline.v3_pipeline.shots import complete_diagram
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        card = next((c for c in (v3.get("cards") or [])
                     if str(c.get("cid")) == body.cid), None)
        if not card:
            raise HTTPException(status_code=404, detail=f"card 不存在: {body.cid}")
        ok = complete_diagram(card, v3.get("lines") or [], v3.get("arcs") or [],
                              book_title, ep)
        if ok:
            from app.services.anim_pipeline import shots as shots_mod
            shots_mod.save(doc)
    return {"ok": ok, "cid": body.cid, "diagram": card.get("diagram")}


@router.post("/ep/{book_id}/{ep}/shots/card/render")
def v3_card_render(book_id: str, ep: int, body: CardRenderBody):
    """配图渲染: HTML 模板 + Playwright 截图 (复用封面视觉体系, 零 GPU)。

    用户令: 配图不走 ComfyUI (AI 画不了精确中文排版) — 产物落
    data/l0/{书名}/cards/, 装配钉图时按图名取 (anim_draft quote_img 轨)。
    """
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        cards = v3.get("cards") or []
        card = next((c for c in cards if c.get("cid") == body.cid), None)
        if not card:
            raise HTTPException(status_code=404, detail=f"卡不存在: {body.cid}")
        # 清单类: 把卡文字按标点拆成条目 (最多 5 条)
        import re as _re
        _KIND_OF_STYLE = {"quote": "金句", "event": "结论", "list": "总结",
                          "title": "标题", "img": "提示"}
        kind = str(card.get("kind") or _KIND_OF_STYLE.get(str(card.get("style")), "总结"))
        text = str(card.get("text") or "").strip()
        if kind in ("提示", "总结", "清单"):
            parts = [p.strip() for p in _re.split(r"[；;。\n]", text) if p.strip()]
            lines = parts[:5] or [text]
            title = parts[0][:14] if parts else text[:14]
            if len(parts) > 1:
                lines = parts[1:5] or parts[:1]
        else:
            title, lines = text[:20], [text]
        from app.services.anim_pipeline.v3_pipeline.card_render import (render_card,
                                                                       render_diagram)
        from app.services.anim_pipeline.v3_pipeline.shots import sanitize_diagram
        from app.services.jy_draft_service.quote_card import cards_dir
        # 文件名用 ASCII (实锤: 中文名在 URL 里需编码, 预览/跨端不稳)
        safe = f"v3_{body.cid}"
        out = cards_dir(book_title) / f"{safe}.png"
        _dg = sanitize_diagram(card.get("diagram") or {}, budget=[14], max_children=14)
        try:
            if _dg and _dg.get("children"):
                render_diagram(_dg, out, size=body.size)   # 脑图/流程图
            else:
                render_card(kind, title, lines, out, size=body.size)   # 文字版式
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"渲染失败: {exc}")
        card["image"] = safe          # 装配钉图按此名取 data/l0/{书名}/cards/{safe}.png
        card["image_file"] = out.name
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"cid": body.cid, "image": safe, "path": str(out), "rendered": True,
            "layout": "diagram" if (_dg and _dg.get("children")) else "text"}


@router.post("/ep/{book_id}/{ep}/shots/autocards")
def v3_shots_autocards(book_id: str, ep: int):
    """一键建卡: 把 ① 分诊给出的建议 (金句/清单/配图/书证/事件) 全部转成大字卡。

    等同在 ① 页逐条点「采纳」— 让 ③ 页零卡时不必回 ① 手工点。
    """
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    from app.services.anim_pipeline.v3_pipeline.shots import CARD_OF_SUGG, build_cards
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        n = 0
        for ln in v3.get("lines") or []:
            for sug in ln.get("suggs") or []:
                k = str(sug.get("kind") or "")
                if k not in CARD_OF_SUGG:
                    continue
                ad = ln.setdefault("adopted", [])
                if k not in ad:
                    ad.append(k)
                    n += 1
        cards = build_cards(v3, v3.get("shots") or [])
        v3["cards"] = cards
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"added": n, "cards": len(cards)}


@router.post("/ep/{book_id}/{ep}/shots/fix")
def v3_shots_fix(book_id: str, ep: int):
    """一键合规: 文字载体 → 就地写成「空白XX」(确定性改写)。

    1105 用户令: v3 停用图内字通道 (上屏字走剪映卡/图示 PNG), 所以不再申报
    in_image_text — 载体只能写成空白或换陈设。量词/的 后面才敢插「空白」
    (几张便签→几张空白便签); 「手机屏幕」这类不出量词的返回待人工。
    终态词属语义改写, 不自动动刀。
    """
    from app.services.anim_pipeline.v3_pipeline.shots import (blankify_carriers,
                                                              has_blocking_issues,
                                                              merge_case_issues,
                                                              strip_quoted_labels,
                                                              text_layer_issues)
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        shots = list(v3.get("shots") or [])
        cur_issues = v3.get("shot_issues") or {}
        fixed, manual = blankify_carriers(shots, cur_issues)
        f2, m2 = strip_quoted_labels(shots, cur_issues)   # 引号标签/申报注释就地删
        fixed += [x for x in f2 if x not in fixed]
        manual += m2
        issues = text_layer_issues(shots, book_title=book_title)  # 1109 令53: 圣经名入判定
        merge_case_issues(issues, shots, v3.get("arcs"))  # 1125 C: 案例弧出口闸
        v3["shot_issues"] = issues
        v3.setdefault("gates", {})["shots"] = not has_blocking_issues(issues)
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"fixed": len(fixed), "fixed_sids": fixed, "manual": manual,
            "issues": issues, "gate": not has_blocking_issues(issues)}


class FixTextBody(BaseModel):
    sids: list[str] = []


@router.post("/ep/{book_id}/{ep}/shots/fix_text")
def v3_shots_fix_text(book_id: str, ep: int, body: FixTextBody):
    """一键修 (1109 用户令: 质检问题必须给解法): LLM 按问题清单定点重写画面句.

    空镜搁笔/人物残留/载体/终态词/运镜词/引号/长度 — 保场景保构图最小改动,
    仍带问题的镜带反馈补投一次。放行冻结 (已进 ④ 英化) 后禁改。
    """
    from app.services.anim_pipeline.v3_pipeline.shots import fix_shot_text
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        if (doc.get("v3") or {}).get("frozen_at"):
            raise HTTPException(status_code=409, detail="已放行冻结 — 改稿先重跑 ③")
        r = fix_shot_text(doc, body.sids, book_title=book_title)
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return r


class SplitSlotBody(BaseModel):
    sid: str = ""


@router.post("/ep/{book_id}/{ep}/shots/split_slot")
def v3_shots_split_slot(book_id: str, ep: int, body: SplitSlotBody):
    """超限槽一键拆行 (1109 用户令): 槽长>15s → 祸源口播行按标点对半拆 →
    重装包 (未受影响镜原句保留) → 新槽画面句 LLM 补 → 下游作废清戳。"""
    from app.services.anim_pipeline.v3_pipeline.shots import split_slot_line
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        try:
            r = split_slot_line(doc, body.sid, book_title=book_title)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return r


@router.post("/ep/{book_id}/{ep}/shots/split_all")
def v3_shots_split_all(book_id: str, ep: int):
    """全部超标槽一次性拆行 (1112 用户令: 逐槽点太麻烦): 收全部 >15s 槽的
    祸源行 → 一轮批量对半拆+重装包+LLM 补 (一轮一次调用) → 半行仍超限
    (原行 150+ 字) 自动续拆至全部 ≤15s; 无可拆标点/品牌镜点名报告不静默。"""
    from app.services.anim_pipeline.v3_pipeline.shots import split_all_slots
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        r = split_all_slots(doc, book_title=book_title)
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return r


class DirectSaveBody(BaseModel):
    direct: dict[str, dict[str, Any]] = {}      # {sid: {size, cam{kind,dir,amp,speed}, motion, light}}


def _live_direct(direct: dict[str, dict[str, Any]]) -> bool:
    """1125 废镜闸/雷同闸只查新规则下产出的条目 (带非空 task = 1125 之后的 ④ 产出);
    存量集的旧条目 (无 task; 手改保存会补空串) 不受新闸扰动。"""
    return any(str((d or {}).get("task") or "") for d in direct.values())


@router.post("/ep/{book_id}/{ep}/direct/save")
def v3_direct_save(book_id: str, ep: int, body: DirectSaveBody):
    """保存 ④ 导演参数 (UI 手改或生成结果): 固化执行参数 + 复检 + 闸态。"""
    from app.services.anim_pipeline.v3_pipeline import direct as v3_direct
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        shots = {s["sid"]: s for s in (v3.get("shots") or [])}
        merged = dict(v3.get("direct") or {})
        arc_of = {str(a.get("arc_id") or ""): a for a in (v3.get("arcs") or [])}
        for sid, d in body.direct.items():
            if sid in shots and d:
                old = merged.get(sid) or {}          # 旧条目 (下一行即被替换, 先取)
                old_en = str(old.get("motion_en") or "")
                old_light = str(old.get("light_en") or "")
                c = d.get("cam") or {}
                merged[sid] = {"size": str(d.get("size") or "中景"),
                               "cam": v3_direct.law_cam({
                                   "kind": str(c.get("kind") or "固定"),
                                   "dir": str(c.get("dir") or ""),
                                   "amp": str(c.get("amp") or ""),
                                   "speed": str(c.get("speed") or "")}),
                               "motion": str(d.get("motion") or "")[:120],
                               "light": str(d.get("light") or "")[:80]}
                if old_en:      # 已英文化的镜: 手改只动 cam/中文域, 英译不丢
                    merged[sid]["motion_en"] = old_en
                if old_light:   # 批4 光影槽同款保真 (手改不清 light_en)
                    merged[sid]["light_en"] = old_light
                # 1125 v3 导演改造 D: 戏字段不丢 — beat 以弧节拍为准重算 (行没变则
                # 不变); task/performance 手改默认沿用, 页面传了才改
                _sh = shots[sid]
                merged[sid]["beat"] = v3_direct.shot_beat(
                    _sh.get("line_refs"), arc_of.get(str(_sh.get("arc_id") or ""))) \
                    or str(old.get("beat") or "")
                merged[sid]["task"] = v3_direct._norm_task(d.get("task")) \
                    or str(old.get("task") or "")
                merged[sid]["performance"] = (
                    str(d.get("performance") or "").strip()[:120]
                    if d.get("performance") is not None
                    else str(old.get("performance") or ""))
        # 执行参数随镜固化 (步数/工位/英文句 — 程序独占, LLM 无感)
        v3_direct.clamp_move_slots(merged, list(shots.values()))   # 1109: 超10s运镜强制降固定
        for sid, d in merged.items():
            sh = shots.get(sid)
            if sh and d:
                d["steps"] = v3_direct.steps_for(sh)
                d["station"] = v3_direct.station_for(d.get("cam"))
                d["clause"] = v3_direct.cam_clause(d.get("cam"),
                                                   str(d.get("motion_en") or ""))
        issues = v3_direct.validate(merged, list(shots.values()), v3.get("arcs") or [],
                                    live=_live_direct(merged))
        v3["direct"] = merged
        v3["direct_issues"] = issues
        blocking = v3_direct.has_blockers(issues)   # 1223: 提示级不拦闸
        v3.setdefault("gates", {})["direct"] = not blocking and len(merged) >= len(shots)
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"saved": len(merged), "issues": issues,
            "gate": v3["gates"]["direct"]}


class DirectRerollBody(BaseModel):
    sid: str
    rounds: int = 1   # 1223: 一键收敛 — 该镜连掷至自身拦截清零 (夹 [1,4]); 单镜 ↻ 默认 1


@router.post("/ep/{book_id}/{ep}/direct/reroll")
def v3_direct_reroll(book_id: str, ep: int, body: DirectRerollBody):
    """④ 单镜重掷: 只重生成该镜四元组 (一镜一批, 便宜), 固化执行参数后返回。
    1223: rounds>1 时连掷 — 每掷完即复检该镜, 清零提前停 (ep6 实锤: 单掷收敛率
    ~55%, 18 镜要点 4 轮; 连掷 3 轮一把收干净, 只译终版不重复烧翻译)。"""
    from app.services.anim_pipeline.v3_pipeline import direct as v3_direct
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        shots = v3.get("shots") or []
        _line_of = {ln["no"]: ln for ln in (v3.get("lines") or [])}
        _arcs = v3.get("arcs") or []
        rounds = max(1, min(4, int(body.rounds or 1)))
        d = None
        merged: dict[str, Any] = {}
        for _attempt in range(rounds):
            d = v3_direct.reroll_one(shots, _arcs, body.sid, line_of=_line_of)
            if not d:
                raise HTTPException(status_code=422, detail=f"镜不存在或未产出: {body.sid}")
            for k in ("steps", "station", "clause"):
                d.pop(k, None)
            merged = dict(v3.get("direct") or {})
            merged[body.sid] = d
            v3_direct.clamp_move_slots(merged, shots)   # 1109: 单镜重掷同守 10s 物理限
            v3["direct"] = merged
            # 1125: 单镜重掷同守相邻景别 — 批跑末尾的确定性换档 (direct._fix_adjacency)
            # 单镜路此前漏了: 重掷镜只看自己, 掷完与前一镜同景别 (ep4 s14/s17/s24/s47 实锤)
            v3_direct._fix_adjacency(merged, shots)
            _issues = v3_direct.validate(merged, shots, _arcs, live=True)
            if not _issues.get(body.sid):
                break               # 该镜已清零 — 后续轮省掉
        # 批5: 重掷后单镜重译 — 只译终版 (轮内不重复烧翻译)
        from app.services.anim_pipeline.v3_pipeline.redo import retranslate
        retranslate(doc, [body.sid])
        d["steps"] = v3_direct.steps_for(next(s for s in shots if s["sid"] == body.sid))
        d["station"] = v3_direct.station_for(d.get("cam"))
        d["clause"] = v3_direct.cam_clause(d.get("cam"),
                                           str(d.get("motion_en") or ""))
        v3["direct_issues"] = v3_direct.validate(merged, shots, v3.get("arcs") or [],
                                                 live=_live_direct(merged))
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"sid": body.sid, "direct": d, "issues": v3["direct_issues"],
            "rounds": _attempt + 1}


class RetranslateBody(BaseModel):
    sids: list[str] = []


@router.post("/ep/{book_id}/{ep}/direct/retranslate")
def v3_direct_retranslate(book_id: str, ep: int, body: RetranslateBody):
    """④ 定点补译 (1125): 按镜只重译 keyframe_en / motion_en / light_en。

    ⑥ 词表闸打回「词表 zh 已入画而 en 未入译」时指路「④ 页补译」, 但此前补译
    只挂在单镜重掷上 (为改一个译词要重掷整镜导演参数, EP4 s10/s33 实锤)。
    画面句与导演参数不动, 冻结戳不摘。"""
    from app.services.anim_pipeline.v3_pipeline.redo import retranslate
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        known = {str(s["sid"]) for s in (v3.get("shots") or [])}
        sids = [str(x) for x in body.sids if str(x) in known][:50]
        if not sids:
            raise HTTPException(status_code=422, detail="镜号不存在")
        n = retranslate(doc, sids)
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"sids": sids, "translated": n}


class CamClauseItem(BaseModel):
    sid: str = ""
    cam: dict[str, Any] = {}
    motion_en: str = ""


class CamClauseBody(BaseModel):
    items: list[CamClauseItem]


@router.post("/cam_clause")
def v3_cam_clause(body: CamClauseBody):
    """④ 页运镜句预览单源 (1107 批1): 四要素装配只在 direct.cam_clause 一家,
    前端平行实现退役 — 与 ⑥ 拼合/⑧ 注入同句同源。"""
    from app.services.anim_pipeline.v3_pipeline import direct as v3_direct
    return {"clauses": {it.sid or str(i): v3_direct.cam_clause(it.cam, it.motion_en)
                        for i, it in enumerate(body.items)}}


@router.post("/ep/{book_id}/{ep}/direct/finalize")
def v3_direct_finalize(book_id: str, ep: int):
    """④ 放行动作: 英文化批 (ID-131) + 冻结戳 (③④ 此后转只读)。幂等。"""
    from app.services.anim_pipeline.v3_pipeline import direct as v3_direct
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        try:
            out = v3_direct.finalize(doc)
        except SystemExit as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return out


# ── ⑤ K2 批生图 (V6 薄壳) ─────────────────────────────────────────────

@router.get("/ep/{book_id}/{ep}/k2")
def v3_k2_get(book_id: str, ep: int):
    """⑤ 数据源: 每镜 k2 状态 (image/status/seed/text_suspect) + 闸态。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    try:
        doc = _load_v3_doc(book_title, ep)
    except FileNotFoundError:
        return {"shots": [], "gates": {}, "frozen": False, "ready": False}
    v3 = doc.get("v3") or {}
    direct = v3.get("direct") or {}
    r_flags = anim_service._load_review_flags(book_title, ep)  # 1108 R 标 (v2 机制 v3 继承)
    out = []
    for s in (v3.get("shots") or []):
        k2s = s.get("k2") or {}
        d = direct.get(s["sid"]) or {}
        img = k2s.get("image")
        # image_url 由后端算 (实锤: 品牌图在 ep 目录之外 ../../_资产/, /file/ 按
        # 路径安全 404 → 品牌镜显示未出图)
        if img and s.get("brand_card"):
            url = f"/api/anim/v3/ep/{book_id}/{ep}/k2/brand-image"
        elif img:
            url = f"/api/anim/ep/{book_id}/{ep}/file/{img}"
        else:
            url = None
        out.append({"sid": s["sid"], "est_s": s.get("est_s"),
                    "size": d.get("size"), "cam": (d.get("cam") or {}).get("kind"),
                    "brand": bool(s.get("brand_card")),
                    "muted": bool(s.get("audio_muted")),
                    "image": img, "image_url": url,
                    "status": k2s.get("status") or "planned",
                    "seed": k2s.get("seed"), "suspect": bool(k2s.get("text_suspect")),
                    "error": k2s.get("error"),
                    # 1108 v2 机制继承: R 标 (列队重做待复查) + 生图次数 (镜级计数,
                    # redo 清 k2 键不清它 → 跨重做累计)
                    "redo_review": s["sid"] in r_flags,
                    "runs": int(s.get("k2_runs") or 0)})
    return {"shots": out, "gates": v3_pipeline.gates_view(doc),
            "frozen": bool(v3.get("frozen_at")), "ready": bool(out)}


class K2ApproveBody(BaseModel):
    sids: list[str] = []
    all: bool = False


@router.get("/ep/{book_id}/{ep}/k2/brand-image")
def v3_k2_brand_image(book_id: str, ep: int):
    """品牌镜首帧 = 书级品牌 keyframe (在 _资产/ 目录, ep 目录之外, 专用端点取)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    from app.services.anim_pipeline import brand as brand_mod
    from app.services.anim_pipeline import shots as shots_mod
    from pathlib import Path as _P
    p = shots_mod.ep_dir(book_title, ep) / brand_mod.resolve(book_title, ep, "keyframe")
    if not p.exists():
        raise HTTPException(status_code=404, detail="品牌 keyframe 不存在 — 先跑品牌卡")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


@router.get("/ep/{book_id}/{ep}/h3/brand-video")
def v3_h3_brand_video(book_id: str, ep: int):
    """品牌镜定稿视频 (1106 用户实锤: ⑧ 页品牌卡无播放键) — 资产在 _资产/
    目录外, /file/ 拦穿越, 仿 brand-image 专用端点取。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    from app.services.anim_pipeline import brand as brand_mod
    from app.services.anim_pipeline import shots as shots_mod
    from pathlib import Path as _P
    p = shots_mod.ep_dir(book_title, ep) / brand_mod.resolve(book_title, ep, "video")
    if not p.exists():
        raise HTTPException(status_code=404, detail="品牌定稿视频不存在 — 先跑品牌卡")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


@router.post("/ep/{book_id}/{ep}/k2/approve")
def v3_k2_approve(book_id: str, ep: int, body: K2ApproveBody):
    """⑤ 人检过审: img_done → approved (v2 语义, v3 命名空间)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        n = 0
        cleared: list[str] = []
        flags = anim_service._load_review_flags(book_title, ep)  # 1108 R 标: 过审即消
        for s in (v3.get("shots") or []):
            k2s = s.get("k2") or {}
            want = body.all or s["sid"] in body.sids
            if want and k2s.get("status") == "img_done":
                k2s["status"] = "approved"
                n += 1
                if flags.pop(s["sid"], None) is not None:
                    cleared.append(s["sid"])
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    if cleared:
        anim_service._save_review_flags(book_title, ep, flags)
    return {"approved": n, "review_cleared": cleared}


@router.post("/ep/{book_id}/{ep}/reviewed/{sid}")
def v3_shot_viewed(book_id: str, ep: int, sid: str):
    """1108 R 标清除 (v2 viewed 语义): 用户打开看过该镜 → 撤「重做待复查」标。

    R 标在独立文件不吃集锁 — 批量任务进行中也能清 (v2 409 死锁教训)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    flags = anim_service._load_review_flags(book_title, ep)
    had = flags.pop(sid, None) is not None
    if had:
        anim_service._save_review_flags(book_title, ep, flags)
    return {"cleared": had}


# ── ⑥ TTS (V6 薄壳: 复用音频线, 只读展示 + 试听 + 深链) ───────────────

@router.get("/ep/{book_id}/{ep}/tts")
def v3_tts_get(book_id: str, ep: int):
    """⑥ 数据源: ep 音频包 (验收/钉选优先) — 复用 anim_draft.fetch_episode_audio。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    from app.services.anim_draft import fetch_episode_audio, AnimNotFound as _ANF
    try:
        audio = fetch_episode_audio(book_id, ep)
    except Exception as exc:  # noqa: BLE001 — 无音频不炸页
        # 1118 B 刀: 无包期间也回 job_id (episode.audio_job_id 在 generate 即钉,
        # anim_v3.py:973) — 首轮合成中 fetch 必抛异常, 此前响应缺 job_id,
        # 页面刷新后恢复轮询 (tts.js resumePoll) 无从下手。
        _jid = None
        try:
            from contextlib import closing as _closing2   # _closing 到下方才导入, 此处自备
            from app.database import get_session_maker as _gsm2
            from app.models.book import Episode as _EP
            with _closing2(_gsm2()()) as _db:
                _ep = (_db.query(_EP)
                       .filter(_EP.book_id == book_id, _EP.ep_index == ep).first())
                _jid = _ep.audio_job_id if _ep else None
        except Exception:  # noqa: BLE001 — 兜底信息缺不炸页
            _jid = None
        return {"has_audio": False, "reason": str(exc)[:200], "blocks": [],
                "job_id": _jid}
    blocks = [{"i": i, "id": b.get("id"), "seg": bool(b.get("segment_id")),
               "text": str(b.get("text") or "")[:120],
               "dur_s": b.get("dur_s"), "file": str(b.get("file") or "")}
              for i, b in enumerate(audio.get("files") or [])]
    # 完整段落 (full_paragraph.wav): fetch_episode_audio 按时间轴纯度剔除它,
    # 这里单独回传试听信息 (combined 行 = 无 segment_id 的 AudioFile)
    import wave as _w
    from contextlib import closing as _closing
    from app.database import get_session_maker as _gsm
    from app.models import AudioFile as _AF
    combined = None
    try:
        with _closing(_gsm()()) as db:
            row = (db.query(_AF)
                   .filter(_AF.audio_job_id == audio.get("job_id"),
                           _AF.segment_id.is_(None),
                           _AF.filename == "full_paragraph.wav").first())
            if row is not None:
                p = Path(row.file_path)
                if p.exists():
                    dur = row.duration or 0
                    if not dur:
                        with _w.open(str(p), "rb") as _wf:
                            dur = _wf.getnframes() / float(_wf.getframerate() or 1)
                    combined = {"dur_s": round(float(dur), 2)}
    except Exception as _exc:  # noqa: BLE001 — 大段信息缺不炸页 (但要留痕)
        import logging as _lg
        _lg.getLogger(__name__).warning("[v3:tts] combined 元数据失败: %s", _exc)
        combined = None
    # 槽状态自愈: 缺块的槽标 audio_muted (屏一块 → 该槽 K2/H3/盖章全跳过)
    from app.services.anim_pipeline.v3_pipeline.tts_slot import sync_muted_slots
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        before = {str(s["sid"]): bool(s.get("audio_muted"))
                  for s in (doc.get("v3") or {}).get("shots") or []}
        muted, drifted, unaligned = sync_muted_slots(doc, blocks)
        _changed = (muted != before) or any(drifted.values())
        if _changed and not unaligned:   # 1108: 未对齐包不落盘 (防屏弃毒标)
            if any(drifted.values()):
                # 1112 根修 (高效能 ep1 实锤「⑤ 启动失败: 稿件已改」): ⑥ ✎改字经
                # _sync_chunk_edit 写 DB 书稿 (0917 第四处), 第五处同步又把 v3.lines
                # 回填音频文本 — 快照与源稿实为同文, 但 source_hash 仍是 ① 老指纹 →
                # 指纹闸永久误拦 ⑤⑦⑧, 与页面承诺「音频在, 不跳过任何工位」直接矛盾。
                # 改字=音频侧精修不是改稿 (tts_slot 既定教义) → 回填即重盖指纹,
                # 快照重新对齐当前源稿。真外部改稿 (拆书侧编辑) 无块漂移不触发, 闸照拦。
                from app.services.anim_pipeline.config import load as _cfg_load
                from app.services.anim_pipeline.planner import fetch_episode
                from app.services.anim_pipeline.v3_pipeline.triage import source_hash
                _row = fetch_episode(_cfg_load().db_path, book_id, ep)
                if _row is not None:
                    doc.setdefault("v3", {})["source_hash"] = source_hash(
                        str(_row.get("script_text") or ""))
                    logger.info("[v3:tts] ⑥ 改字第五处同步: %d 槽回填 + 指纹重盖",
                                sum(1 for v in drifted.values() if v))
            from app.services.anim_pipeline import shots as shots_mod
            shots_mod.save(doc)
    # 块→槽锚匹配 (展示层: 每块标所属槽)
    from app.services.anim_pipeline.v3_pipeline.tts_slot import _anchor
    v3 = doc.get("v3") or {}
    lines = {ln["no"]: ln for ln in (v3.get("lines") or [])}
    slot_anchor = {}
    for s in (v3.get("shots") or []):
        refs = s.get("line_refs") or []
        first = lines.get(refs[0], {}) if refs else {}
        slot_anchor[_anchor(first.get("text"))] = str(s["sid"])
    for b in blocks:
        b["sid"] = slot_anchor.get(_anchor(b.get("text")), "")
    return {"has_audio": True, "job_id": audio.get("job_id"),
            "pinned": bool(audio.get("pinned")), "blocks": blocks,
            "combined": combined, "muted_slots": muted, "drifted_slots": drifted,
            "unaligned": bool(unaligned),
            "n_slots": len((doc.get("v3") or {}).get("shots") or []),
            "total_s": round(sum(float(b.get("dur_s") or 0) for b in blocks), 1)}


@router.get("/ep/{book_id}/{ep}/tts/combined")
def v3_tts_combined(book_id: str, ep: int):
    """⑥ 完整段落试听: full_paragraph.wav (输出目录直取)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    from app.services.anim_draft import fetch_episode_audio
    from pathlib import Path as _P
    audio = fetch_episode_audio(book_id, ep)
    p = _P(str(audio.get("output_dir") or "")) / "full_paragraph.wav"
    if not p.exists():
        raise HTTPException(status_code=404, detail="full_paragraph.wav 不存在 — 先重拼/重生成")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


def _do_tts_then_opening(book_title: str, job_id: str) -> None:
    """⑤ TTS 收尾自补书级开场白 (1118 机制化 A 挂点): 槽音频合成完 IndexTTS2.5
    必在线 — 素材缺则顺手补产 (produce_opening 书级幂等: 缓存/迁移/合成, 每本书
    只真烧一次)。尽力而为: 开场白失败不回写 TTS job 态 (主包完成语义不受扰),
    只留日志; 装配侧双保险 = ⑧ 页缺素材警告 + 一键生成 (B 挂点)。
    (0920 令不破: 装配仍只读素材 — 自补挂 ⑤ TTS 相位, 不挂装配。)
    """
    from app.routers.audio import _do_tts
    _do_tts(job_id)
    try:
        from app.services.anim_draft import _opening_asset_paths, produce_opening
        v1, v2 = _opening_asset_paths(book_title)
        if v1.exists() and v2.exists():
            return                     # 已有 (含并行其他集刚补的) — 零成本短路
        out = produce_opening(book_title)
        logger.info("[v3:tts] %s 书级开场白自补 ✓ (source=%s)", book_title, out.get("source"))
    except Exception as exc:  # noqa: BLE001 — 尽力而为, 不扰主包
        logger.warning("[v3:tts] %s 开场白自补失败 (⑧ 页装配时会再提示): %s", book_title, exc)


@router.post("/ep/{book_id}/{ep}/tts/generate")
def v3_tts_generate(book_id: str, ep: int, background_tasks: BackgroundTasks):
    """⑥ 按槽重生成 TTS (D 刀): 段表按槽重切 → 复用音频线合成 → 钉选新包。

    块[i] ↔ 槽[i] 1:1; 旧包保留 (音频工坊可回钉回滚)。
    """
    from fastapi import BackgroundTasks as _BT  # noqa: F401 — 上面参数已注入
    from contextlib import closing as _closing
    from app.database import get_session_maker as _gsm, db_session as _dbs
    from app.models.book import Episode
    from app.models.content import Script, Voice, Host, AudioJob
    from app.models.roles import Persona
    from app.services.anim_pipeline.v3_pipeline.tts_slot import resegment_by_slots, slot_texts
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    doc = _load_v3_doc(book_title, ep)
    slots = slot_texts(doc)
    if not slots:
        raise HTTPException(status_code=422, detail="未切镜 — 先跑 ③ 分镜文字")
    with _dbs() as db:
        episode = db.query(Episode).filter(
            Episode.book_id == book_id, Episode.ep_index == ep).first()
        if not episode or not episode.script_id:
            # 1112 根修 (高效能 ep1 实锤「本集无产线 script_id」): ⑥ 需要 Script
            # 锚 (AudioJob/segments/音色解析), 但造它的进产线按钮 1109 已从讲书页
            # 撤掉 (TTS 归 v3 ⑤/⑥ 线) — 新书无 UI 路径, 结构性死路。自产自足:
            # preview 语义走 produce 桥 (草稿+有稿即可; 人设吃书记忆
            # input_json.persona_id → 老谭线自动对), 与值得信赖 ep6/7 (draft
            # +script_id) 完全同路径, 不另造第二套造桥逻辑。
            from app.routers.books import ProduceRequest, produce
            produce(book_id, ep, ProduceRequest(preview=True), db)
            db.refresh(episode)
            if not episode or not episode.script_id:
                raise HTTPException(status_code=422, detail="本集无产线 script_id")
        script = db.query(Script).filter(Script.id == episode.script_id).first()
        if not script:
            raise HTTPException(status_code=404, detail="script 不存在")
        # 音色解析 (与 audio.generate_audio 同序: persona → host 默认 → host 首条)
        voice = None
        persona = db.query(Persona).filter(Persona.host_id == script.host_id).first()
        if persona and persona.voice_id:
            voice = db.query(Voice).filter(Voice.id == persona.voice_id).first()
        if not voice and script.host_id:
            host = db.query(Host).filter(Host.id == script.host_id).first()
            if host and host.default_voice_id:
                voice = db.query(Voice).filter(Voice.id == host.default_voice_id).first()
        if not voice and script.host_id:
            voice = db.query(Voice).filter(Voice.host_id == script.host_id).first()
        n = resegment_by_slots(db, script.id, slots)
        from pathlib import Path as _P
        import time as _time
        output_dir = (_P(script.project_dir) / "audio" if script.project_dir else
                      _P("E:/数字人计划/outputs/audio") / _time.strftime("%Y-%m-%d")
                      / (voice.name if voice else "default")
                      / f"v3slots_{int(_time.time())}")
        output_dir.mkdir(parents=True, exist_ok=True)
        job = AudioJob(script_id=script.id,
                       voice_id=voice.id if voice else None,
                       output_dir=str(output_dir), status="pending",
                       total_segments=n, completed_segments=0)
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id                      # session 内取值 (关外访问=Detached 500 实锤)
        voice_name = voice.name if voice else None
        episode.audio_job_id = job_id         # 钉选新包 (旧包 fetch 自动退位)
        db.commit()
    background_tasks.add_task(_do_tts_then_opening, book_title, job_id)   # 1118 A 挂点: TTS 完 → 书级开场白自补
    return {"job_id": job_id, "slots": n, "voice": voice_name}


@router.get("/ep/{book_id}/{ep}/tts/file/{idx}")
def v3_tts_file(book_id: str, ep: int, idx: int):
    """⑥ 试听: 按块索引取音频文件 (FileResponse, 范围请求由客户端处理)。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    from app.services.anim_draft import fetch_episode_audio
    from pathlib import Path as _P
    audio = fetch_episode_audio(book_id, ep)
    files = audio.get("files") or []
    if idx < 0 or idx >= len(files):
        raise HTTPException(status_code=404, detail=f"块不存在: {idx}")
    p = _P(str(files[idx].get("file") or ""))
    if not p.exists():
        raise HTTPException(status_code=404, detail="音频文件缺失")
    return FileResponse(str(p), headers={"Cache-Control": "no-cache"})


# ── ⑦ 盖章 (V5: 查表灌秒 + v2 回填) ────────────────────────────────────

@router.get("/ep/{book_id}/{ep}/stamp")
def v3_stamp_get(book_id: str, ep: int):
    """⑦ 数据源: 槽实测时长 (对齐音频) + 卡时窗 + 屏弃 + 盖章态。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    try:
        doc = _load_v3_doc(book_title, ep)
    except FileNotFoundError:
        return {"shots": [], "gates": {}, "stamped": False}
    from app.services.anim_pipeline.v3_pipeline.stamp import align_blocks
    from app.services.anim_draft import fetch_episode_audio
    v3 = doc.get("v3") or {}
    shots = v3.get("shots") or []
    lines = {ln["no"]: ln for ln in (v3.get("lines") or [])}
    direct = v3.get("direct") or {}
    blocks = []
    try:
        blocks = fetch_episode_audio(book_id, ep).get("files") or []
    except Exception:  # noqa: BLE001 — 无音频页照常, 状态栏提示
        pass
    aligned = align_blocks(shots, lines, blocks) if blocks else {}
    n_live = sum(1 for s in shots if not s.get("audio_muted"))
    out = []
    for s in shots:
        sid = str(s["sid"])
        blk = aligned.get(sid)
        d = direct.get(sid) or {}
        cards = [c for c in (v3.get("cards") or []) if c.get("sid") == sid]
        out.append({"sid": sid, "arc_id": s.get("arc_id"),
                    "arc_type": next((a.get("type") for a in (v3.get("arcs") or [])
                                      if a.get("arc_id") == s.get("arc_id")), ""),
                    "est_s": s.get("est_s"),
                    "real_s": blk.get("dur_s") if blk else None,
                    "muted": bool(s.get("audio_muted")),
                    "size": d.get("size"), "cam": (d.get("cam") or {}).get("kind"),
                    "cards": [{"cid": c.get("cid"), "kind": c.get("kind"),
                               "text": str(c.get("text") or "")[:24]} for c in cards],
                    "image": (s.get("k2") or {}).get("image")})
    st = v3.get("stamp") or {}
    return {"shots": out, "gates": v3_pipeline.gates_view(doc),
            "stamped": bool(st.get("at")), "stamp": st,
            "audio_aligned": len(aligned) == n_live if blocks else False,
            "has_audio": bool(blocks)}


# ── ⑧ H3 (V6b: 盖章后的 doc.shots 即 v2 形状, h3 直接吃) ────────────────

@router.get("/ep/{book_id}/{ep}/h3")
def v3_h3_get(book_id: str, ep: int):
    """⑧ 数据源: 盖章后的镜 (status/video/camera/dur) + 闸态。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    try:
        doc = _load_v3_doc(book_title, ep)
    except FileNotFoundError:
        return {"shots": [], "gates": {}, "stamped": False}
    v3 = doc.get("v3") or {}
    direct = v3.get("direct") or {}
    # 1109 修 (⑧ 页全审后按钮仍黑实锤): 过审写在 v3 k2 槽, 盖章快照滞后 —
    # 批任务开跑会现场同步 (h3.run), 但页面前置闸读 /h3 → 只读投影同款规则
    # (不动盘), 与批任务单源 (h3.project_h3_status)。
    from app.services.anim_pipeline.v3_pipeline.h3 import project_h3_status
    v3_by_sid = {str(x.get("sid")): x for x in (v3.get("shots") or [])}
    out = []
    from app.services.anim_pipeline import shots as shots_mod
    _ebase = shots_mod.ep_dir(book_title, ep)
    _r_flags = anim_service._load_review_flags(book_title, ep)  # 1108 R 标 (⑧ 页同继承)
    for s in (doc.get("shots") or []):
        d = direct.get(str(s.get("shot_id"))) or {}
        # 1108 用户令 (盘上退回): 记录悬空退回盘上同窗文件 (预览不降级为图)
        vf = (s.get("video_file") if (s.get("video_file")
                                      and (_ebase / str(s["video_file"])).exists())
              else (None if s.get("brand_card")
                    else shots_mod.resolve_video(s, _ebase)))
        img = s.get("image_file")
        # image_url 后端算 (品牌图在 ep 目录外 ../../_资产/, /file/ 拦穿越 → 404 实锤)
        if img and s.get("brand_card"):
            url = f"/api/anim/v3/ep/{book_id}/{ep}/k2/brand-image"
        elif img:
            url = f"/api/anim/ep/{book_id}/{ep}/file/{img}"
        else:
            url = None
        _v3s = v3_by_sid.get(str(s.get("shot_id"))) or {}
        out.append({"sid": str(s.get("shot_id")),
                    "status": project_h3_status(
                        s.get("status"),
                        str((_v3s.get("k2") or {}).get("status") or ""),
                        bool(_v3s.get("audio_muted"))),
                    "brand": bool(s.get("brand_card")),
                    "size": d.get("size"), "cam": (d.get("cam") or {}).get("kind"),
                    "dur_s": (s.get("anim") or {}).get("duration_s"),
                    "image": img, "image_url": url,
                    "video": vf, "error": str(s.get("error") or "")[:200] or None,
                    # 品牌视频走专用端点 (资产在 ep 目录外, /file/ 拦穿越)
                    "video_url": (f"/api/anim/v3/ep/{book_id}/{ep}/h3/brand-video"
                                  if (s.get("brand_card") and vf) else None),
                    "redo_review": str(s.get("shot_id")) in _r_flags})  # 1108 R 标
    from app.services.anim_draft import _opening_asset_paths
    _op1, _op2 = _opening_asset_paths(book_title)
    return {"shots": out, "gates": v3_pipeline.gates_view(doc),
            "stamped": bool((v3.get("stamp") or {}).get("at")),
            "opening_ready": bool(_op1.exists() and _op2.exists())}   # 1118 B 挂点: 缺 → ⑧ 页显 🎤 生成钮


@router.post("/ep/{book_id}/{ep}/shots/save")
def v3_shots_save(book_id: str, ep: int, body: ShotSaveBody):
    """分镜文字编辑保存: 画面句/卡 回写 + 质检复跑 + 分镜闸开合。"""
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        cur = {s["sid"]: s for s in v3.get("shots") or []}
        n_edit = 0
        for row in body.shots:
            s = cur.get(str(row.get("sid") or ""))
            if not s:
                continue
            for k in ("keyframe_zh",):
                if row.get(k) is not None and str(row[k]).strip() != str(s.get(k) or ""):
                    s[k] = str(row[k]).strip()[:600]
                    n_edit += 1
            if row.get("in_image_text") is not None:
                s["in_image_text"] = [str(x)[:40] for x in row["in_image_text"]][:4]
            if row.get("text_layer") is not None:
                s["text_layer"] = [str(x)[:40] for x in row["text_layer"]][:6]
        if body.cards is not None:
            v3["cards"] = [{"cid": str(c.get("cid") or ""), "style": str(c.get("style") or "list"),
                            "text": str(c.get("text") or "")[:60], "sid": str(c.get("sid") or ""),
                            "line_no": int(c.get("line_no") or 0),
                            "from": str(c.get("from") or "manual")}
                           for c in body.cards]
        from app.services.anim_pipeline.v3_pipeline.shots import has_blocking_issues
        from app.services.anim_pipeline.v3_pipeline.shots import merge_case_issues
        from app.services.anim_pipeline.v3_pipeline.shots import text_layer_issues
        issues = text_layer_issues(list(cur.values()), book_title=book_title)  # 1109 令53
        merge_case_issues(issues, list(cur.values()), v3.get("arcs"))  # 1125 C: 手改同受案例弧闸
        v3["shot_issues"] = issues
        v3.setdefault("gates", {})["shots"] = not has_blocking_issues(issues)
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"saved": len(body.shots), "edited": n_edit,
            "issues": issues, "gate": not has_blocking_issues(issues)}


@router.post("/ep/{book_id}/{ep}/concept/resplit")
def v3_concept_resplit(book_id: str, ep: int):
    """按语态变化点把非法混弧拆回多弧 (确定性修复, 保留首段立意文字)。

    实锤: 人闸合并了不同语态的相邻弧 (书证+评论+书证) → 弧界未落模块边界。
    1108 修订: 讲述双声部 (comm+quote) 混弧已合法 — 只拆结构位混入的弧。
    """
    from app.services.anim_pipeline.v3_pipeline.arcs import (boundary_issues,
                                                             est_seconds, TYPE_OF_MODE)
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        lines = v3.get("lines") or []
        line_of = {ln["no"]: ln for ln in lines}
        valid = {ln["no"] for ln in lines
                 if str(ln.get("text") or "").strip()
                 and str(ln.get("mode") or "") not in ("section", "card", "img", "unknown")}
        before = len(v3.get("arcs") or [])
        out: list[dict] = []
        for a in v3.get("arcs") or []:
            seg = [no for no in range(int(a["no_start"]), int(a["no_end"]) + 1) if no in valid]
            if not seg:
                continue
            # 1108 用户令: 讲述双声部 (comm+quote) 是合法混弧 — 不拆;
            # 只拆结构位 (hook/cta/persona/brand) 混入的非法弧
            _modes = {str(line_of[n].get("mode") or "") for n in seg}
            if _modes <= {"comm", "quote"}:
                out.append(dict(a))
                continue
            # 按语态变化点切段
            groups: list[list[int]] = []
            for no in seg:
                mode = str(line_of[no].get("mode") or "")
                if groups and str(line_of[groups[-1][-1]].get("mode") or "") == mode:
                    groups[-1].append(no)
                else:
                    groups.append([no])
            for gi, grp in enumerate(groups):
                mode = str(line_of[grp[0]].get("mode") or "")
                sub = [line_of[n] for n in grp]
                out.append({
                    **{k: v for k, v in a.items() if k not in ("no_start", "no_end", "line_count", "est_s")},
                    "no_start": grp[0], "no_end": grp[-1],
                    "mode": mode, "type": TYPE_OF_MODE.get(mode, "narr"),
                    "line_count": len(sub), "est_s": est_seconds(sub),
                    # 首段保留原立意, 拆出的后续段留空待人填
                    "world": a.get("world", "") if gi == 0 else "",
                    "metaphor": a.get("metaphor", "") if gi == 0 else "",
                    "narrative": a.get("narrative", "") if gi == 0 else "",
                })
        out.sort(key=lambda x: int(x["no_start"]))
        for i, a in enumerate(out, 1):
            a["arc_id"] = f"A{i}"
        v3["arcs"] = out
        issues = boundary_issues(out, lines)
        v3["arc_issues"] = issues
        v3.setdefault("gates", {})["arcs"] = not issues
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"arcs_before": before, "arcs_after": len(out), "issues": issues}


@router.post("/ep/{book_id}/{ep}/concept/save")
def v3_concept_save(book_id: str, ep: int, body: ArcSaveBody):
    """立意编辑保存: world/metaphor/narrative 回写 + 执法复检 + 立意闸开合。"""
    from app.services.anim_pipeline.v3_pipeline.arcs import boundary_issues
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title, ep)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        cur = {a["arc_id"]: a for a in v3.get("arcs") or []}
        lines = v3.get("lines") or []
        line_of = {ln["no"]: ln for ln in lines}
        from app.services.anim_pipeline.v3_pipeline.arcs import est_seconds, TYPE_OF_MODE
        new_list: list[dict] = []
        n_edit = 0
        # 1125 v3 导演改造 B: 行区间优先匹配 — ② 页「⬆合并」后前端把弧重编号再发回
        # (旧 A4 变 A3), 按新 id 取旧弧 = 合并点之后整体错位一格 (narrative/cast/
        # beats 这些页面不回传的字段全部后移)。行区间在旧弧里唯一, 先按区间找。
        cur_range = {(int(a.get("no_start") or 0), int(a.get("no_end") or 0)): a
                     for a in cur.values()}
        for row in body.arcs:
            _s, _e = row.get("no_start"), row.get("no_end")
            a = (cur_range.get((int(_s), int(_e)))
                 if _s is not None and _e is not None else None) \
                or cur.get(str(row.get("arc_id") or ""))
            if not a:
                continue
            for k in ("narrative", "world", "metaphor"):
                if row.get(k) is not None and str(row[k]).strip() != str(a.get(k) or ""):
                    a[k] = str(row[k]).strip()[:200]
                    n_edit += 1
            # 批3 vocab 白名单: 实体词表可编辑 (旧态两头都存不进 — 前端不发/
            # 后端白名单外忽略); 对结构归一与 ② 产出同尺
            if row.get("vocab") is not None:
                from app.services.anim_pipeline.v3_pipeline.arcs import _norm_vocab
                vv = _norm_vocab(row["vocab"])
                if vv != (a.get("vocab") or []):
                    a["vocab"] = vv
                    n_edit += 1
            # 1125 v3 导演改造 B: 选角可手改 — 选角核对不符 / 建议建卡后绑进选角 的
            # 唯一出口 (此前 ② 页无选角编辑面, 只能重跑)。只认卡名单内的名, 去重
            if row.get("cast") is not None:
                from app.services.anim_pipeline.v3_pipeline.arcs import _card_catalog
                _cards = _card_catalog(book_title)
                _raw = row["cast"] if isinstance(row["cast"], list) else str(row["cast"]).split("、")
                _cast: list[str] = []
                for _nm in _raw:
                    _nm = str(_nm or "").strip()
                    if _nm in _cards and _nm not in _cast:
                        _cast.append(_nm)
                if _cast != list(a.get("cast") or []):
                    a["cast"] = _cast
                    n_edit += 1
            # 结构编辑 (人闸: 合并/改型) — 只认合法值, 其余保留原值
            if row.get("type") in TYPE_OF_MODE.values() and row["type"] != a.get("type"):
                a["type"] = row["type"]
                n_edit += 1
            for k in ("no_start", "no_end"):
                if row.get(k) is not None and int(row[k]) != int(a.get(k) or 0):
                    a[k] = int(row[k])
                    n_edit += 1
            seg = [line_of[no] for no in range(int(a["no_start"]), int(a["no_end"]) + 1)
                   if no in line_of and str(line_of[no].get("text") or "").strip()
                   and line_of[no].get("mode") not in ("section", "card", "img", "unknown")]
            a["line_count"] = len(seg)
            a["est_s"] = est_seconds(seg)
            new_list.append(a)
        # 1125 B: 合并后的弧把被并弧的节拍并进来 (节拍按行号标, 行号没变) —
        # 再过一遍归一 (只收有效行, 转折至多一行)
        from app.services.anim_pipeline.v3_pipeline import beats as _bd
        from app.services.anim_pipeline.v3_pipeline.arcs import effective_nos
        _valid = effective_nos(lines)
        for a in new_list:
            _s, _e = int(a["no_start"]), int(a["no_end"])
            _bt = {int(k): str(v) for k, v in (a.get("beats") or {}).items()
                   if str(k).isdigit() and _s <= int(k) <= _e}
            for _o in cur.values():
                if _o is a or not _o.get("beats"):
                    continue
                if int(_o.get("no_start") or 0) > _e or int(_o.get("no_end") or 0) < _s:
                    continue                                  # 行区间不重叠
                for _k, _v in (_o.get("beats") or {}).items():
                    if str(_k).isdigit() and _s <= int(_k) <= _e:
                        _bt.setdefault(int(_k), str(_v))
                _ot = _o.get("turn_no")
                if a.get("turn_no") is None and _ot is not None and _s <= int(_ot) <= _e:
                    a["turn_no"] = _ot
            if _bt:
                _n = _bd.norm_beats(_bt, _valid)
                a["beats"] = _bd.dump_beats(_n)
                a["turn_no"] = _bd.norm_turn(a.get("turn_no"), _n)
        # 1125 防误删 (API 只发部分弧实锤: 未发的弧被当「被并弧」整体删除, 其余 16 弧
        # 的立意/节拍/选角一枪全没): 保存会让口播行失去弧归属 → 拒绝且不落盘
        # (先查后改: 重编号与写回都在这之后)。页面保存恒发全量弧 (合并后被并弧的行
        # 已归入前一弧), 不触发。
        _lost = [i for i in boundary_issues(new_list, lines) if "未归属任何弧" in str(i)]
        if _lost:
            raise HTTPException(status_code=409, detail=(
                f"保存被拒 (未落盘): 会让 {len(_lost)} 段口播行不属于任何弧 "
                f"({_lost[0]}…) — 弧清单须发全量 (只改个别弧也要带上其余弧); "
                "合并弧请用页面「⬆合并」"))
        # 重编号 (合并后序号连续) + 时间序
        new_list.sort(key=lambda x: int(x["no_start"]))
        for i, a in enumerate(new_list, 1):
            a["arc_id"] = f"A{i}"
        issues = boundary_issues(new_list, lines)
        v3["arcs"] = new_list
        v3["arc_issues"] = issues
        # 1125 B: 选角核对提示随保存重算 — 改对了红字即消 (陈旧提示误导实锤);
        # 仍不符的保留 (不替人删卡)
        from app.services.anim_pipeline.v3_pipeline.arcs import cast_mismatch
        _text_of = {ln["no"]: str(ln.get("text") or "") for ln in lines}
        _hints = [h for h in (v3.get("arc_hints") or []) if "选角与口播不符" not in str(h)]
        for a in new_list:
            _miss = cast_mismatch(a, _text_of)
            if _miss:
                _hints.append(f"{a['arc_id']} 选角与口播不符: {'、'.join(_miss)} "
                              "(本弧口播未点名) — 本页改选角, 或保留")
        v3["arc_hints"] = _hints
        v3.setdefault("gates", {})["arcs"] = not issues
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"saved": len(body.arcs), "edited": n_edit,
            "issues": issues, "gate": not issues}


@router.post("/ep/{book_id}/{ep}/triage/save")
def v3_triage_save(book_id: str, ep: int, body: TriageSaveBody):
    """一句一行编辑保存: 文本/语态/处置回写 + 确定性重检 + 分诊闸自动开合。"""
    from app.services.anim_pipeline.v3_pipeline.triage import det_check, invalidate_downstream, route_markers
    try:
        book_id, book_title = anim_service.resolve_ep(book_id, ep)
    except anim_service.AnimNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _line_gate(book_title)
    with anim_service.ep_guard(book_id, ep):
        doc = _load_v3_doc(book_title, ep)
        v3 = doc.setdefault("v3", {})
        old = {ln["no"]: ln for ln in v3.get("lines") or []}
        n_edit = 0      # 文本/语态变 (②③④ 全作废)
        n_adopt = 0     # 采纳变 (③ 卡面作废)
        for row in body.lines:
            ln = old.get(row.get("no"))
            if not ln:
                continue
            if str(row.get("text", ln["text"])).strip() != ln["text"].strip():
                n_edit += 1
                ln["text"] = str(row.get("text")).strip()
            if row.get("mode") and row["mode"] != ln["mode"]:
                ln["mode"] = row["mode"]
                n_edit += 1
            if row.get("disp") is not None:
                ln["disp"] = row["disp"]
            if row.get("adopted"):
                # 采纳的建议种类 (quote/img/book/event/list) — ③ 分镜页据此建卡/配图/书证
                _ad = [str(k) for k in row["adopted"] if k][:6]
                if _ad != list(ln.get("adopted") or []):
                    ln["adopted"] = _ad
                    n_adopt += 1
            # 编辑后确定性重检 (LLM 标注不重跑 — 病检是执法层)
            mode, routed = route_markers(ln["text"])
            if mode:
                ln["mode"], ln["disp"] = mode, "routed"
            ln["flag"] = det_check(ln["text"])
        v3["lines"] = list(old.values())
        # 1109 令55 补: ① 页改字/语态 = 改上游 → ②③④ 闸回退强制重跑
        # (① 页是工作副本, DB 不动, 指纹不变 — 靠此回退传导失效)
        reset = False
        if n_edit:
            v3["lines_edited"] = True            # 重新分诊=从 DB 重导入, 会覆盖手改
            reset = invalidate_downstream(v3, "arcs")
        elif n_adopt:
            reset = invalidate_downstream(v3, "shots")
        # 闸: 无未处置 block (disp=cleaned/converted 视为处置)
        unresolved = [ln for ln in v3["lines"]
                      if ln.get("flag") and ln["flag"].get("level") == "block"
                      and ln.get("disp") not in ("cleaned", "converted", "routed")]
        v3.setdefault("gates", {})["triage"] = not unresolved
        from app.services.anim_pipeline import shots as shots_mod
        shots_mod.save(doc)
    return {"saved": len(body.lines), "edited": n_edit, "adopted": n_adopt,
            "reset_downstream": reset,
            "blocks_unresolved": len(unresolved),
            "gate": not unresolved}
