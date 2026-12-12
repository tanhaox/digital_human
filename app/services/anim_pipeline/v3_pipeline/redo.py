# -*- coding: utf-8 -*-
"""v3 列队重做 (1106 用户令: v2 购物篮 cartRedo/cartRedoImg 对应位).

流程: LLM 重设计画面句 (带弧上下文+重做原因) → 文字层质检 → 单镜重译英文
(冻结戳按镜保鲜) → 清 K2 状态换 seed → 转 v3_k2 重生图 → (非 to_image) 自动过审。

GPU 纪律: v3_redo 注册进 GPU_PHASES (LLM 段+GPU 段同 job, 与 v2 redo 同构)。
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_REDO_SYS = """你是动画分镜导演。给定若干镜 (镜号|当前画面句|当前主体运动|视觉世界|本弧讲什么|本弧角色|重做原因),
重写每镜的画面句 keyframe_zh 与主体运动 motion — 两者必须同源 (画面句画什么, motion 只动什么)。

铁律 (与 ③ 生成时同尺, 违反即打回):
1. 画面句 80-200 字: 主体 + 动作前一刻静态构图 + 环境/光源/景深。
2. 动画起点帧, 禁终态词。
3. 画面零文字 (1108 源头治理): 不选招牌/屏幕内容/白板/信件/书页/清单/报表等
   「没字就奇怪」的载体场景 (空载体反而假) — 换无字陈设或用动作/形态/反应传达;
   实在躲不开才写「空白XX」; 禁「大字/字幕」。
4. 零引号; 继承弧的视觉世界; 与旧句构图不同 (重做=换方案, 不是微调)。
5. 零运镜词 (1106 s2 大乱套实锤): 禁 镜头/机位/跟拍/平移/推近/拉远/摇镜/摇摄/
   升降/航拍/俯拍/仰拍/变焦/慢动作 — 运镜归导演层, 画师只画定格; 景别词可用。
6. 单场景一瞬: 一镜只画一个场所的一个定格瞬间, 禁场景串联。
7. 高续写引力姿势不进画面句 (③ 规则12 同尺): 禁捏笔欲写/持械欲击 — 选中性稳定态,
   动作交给 motion 正向描述。
8. 角色外观继承 (③ 规则13 同尺, 1108 批A-5): 旧句里的角色外观词 (服装色/发型/
   眼镜有无) 原样保留不换不漂; 不得给角色新增五官特征 (旧句无眼镜就不画眼镜,
   无胡须就不画胡茬) — 外观漂移=废片级不一致。
9. 手部镜袖口锚 (③ 规则14 同尺, 1108 批A-5): 画面句出现手/手部特写时必须写明
   袖口或前臂来处 (颜色接旧句角色服装, 如: 深红色冲锋衣的袖口与前臂), 禁孤立
   悬空手 — 图上腕部无来处=视频全程断手。
10. motion = 主体+动作+起承节奏 一句 (只动画面句里已有的实体, 禁添画面外动物/器物)。
    **必须是主体主动做的、看得见的动作** (迈步/转身/抬手/推开门/放下/爬/指 — 1125 用户看片
    判词: 什么都不动、只有衣服在动 = 废镜): 眼神、站着坐着不动、风吹衣摆、手指收紧、
    镜头怎么动, 都不算动作; 空镜写一个正在发生的物件事件, 禁「静止」。
    画面句里有人的镜, motion 必须以这个人为主语 (卡名或「他/她」) — 背景物件的事件不能替人交差。
11. 空镜禁人物残留与搁笔 (1109 同 ③ 规则16, s3 实锤): 主体不是人物的画面句禁
    人影/剪影/身影/背影/路人 等人物残留词 (人气用空椅/未收的杯子/亮屏暗示);
    空镜静物禁搁笔 (笔在画=书写邀请, 视频会造人执笔)。
12. 画面里的人与手都要干净 (1125 审图实锤: 首帧多出一只手 / 木尺上悬着一颗人头 /
    画面里只有一个人却画成两个): 画面句写到几个人就画几个人, 每只手都写明属于谁、
    连着哪条手臂; 前后景的虚化用树叶/栏杆/桌角等物件; 人物画完整的一个人
    (禁「半个身位」— 与角色锚打架会画成两个; 手部特写按规则 9 只画局部)。
    背影镜 (背影/背对) 用中景或全景, 不标近景/特写/中近景 (近景+背对+外观锚要脸 = 画成
    「背影全身 + 无头半身」两个, ep4 s11 实锤); 要近景就写三分之四侧脸露脸。
    **画面里出现的人只能是「本弧角色」列里的卡, 用卡名原词指代** (口播说「闺蜜」, 本弧角色
    有观众替身·女, 就写 观众替身·女) — 卡名以外的人 (闺蜜/路人/模糊人影/一名上班族) 没有
    外观锚, 会被画成主角的复制品或乱画; 其余人改成物件或环境暗示。**禁写人物的倒影/镜像/
    玻璃上映出的脸** (会被画成第二个人)。大场景/全景里人物只写一次、只占一小块, 不再补写
    他的近处细节 (鞋/手)。写书页/表格/计划表/屏幕时明写「空白、只有格线、没有任何文字」。
    相邻两镜的动作与机位角度至少换一样, 只换景别不算换。
13. 角色卡名制 (同 ③ 规则 10/13, ep4 s27 实锤: 重写了选角却写成「男观众替身, 深灰连帽衫」
    = 卡名不入句 + 货不对版): 画面句里的角色必须用「本弧角色」列里的卡名原词指代
    (如 观众替身·男), 发型/脸/眼镜/胡须/服装照括号里的 look 写, 不另造服装;
    该列为空时画面句不写具体人名。
严格 JSON: {"shots":[{"sid":"s1","keyframe_zh":"...","motion":"..."}]}"""


def redesign(doc: dict[str, Any], sids: list[str], note: str = "") -> dict[str, dict]:
    """LLM 重设计选中镜的画面句+事件层 (1107 批5: 两者同源 — 只换画面句不换
    motion = 图与事件脱节, s4 新图无笔而事件层仍抬笔实锤)。
    返回 {sid: {"zh": 新画面句, "motion": 新主体运动}} (只含成功镜)。"""
    from app.services.llm_service import get_llm_service, _parse_json
    from app.services.anim_pipeline.v3_pipeline.beats import drama_cols, is_case_arc
    from app.services.anim_pipeline.v3_pipeline.shots import _CASE_ADDENDUM, _look_catalog
    v3 = doc.get("v3") or {}
    shots = {s["sid"]: s for s in (v3.get("shots") or [])}
    arcs = {a["arc_id"]: a for a in (v3.get("arcs") or [])}
    direct = v3.get("direct") or {}
    line_of = {ln["no"]: ln for ln in (v3.get("lines") or [])}
    # 1125 修 (ep4 s27 实锤: ② 刚给弧绑了观众替身, 重做写手看不到选角 → 自造「男观众
    # 替身, 深灰连帽衫」= 卡名不入句 + 货不对版): 本弧角色列与 ③ 首写同列同尺
    cards = _look_catalog(str(doc.get("book_title") or "")) if doc.get("book_title") else {}

    def _cast_txt(a: dict[str, Any]) -> str:
        return "、".join(f"{n}({cards[n]})" if n in cards else n
                        for n in (a.get("cast") or []))

    items = []
    for sid in sids:
        s = shots.get(sid)
        if not s:
            continue
        a = arcs.get(str(s.get("arc_id") or "")) or {}
        why = note or str((s.get("k2") or {}).get("error") or "")[:80] or "画面不满意, 换构图方案"
        bd = " [卡底:口播叠大字卡,必须无人物空镜/简单静物]" if s.get("card_backdrop") else ""
        items.append((sid, s, a, f"{why}{bd}"))
    if not items:
        return {}
    # 1125 C: 案例弧镜带 本镜节拍|转折行|站位 三列 + 案例弧规则 (与 ③ 首写同尺);
    # 本弧角色列恒在 (同 ③); 多了案例列才加表头行
    has_case = any(is_case_arc(a) for _, _s, a, _w in items)
    rows = [f'{sid}|{str(s.get("keyframe_zh") or "")[:160]}'
            f'|{str((direct.get(sid) or {}).get("motion") or "")[:80]}'
            f'|{str(a.get("world") or "")[:24]}'
            f'|{str(a.get("narrative") or "")[:30]}|{_cast_txt(a)}|{why}'
            + ("|" + "|".join(drama_cols(s.get("line_refs"), a, line_of)) if has_case else "")
            for sid, s, a, why in items]
    if has_case:
        rows.insert(0, "镜号|当前画面句|当前主体运动|视觉世界|本弧讲什么|本弧角色|重做原因"
                       "|本镜节拍|转折行|站位")
    raw = get_llm_service().chat(
        _REDO_SYS + (_CASE_ADDENDUM if has_case else ""), "\n".join(rows),
        model="pro", temperature=0.7,
        response_format={"type": "json_object"}, tag="v3_redo")
    out: dict[str, dict] = {}
    for r in (_parse_json(raw).get("shots") or []):
        sid = str(r.get("sid") or "")
        zh = str(r.get("keyframe_zh") or "").strip()
        mv = str(r.get("motion") or "").strip()
        if sid in shots and len(zh) >= 60 and mv:
            out[sid] = {"zh": zh[:600], "motion": mv[:120]}
    return out


def retranslate(doc: dict[str, Any], sids: list[str]) -> int:
    """单镜批重译英文 (冻结数据按镜保鲜): keyframe_en/opening_desc/motion_en/light_en。"""
    from app.services.anim_pipeline.v3_pipeline.direct import _EN_SYS, _cap_en, _clean_en
    from app.services.llm_service import get_llm_service, _parse_json
    v3 = doc.get("v3") or {}
    shots = {s["sid"]: s for s in (v3.get("shots") or [])}
    direct = v3.get("direct") or {}
    todo = [shots[sid] for sid in sids if sid in shots]
    if not todo:
        return 0
    # 批3 vocab: 弧词表映射同列注入 (与 finalize 同口径, 单镜重译不漂词)
    arc_vocab = {str(a.get("arc_id")): (a.get("vocab") or [])
                 for a in (v3.get("arcs") or [])}
    rows = [f'{s["sid"]}|{str(s.get("keyframe_zh") or "")[:400]}'
            f'|{str((direct.get(s["sid"]) or {}).get("motion") or "")[:100]}'
            f'|{str((direct.get(s["sid"]) or {}).get("light") or "")[:60]}'
            f'|{"、".join(v["zh"] + "=" + v["en"] for v in arc_vocab.get(str(s.get("arc_id") or "")) or [])}'
            for s in todo]
    raw = get_llm_service().chat(_EN_SYS, "\n".join(rows), model="pro", temperature=0.2,
                                 response_format={"type": "json_object"}, tag="v3_en")
    got = {str(r.get("sid")): r for r in (_parse_json(raw).get("shots") or [])}
    n = 0
    for s in todo:
        r = got.get(s["sid"])
        if r and r.get("keyframe_en"):
            s["keyframe_en"] = _cap_en(_clean_en(str(r["keyframe_en"])))   # 1125 出口归一+句界封顶, 与 finalize 同尺
            s["opening_desc"] = s["keyframe_en"]
            d = direct.get(s["sid"])
            if d is not None:
                if r.get("motion_en"):
                    d["motion_en"] = _clean_en(str(r["motion_en"]))[:400]
                # 批4 光影槽: 与 finalize 同口径 (h3 opening 行尾软接线)
                if r.get("light_en"):
                    d["light_en"] = str(r["light_en"])[:200]
            n += 1
    return n


def _mark_redo_review_v3(job: dict[str, Any], sids: list[str], want: str) -> None:
    """1108 v2 机制继承 (用户令「重渲标记 v3 没继承」): 列队重做成功镜打 R 标。

    v2 语义 (anim_service._mark_redo_review): to_image 线认 img_done (图是新的),
    全链线认 anim_done (视频是新的); 独立文件 redo_review.json 不进 shots.json,
    不吃集锁 — 看片/过审随时可清。"""
    from app.services import anim_service
    from app.services.anim_pipeline import shots as shots_mod
    try:
        doc = shots_mod.load_doc(job["book_title"], job["ep"])   # 只读, 批已收队
        v3s = {s["sid"]: s for s in (doc.get("v3") or {}).get("shots") or []}
        v2s = {str(s.get("shot_id")): s for s in doc.get("shots") or []}
        flags = anim_service._load_review_flags(job["book_title"], job["ep"])
        hit = 0
        for sid in sids:
            if want == "img_done":
                okk = (v3s.get(sid) or {}).get("k2", {}).get("status") == "img_done"
            else:
                okk = (v2s.get(sid) or {}).get("status") == "anim_done"
            if okk:
                flags[sid] = True
                hit += 1
        if hit:
            anim_service._save_review_flags(job["book_title"], job["ep"], flags)
        logger.info("[v3:redo] R 标: %d/%d 镜打待复查 (认 %s)", hit, len(sids), want)
    except Exception as exc:  # noqa: BLE001 — 打标失败不污染任务结果
        logger.warning("[v3:redo] R 标失败 (忽略): %s", exc)


def run(job: dict[str, Any], sids: list[str], to_image: bool = True,
        note: str = "", to_video: bool = False) -> None:
    """v3_redo 相位本体: 重设计 → 重译 → 清K2状态 → k2.run(only, 换seed) →
    默认停 img_done; to_video (⑧页列队重做) = 自动过审 + 重投影 + 转 H3 全链。"""
    from app.services.anim_pipeline import shots as shots_mod
    from app.services.anim_pipeline.v3_pipeline import k2 as v3k2
    from app.services.anim_pipeline.v3_pipeline.shots import (keyframe_camera_issues,
                                                              merge_case_issues,
                                                              text_layer_issues)
    from app.services.anim_pipeline.v3_pipeline.beats import (adjacent_dup_issue, dead_shot_issue,
                                                               is_case_arc, mental_hits,
                                                               person_subjects)

    doc = shots_mod.load_doc(job["book_title"], job["ep"])
    v3 = doc.setdefault("v3", {})
    shots = v3.get("shots") or []
    if not shots:
        raise SystemExit("未切镜 — 先跑 ③ 分镜文字")

    job["progress"] = {"done": 0, "total": 3, "current": "LLM 重设计画面句"}
    new_zh = redesign(doc, sids, note)
    if not new_zh:
        raise SystemExit("重设计未产出 (LLM 全拒) — 检查镜号")
    by_sid = {s["sid"]: s for s in shots}
    direct = v3.get("direct") or {}

    def _apply(got: dict[str, dict]) -> None:
        """画面句+事件层同源落库 (批5: motion 随画面句走)。"""
        for sid, g in got.items():
            by_sid[sid]["keyframe_zh"] = g["zh"]
            d = direct.get(sid)
            if d is not None:
                d["motion"] = g["motion"]
                # 1125 D: 人物镜事件槽=performance (④ 同源) — 重做换了事件槽, 表演同步
                if d.get("performance"):
                    d["performance"] = g["motion"]

    _apply(new_zh)

    # 文字层质检 + 运镜词闸 (改动镜): 不过 → 带反馈补投一次
    iss = text_layer_issues(shots, book_title=str(job.get("book_title") or ""))
    merge_case_issues(iss, shots, v3.get("arcs"))   # 1125 C: 案例弧出口闸同入
    # 1125 修 (ep4 s27 实锤): 卡名闸同入重做 — ② 改了选角而重写句没用卡名原词
    # (「男观众替身, 深灰连帽衫」) = 身份锚全失 + 货不对版; 首写有闸, 重做此前没有
    from app.services.anim_pipeline.v3_pipeline.shots import cast_gate_issues
    for _sid, _lst in cast_gate_issues(shots, v3.get("arcs") or [],
                                       str(job.get("book_title") or "")).items():
        if _sid in new_zh:
            iss.setdefault(_sid, []).extend(_lst)
    cam_hit = {sid: keyframe_camera_issues(by_sid[sid].get("keyframe_zh"))
               for sid in new_zh}
    # 1125 C/D: 案例弧镜的事件层 (motion) 同禁心理词 — 表演只写可见动作
    arc_of = {str(a.get("arc_id") or ""): a for a in (v3.get("arcs") or [])}
    m_hit = {sid: mental_hits((direct.get(sid) or {}).get("motion"))
             for sid in new_zh
             if is_case_arc(arc_of.get(str(by_sid[sid].get("arc_id") or "")))
             and mental_hits((direct.get(sid) or {}).get("motion"))}
    # 1125 废镜闸/雷同闸 (与 ④ 同尺): 改动镜的事件槽必须有主体主动做的动作,
    # 且不与同弧上一镜雷同 (只换景别 = 同一个动作演两遍)
    _order = [str(x["sid"]) for x in shots]
    _names = sorted({str(n) for a in (v3.get("arcs") or []) for n in (a.get("cast") or []) if n},
                    key=len, reverse=True)
    dead_hit: dict[str, str] = {}
    dup_hit: dict[str, str] = {}
    for _i, _sid in enumerate(_order):
        _d = direct.get(_sid) or {}
        if _sid not in new_zh or not _d.get("motion"):
            continue
        _s = by_sid[_sid]
        _dm_hit = dead_shot_issue(_d["motion"], person_subjects(
            _s.get("keyframe_zh"),
            (arc_of.get(str(_s.get("arc_id") or "")) or {}).get("cast") or []))
        if _dm_hit:
            dead_hit[_sid] = _dm_hit
        if _i > 0:
            _p = _order[_i - 1]
            if (str(by_sid[_p].get("arc_id") or "") == str(by_sid[_sid].get("arc_id") or "")
                    and (direct.get(_p) or {}).get("motion")):
                _dm = adjacent_dup_issue(direct[_p]["motion"], _d["motion"], _names)
                if _dm:
                    dup_hit[_sid] = _dm
    bad = [sid for sid in new_zh
           if iss.get(sid) or cam_hit[sid] or m_hit.get(sid)
           or dead_hit.get(sid) or dup_hit.get(sid)]
    if bad:
        job["progress"] = {"done": 1, "total": 3, "current": f"质检补投 {len(bad)} 镜"}
        parts = []
        for sid in bad:
            if iss.get(sid):
                parts.append(f"{sid}: {str(iss[sid][0])[:60]}")
            if cam_hit[sid]:
                parts.append(f"{sid}: 画面句混运镜词 {'/'.join(cam_hit[sid])}"
                             " — 只画定格, 运镜归导演层")
            if m_hit.get(sid):
                parts.append(f"{sid}: 主体运动含心理/结果词 {'/'.join(m_hit[sid][:3])}"
                             " — 翻成手/眼/肩/嘴的可见动作")
            if dead_hit.get(sid):
                parts.append(f"{sid}: {dead_hit[sid][:80]}")
            if dup_hit.get(sid):
                parts.append(f"{sid}: {dup_hit[sid][:60]}")
        fb = "; ".join(parts)
        fix = redesign(doc, bad, note=f"上一版不达标: {fb}")
        _apply(fix)

    job["progress"] = {"done": 1, "total": 3, "current": f"重译英文 {len(new_zh)} 镜"}
    n_en = retranslate(doc, list(new_zh))

    # 清 K2 状态 (k2.run 只补缺图 → 清了才重生) + 抛弃旧 seed
    for sid in new_zh:
        by_sid[sid].pop("k2", None)
        by_sid[sid].pop("seed", None)
    shots_mod.save(doc)
    logger.info("[v3:redo] 重设计 %d 镜, 重译 %d → 转 K2", len(new_zh), n_en)

    v3k2.run(job, only=set(new_zh), force_new_seed=True)

    if not to_video:
        # 1106 用户令: ⑤ 页只到生图 (视频归 ⑧ 页) — 重做完停 img_done 走人检,
        # 不自动过审; to_image 参数保留兼容但本页语义恒为真。
        _mark_redo_review_v3(job, list(new_zh), "img_done")   # 1108 R 标
        job["result"] = {"redesigned": len(new_zh), "retranslated": n_en,
                         "to_image": True}
        return

    # ── ⑧ 页列队重做全链 (用户令: 对齐 v2 购物篮 cartRedo 语义) ──
    # 1106 六修 (实锤): k2.run 自载 doc 自存盘 — 本函数开工时的对象已陈旧,
    # 直接续写会把 k2 成果覆掉 (s37: 23:08:58,867 k2 存盘 → ,879 被陈旧覆写
    # 丢引用)。全链腿必须重载后操作。
    from app.services.anim_draft import fetch_episode_audio
    from app.services.anim_pipeline.v3_pipeline import h3 as v3h3
    from app.services.anim_pipeline.v3_pipeline import stamp as v3stamp

    doc = shots_mod.load_doc(job["book_title"], job["ep"])
    v3 = doc.setdefault("v3", {})
    by_sid = {s["sid"]: s for s in (v3.get("shots") or [])}
    job["progress"] = {"done": 2, "total": 3, "current": "重盖章投影 → 自动过审"}
    audio = fetch_episode_audio(job["book_id"], job["ep"])
    blocks = [b for b in (audio.get("files") or [])]
    for sid in new_zh:
        sk = by_sid.get(sid)
        if sk is not None and (sk.get("k2") or {}).get("image"):
            sk["k2"]["status"] = "approved"      # 全链: 重生完即过审, 同 v2 cartRedo
    proj = v3stamp.project_v2(doc, blocks)       # 重投影: 新图/新seed/新画面句灌 v2
    if proj["missing_audio"]:
        raise SystemExit(f"锚对齐失配 {len(proj['missing_audio'])} 槽 — ⑤ 页检查后再试")
    if proj["vocab_mismatch"]:                   # 批3 词表闸同口径 (⑥ 唯一拼合点执法)
        raise SystemExit(f"⑥ 词表闸: {len(proj['vocab_mismatch'])} 镜实体译名漂移 "
                         "— ④ 页补译后再列队重做")
    shots_mod.save(doc)
    logger.info("[v3:redo] 列队重做全链: %d 镜重投影过审 → 转 H3", len(new_zh))
    v3h3.run(job, only=set(new_zh))
    _mark_redo_review_v3(job, list(new_zh), "anim_done")      # 1108 R 标 (全链)
    job["result"] = {"redesigned": len(new_zh), "retranslated": n_en,
                     "to_video": True}
