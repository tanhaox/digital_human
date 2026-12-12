# -*- coding: utf-8 -*-
"""K2 批生图 — 2ST 两段式高清配方 (0911 用户 A/B 裁决定稿 B 档: 纯最爱配方).

配方来源 = 用户最爱图 ComfyUI history (prompt_id 0be3129d, 唯一真相, 保存版
工作流已被后续改动污染不可复刻):
  段1 1280×720 euler/simple 7步 cfg=1 带残留噪声停 → bislerp ×1.5 (1920×1080)
  → 段2 10步表 start_at_step=4 精修 → ColorMatchV2 mkl@0.5 拉回段1 防漂色
B 档 (0911 下午 A/B 实测用户画检胜出): 纯中文场景 + 三关键词风格锚
(日系二次元动漫风格/赛璐璐平涂/清晰线稿), 默认挂白鲸记 NSW LoRA @1.0 (0911 用户令).
负面通道无效 (cfg=1 + ConditioningZeroOut), 防文字靠场景空白化设计 + 中文防字尾 + 人检.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from . import brand as brand_mod
from . import (
    comfy,
    prompt_gate,  # 0927 终串机检 (观察模式)
)
from . import ledger as _ledger
from . import shots as shots_mod
from .config import main_color_tint, resolve_style

logger = logging.getLogger(__name__)

# 防字尾 (引擎级禁忌, 不随风格变): K2 全面灭字 — 文字由 H3 视频层/text_layer 补
# 0917 政治敏感画面禁区 (用户令): 地图/旗帜/国徽/领导人画像 — 引擎级物理防尾,
# 词库闸门之外的最后一道, 不依赖 doc 状态
# 0927 换词法 (prompt_gate 反哺, 老李 V6.9.5 实锤: 图像模型对否定不敏感、对词根
# 敏感 — "没有旗帜"的"旗帜"会被当画面词渲染, 三条否定式禁令两轮全被无视):
# 政治类高关联可画概念 → 词根零出现 + 正向民用锚; 灭字句保留 (OCR 守门在, 且
# "空白图形区域"已是正向混合式, 0922 实测有效). 旧否定版存 PROTECT_TAIL_LEGACY.
# 1013 P0: 灭字律迁宪法 text_law.k2_engine_tail (冲突12: 域=k2生成帧, 封面书墙豁免);
# 常量版退为 fallback (宪法缺失时保命), 行为等价。
from . import constitution as CST
from .scene_writer import (
    TEXT_CARRIER_NOUN_RE,  # 1015 H 修复③: 载体名词表同源 (改词表只改 scene_writer)
)

PROTECT_TAIL = CST.text_law("k2_engine_tail") or (
    "。画面完全无文字、无数字、无标识，屏幕只保留纯净的空白图形区域，"
    "招牌牌匾一律空白无字。建筑、器物与服饰均为日常民用样式，"
    "人物着普通便装或故事年代的平民衣着。")
PROTECT_TAIL_LEGACY = ("。画面完全无文字、无数字、无标识，屏幕只保留纯净的空白图形区域，"
                       "招牌牌匾一律空白无字。画面中没有地图、没有旗帜、没有国徽、"
                       "没有军徽警徽党徽帽徽领章，没有军装警服制式服装，"
                       "没有任何政治人物或国家领导人的形象。")
# 风格皮肤随书绑定 (0914 风格随书变令): LoRA/风格锚从 _资产/风格库/ 读, 单一事实源
STYLE = resolve_style  # 延迟到 build 时按书解析


# 构图升级 (0923×3: 英文 BOOST "subject small in frame" 反而缩主体 — 改中文, 对齐角色定妆照成功范式)
COMPOSITION_BOOST = (
    "。画面呈现完整的环境空间，主体人物或物体在画面中占据合适比例，"
    "背景延伸至远方展现广阔视野，前景中景远景三层纵深感清晰可见，"
    "光线从画面深处照射营造空间氛围，整体构图开阔大气"
)

# 皮肤/头发军规 (1009 大坑修, backlog ID-080): 1006 皮肤药"实色哑光"没区分皮肤/
# 头发, 无差别罩住 → K2 整体光滑壳 (塑料感/无发丝, ep2 A1/A2 批实锤)。药限定
# 皮肤, 头发反向锚定"分组雕塑感" (对齐用户认可 style1_2: Pixar 式分组块面高光)。
# 全局注入 page="k2" — 单一事实源, 六张库卡/未来新提案自动生效, 不再逐卡手抄。
# 1013 P0: SSOT=bible.style_prefix (冲突14 域界), 本常量退为宪法 skin_law.k2_fallback。
_SKIN_HAIR_LAW_DEFAULT = (
    "。人物皮肤为实色哑光卡通皮肤（不透明、无镜面高光），"
    "头发为大块分区的利落发束造型：分组清晰、束端收尖、整体扫向一侧带随风动感，"
    "边缘干净利落，间有几缕碎发，哑光质感"
    "（禁细密圆柱状发辫/脏辫/编发、禁整体光滑塑料壳、禁镜面高光、禁柔软蓬松绒毛球、"
    "禁一块实心雕塑壳、禁无细节糊状头发）"
)


def SKIN_HAIR_LAW() -> str:  # 1026 惰性化: 军规改动免重启 (旧 import 时固化, 长命进程吃旧文实锤)
    return CST.skin_fallback() or _SKIN_HAIR_LAW_DEFAULT

# 1014 五官完整性军规 (ep3 批图实锤: s28 无眼/s34 空白脸/s12 缺嘴鼻/s14 小脸):
# 3D C4D 圆润风是残缺脸高发先验, 画面句的面部交代被风格锚压制 — 人物在场时
# 正向锚 + k2 页负词防线双管 (确定性注入, 零 LLM; 跳过逻辑纯 status 制,
# 只影响未来渲染, 存量图零扰动)。
# 1017 无脸根治③: 补朝向 — 旧版只锚完整性, 完整侧脸/背身照样过闸
# (A1/A3/A4 整弧避脸实锤: krea2 互动姿势默认背镜看道具)
FACE_LAW = ("。人物面部五官完整清晰：明确的眼睛、鼻子和嘴巴，表情可辨"
            "（面部绝不空白、不缺五官、不无嘴无眼）；面部朝向镜头方向可见"
            "（正脸或四分之三侧脸, 不画纯背影/背身剪影）；人物完整入画，头顶不被画幅裁切")
CASTING_LAW = "。选角: 画面中不出现画面句未描写的人物 — 在场者均为本提示词已锚定的圣经演员卡角色"


def _person_in(scene: str, book_title: str = "",
               extra_names: "tuple[str, ...] | list[str]" = ()) -> bool:
    try:
        if any(w in (scene or "") for w in CST.person_words()):
            return True
    except Exception:  # noqa: BLE001 — 宪法不可读退不锚 (宽进)
        pass
    # 1109 令53: 调用方补充名单 (v3 ② cast 自创名 + 背影 — 宪法词表缺背影,
    # v3 cast 不在 v2 圣经; 乔伊盲区实锤: 含 cast 的镜被判空镜 → 人物锁全撤)。
    # v2 调用方缺省 () = 字节不动。
    if any(nm and nm in (scene or "") for nm in extra_names or ()):
        return True
    # 1015 修 (s33/s49/s51 修脸静默跳过实锤): 圣经角色名 (林肯/老谭...) 不在宪法词表 —
    # 与 final_gate 同源补齐 (bible characters 并入)
    if book_title:
        try:
            import json as _json

            from .director2 import _bible_cache_path
            _bb = _json.loads(_bible_cache_path(book_title).read_text(encoding="utf-8"))
            for c in _bb.get("characters") or []:
                nm = str(c.get("name") or "").strip()
                if nm and nm in (scene or ""):
                    return True
        except Exception:  # noqa: BLE001 — 无圣经退词形
            pass
    # 1015 EN 路: 英文画面句的人物词形 (Lincoln/manager/figure...)
    return bool(_re.search(
        r"\b(person|people|man|woman|male|female|figure|character|manager|worker|"
        r"Lincoln|Laotan|colleague|audience|team)\w*", scene or "", _re.I))


import re as _re


# 1108 批A-3: 手部镜判据 — 画面句只写「一只手/男性的手」≠人物在场 (s51/s52/s54/s55
# 手部镜升格整人实锤)。剥手部短语后再判; 背影/身影人物 (s53) 不受剥词影响照常在场。
_HAND_PAT = _re.compile(r"(?:男|女)性的?手|(?:他|她)的手|[一这那]只手|手部特写")

# 1109 双老谭根修: 在场形态检测 — 二元人物判定与 ③ 局部在场语法结构性冲突的两面
# 实锤 (ep7 七镜): 判有人 → FACE_LAW "正面+全身+头顶不裁" vs 画面句只有袖口/背影/
# 塔尖小点 → 模型两边都画 = 同角色双入境 (s11/s13/s23/s26/s27/s28); 判无人 → 空镜
# 换头 + person 负词 vs 画面句 "一双手伸入" → 硬补幻影人 (s31)。
# 形态优先级: back > distant > partial (背影镜常带手词, 背影才是形态主语义)。
_PRESENCE_BACK_RE = _re.compile(r"背影|背对|背向|后脑勺")
_PRESENCE_DISTANT_RE = _re.compile(r"小如黑点|一个小点|小黑点")
# 1125 修 (七集 v3 画面句全集盘账): 旧判据「句中出现 袖口/前臂/指尖/手腕 即局部入画」
# 在 v3 上大面积误判 — ③ 写手把 look 与动作细节内联进画面句 (「左手腕银色钢带手表」
# 「袖口挽至小臂」「指尖停在纸面上方」「袖口与前臂清晰可见」), 68 镜被判局部, 真·局部
# 入画只有 17 镜 (ep4 18 镜替身镜 8 镜中招而只有 1 镜是手部镜)。局部入画的判据是
# **部位词带取景动词** (入画/占据画面/垂在画面/完整露出/从画面…伸入), 不是部位词本身。
# 脚印/手机/书架/传送带「从画面…延伸」不沾部位词面; 「只有面部和左手被照亮」是光照
# 句不是取景句 — 「只有/只留」不入取景词表。
_PRESENCE_PARTIAL_RE = _re.compile(
    r"手部特写"
    r"|一双[^，。；]{0,14}手"
    r"|(?:袖口|前臂|指尖|手腕|腕部|手臂|手(?!机|套|册|包|表|稿|镯|环|链)|小腿|脚(?!印|步))"
    r"[^，。；]{0,12}(?:入画|占据画面|出现在画面|垂在画面|完整露出|从画面[^，。；]{0,8}[伸探垂])"
    r"|(?:只以|只取|只拍|只现)[^，。；]{0,14}(?:袖口|前臂|指尖|手|腕|小腿|脚(?!印|步)|腿|臂)"
    r"|构图聚焦[^，。；]{0,8}(?:袖口|前臂|手)"
    r"|一截[^，。；]{0,8}(?:袖口|前臂)")
# 形态律 (zh 路 fallback; EN 产线走 k2_lang.PRESENCE_LAW_EN, 语义逐条对齐)
_PRESENCE_LAW = {
    "partial": ("。在场形态 (必须遵守): 每个角色在画面中只出现一次、按画面句原样呈现 — "
                "只以身体局部 (袖口/前臂/指尖/手) 描写的角色, 画面中也只呈现该局部入画; "
                "画面其余部分保持画面句明写的环境与物件"),
    "back": ("。在场形态 (必须遵守): 明写背影的角色按背影呈现, 身份由明写服装与轮廓锚定; "
             "每个角色在画面中只出现一次"),
    "distant": ("。在场形态 (必须遵守): 远处人物按明写的小尺寸呈现且只出现一次, "
                "身份由明写服装颜色锚定; 画面其余部分保持明写景致"),
}


def _presence_form(zh_src: str) -> str:
    """在场形态: ""=全身在场(默认) / back=背影 / distant=远点 / partial=局部。

    判据吃中文源 (与 cast 负词/空镜换头同源同由); UNKNOWN 不猜测 — 三正则零命中
    即回 "" 走 FACE_LAW 原路。"""
    s = zh_src or ""
    if _PRESENCE_BACK_RE.search(s):
        return "back"
    if _PRESENCE_DISTANT_RE.search(s):
        return "distant"
    if _PRESENCE_PARTIAL_RE.search(s):
        return "partial"
    return ""


def _scene_has_person(scene: str, book_title: str = "",
                      extra_names: "tuple[str, ...] | list[str]" = ()) -> bool:
    s = scene or ""
    # 1109 s31 实锤: 袖口/指尖局部在场 = 有人在 — 曾被判空镜 → person 负词与
    # 画面句「一双手伸入」冲突 → 硬补幻影人。局部词不进 _HAND_PAT (那只手=孤立
    # 手部特写仍按无人在场处理, 批A-3 判据不动)。
    if _PRESENCE_PARTIAL_RE.search(s):
        return True
    return _person_in(_HAND_PAT.sub("", s), book_title, extra_names)


def _v3_person_extras(doc: dict[str, Any] | None) -> tuple[str, ...]:
    """1109 令53: v3 路人物判定补充名单 = ② arcs cast 名单 + 背影。

    - cast 条目兼容 str / {zh|name} (② 页手编历史形态两种都有)。
    - 背影 = 人物在场信号 (宪法 person_words 缺背影, s53 先例: 背影人物应在场)。
    - v2 doc (无 "v3" 键) → () — v2 线字节不动。
    """
    if not doc or not doc.get("v3"):
        return ()
    names: list[str] = ["背影"]
    for a in (doc.get("v3") or {}).get("arcs") or []:
        for c in a.get("cast") or []:
            nm = c if isinstance(c, str) else str(
                (c or {}).get("zh") or (c or {}).get("name") or "")
            nm = nm.strip()
            if nm and nm not in names:
                names.append(nm)
    return tuple(names)


def _clean_scene(scene: str) -> str:
    """K2 提示词清洁工 (0923 用户实锤: 产线图与选型板完全不一致):

    ① 剥英文风格前缀 — LLM 在 keyframe 加 "claymation stop-motion style," 与 K2 风格头
      双重声明, 模型被拉向英文黏土微缩解读 (选型板无此前缀, 画面正常);
    ② 删 hex 色值码 — K2 不解析 #E67E50 等技术色号, 纯噪声稀释;
    ③ 删 "1988赛璐璐" 残留 — 旧风格硬编码漏出。
    """
    s = str(scene or "")
    s = _re.sub(r'^(claymation\s+stop-motion\s+style[,，\s]*)', '', s, flags=_re.I)
    s = _re.sub(r'[（(][^)）]*#[0-9A-Fa-f]{6}[^)）]*[)）]', '', s)  # (陶土暖橘#E67E50色) → 删
    s = _re.sub(r'#[0-9A-Fa-f]{6}', '', s)  # 裸 hex
    s = s.replace('1988赛璐璐', '').replace('赛璐璐卡通', '卡通')
    # 0923 用户实锤: "指纹"致微缩感 (K2 真画出手印 = 沙盘模型), 只删词不删句
    for _fp in ('清晰的手工指纹纹理', '手工指纹纹理', '指纹纹理', '指纹痕迹',
                '手工指纹', '可见指纹', '留着清晰的指纹', '表面有指纹'):
        s = s.replace(_fp, '')
    s = s.replace('指纹', '')  # 兜底裸"指纹"
    # 0923: "手工捏制"风格头已有, 画面句不重复 (双重出现强化微缩感)
    s = s.replace('手工捏制的', '').replace('手工捏制', '')
    # 清悬空句: "…留着，" / "…表面有，" (指纹删后残留)
    for _dang in ('留着，', '表面有，', '表面留着，', '留着清晰，'):
        s = s.replace(_dang, '')
    s = _re.sub(r'[，,][\s，,]*[，,]', '，', s)  # 清理连续逗号
    s = _re.sub(r'^[，,]\s*', '', s)  # 行首逗号
    s = _re.sub(r'[。][。]+', '。', s)  # 连续句号
    return s.strip()


def strip_negative(scene: str, negatives: list[str],
                  protect: list[str] | None = None) -> tuple[str, int]:
    """负面词子句剔除 (0927 用户令: 打回直接填负面词, 确定性应用, 不走 LLM).

    K2 负面通道物理无效 (cfg=1 + ConditioningZeroOut) — "应用"= 从画面句里
    删掉含负面词根的子句。换词法逻辑 (模型对否定不敏感、对词根敏感 — 写
    "没有墙"照画墙, 唯一可靠是把"墙"的描述从提示词里拿掉): 子句级删除而非
    词级, 避免残词碎片 (删"墙"留"砖") 反向诱导。
    返回 (新句, 剔除子句数); 负面词覆盖全句时返回 (原句, 0) — 空提示词比
    墙更糟, 此时该手填新描述。
    """
    words = [w.strip() for w in negatives if w and w.strip()]
    if not scene or not words:
        return scene, 0
    parts = [p for p in _re.split(r"[，。；,;、]", scene) if p.strip()]
    # 1013 P0 冲突9 (锚保护): 判决回流删子句不看锚 = 抛光闸被绕过 — protect 集
    # (look 括段片段等) 命中的子句只剔词根不整删, 防把角色/道具锚连根拔。
    prot = [p for p in (protect or []) if p]
    kept = []
    for p in parts:
        if not any(w in p for w in words):
            kept.append(p)
            continue
        if prot and any(a and a in p for a in prot):
            q = p
            for w in words:
                q = q.replace(w, "")
            if len(_re.sub(r"[\s，。；,、]", "", q)) >= 4:
                kept.append(q)  # 词根剔除后子句仍成话 — 保留锚子句
                continue
        # 未受保护/剔除后不成话 → 整子句删除
    removed = len(parts) - len(kept)
    if not kept:
        return scene, 0  # 全覆盖: 不应用 (提示词不能删空)
    out = "，".join(kept).strip("，。 ") + "。"
    return out, removed


def build_prompt(scene_zh: str, book_title: str = "", style: dict | None = None,
                 page: str = "", thesis: str = "", lang: str = "zh",
                 zh_scene: str = "", cast_names: "tuple[str, ...] | list[str]" = ()) -> str:
    """K2 提示词 — Krea2 官方指南范式 (0914 全网学习定稿):

    [风格定调句(仅头一次)] + [画面自然语言长句] + [构图升级] + [防字句] + [轻量收尾锚]
    - 官方: natural language prompts, long detailed prompts 效果最好; 禁标签堆叠
    - 旧结构头尾双风格块把画面夹中间, 同一风格词出现两次稀释主体权重 — 已废
    - 尾部只留构图/质感轻锚, 不再重复风格描述
    - style (0922 风格选择板): 显式配方覆写, 不走书级绑定 (试镜轮询用)
    - COMPOSITION_BOOST (0923): 三层景深+环境空间感 — 治"物体特写幻灯片"
    - page (1006 用户令: 拆东墙补西墙根治): "k2"/"character"/"" (空=base 原样)
      风格库 page_overrides 按页面覆写 head/tail/LoRA — K2 批要具象场景,
      角色设计台要白底全身, 试渲用 base 原样, 互不污染。"""
    st = dict(style or resolve_style(book_title))
    if page and isinstance(st.get("page_overrides"), dict):
        ov = st["page_overrides"].get(page) or {}
        for k, v in ov.items():
            if v is not None:
                st[k] = v
    # 1108 批A-3: 空镜换头判据 — 风格头正向召唤 chibi 人物实锤 (空镜画面句零人物词,
    # 模型按头补人)。zh_scene 优先 (中文人物词+手部剥词, 与 cast 负词同源同由);
    # 字段缺=回退全头, 他书/手部镜外字节零扰动。
    _src = str(zh_scene or scene_zh or "")
    _empty_head = bool(
        page == "k2" and _src.strip() and st.get("style_prompt_head_empty")
        and not _scene_has_person(_src, book_title, cast_names)
        and not _MULTI_PERSON_RE.search(_src))
    # 1017 W7 语言架构 (用户令): K2 产线纯英 — lang='en' 时军规/头尾全走 EN 投影
    # (k2_lang: 翻译层+镜级缓存; 中文单一源字段不动, EN 是渲染投影)
    if lang == "en":
        from . import k2_lang as _kl
        _head = _kl.style_head_en(book_title) or st["style_prompt_head"]
        if _empty_head:
            _head = (_kl.style_head_empty_en(book_title)
                     or str(st["style_prompt_head_empty"]))
        _scene = _clean_scene((scene_zh or "").strip().rstrip("。"))
        if thesis:
            _scene = _scene + f". Theme anchor: {_kl.thesis_en(book_title, thesis)}"
        _law = _kl.SKIN_HAIR_LAW_EN if page == "k2" else ""
        if page == "k2" and _scene_has_person(_src, book_title, cast_names):
            # 1109 双老谭根修: 局部/背影/远距在场 → 形态律替换 FACE_LAW (正面+
            # 全身条款与 ③ 局部在场语法冲突 = 双入境因; 全身在场面走原路)
            _form = _presence_form(_src)
            _law += _kl.PRESENCE_LAW_EN[_form] if _form else _kl.FACE_LAW_EN
            # 1109 演员列表感知: 人物镜挂选角律 — 演员来自本 prompt 已锚定的
            # 圣经卡, 画面句未描写的人物不入画 (防背景自由造人)
            _law += _kl.CASTING_LAW_EN
            # 1125 负向实验存档 (勿重试): 试过形态镜 (背影/局部) 不挂书级角色纪律
            # (「必须露正脸」与形态律字面冲突) — 同句对照 ep4 s11/s40/s41 各 4 次:
            # 摘掉后干净数不升反降 (s11 1/4→0/4 且人群更挤), 既非病因也无疗效;
            # 多人真因见 drop_audience (卡名里的 audience)。
            _cp = _kl.character_policy_en(book_title)
            if _cp:
                _law = _kl.CHAR_POLICY_PREFIX_EN + _cp + _law
        _boost = "" if page == "character" else _kl.COMPOSITION_BOOST_EN
        return (_head + _scene + _boost + _kl.PROTECT_TAIL_EN + _law
                + _kl.style_tail_en(book_title))
    scene = _clean_scene((scene_zh or "").strip().rstrip("。"))
    # 1017 W3: 弧主旨锚 (立意单一源; 组装器只拼不推导)
    if thesis:
        scene = f"{scene}。(主题锚: {thesis} — 画面元素与构图服务此主旨)"
    # 1009 大坑修 (backlog ID-080): 皮肤/头发军规全局化 — 只在 k2 产线配方注入,
    # 单一事实源 (此前散在风格卡 k2 tail, 六卡各抄一份且漏头发)。药限定皮肤,
    # 头发反向锚"分组雕塑感"治塑料感 (1006 皮肤药无差别罩住头发 = 光滑壳实锤)。
    law = SKIN_HAIR_LAW() if page == "k2" else ""
    # 1014 五官军规: 人物在场才锚 (纯物件镜锚五官会诱导模型幻觉出人脸)
    # 1108 批A-3: _person_in → _scene_has_person (手部镜剥词, 同 EN 路)
    # 1109 双老谭根修: 形态律替换 (zh fallback 路与 EN 路同则)
    if page == "k2" and _scene_has_person(_src, book_title, cast_names):
        _form = _presence_form(_src)
        law += _PRESENCE_LAW[_form] if _form else FACE_LAW
        law += CASTING_LAW  # 1109 演员列表感知 (zh fallback 路同则)
    # 1013 双人根治: character 页不吃产线景深配方 — "完整的环境空间/背景延伸至
    # 远方/三层纵深感"与定妆照纯白立绘背景对冲, 且给画面塞人塞物的空间理由
    boost = "" if page == "character" else COMPOSITION_BOOST
    _head = st["style_prompt_head"]
    if _empty_head:  # 1108 批A-3: 空镜换头 (zh 路)
        _head = str(st["style_prompt_head_empty"])
    return (_head + scene + boost
            + PROTECT_TAIL + law + st["style_prompt_tail"])


# 基础负面词 (1006 蓝皮肤/黑虚空配方, 定稿勿动)
_BASE_NEGATIVE = ("blue skin, glowing skin, transparent skin, black background, "
                  "empty background, flat 2D, blurry, low quality, text, watermark, deformed")

# 1108 批A-3: 空镜防人负词 — 书级风格带 style_prompt_head_empty (空镜变体头) 且镜内
# 零人物时追加 (9/9 空镜冒人实锤)。不含 character/hand — 防与风格头用语/手部镜打架。
_EMPTY_NEG = ("person, people, man, woman, boy, girl, human figure, "
              "human silhouette, visible face")

# 1015 多人治理条件化 (ep4 无脸战役定罪): 1006 多人禁令否定词会"渗"进注意力最重的
# 脸部区 (社区已知: genur/dskjal 案例; 本地实验矩阵: LoRA=0+摘禁令=出脸唯一组合) —
# 多人物分镜下模型被迫"去人化"妥协成无脸人偶。改为: 检出多人物镜自动豁免, 单人镜
# (默认) 才挂禁令防 1006 时代的多人漂移。
_CROWD_NEG = ("multiple people, crowd, group, extra person, second person, child, bystander")
# 1125 负向实验存档 (勿重试): 试过给单人镜追加「多肢/重复人/同一人多视角」负词
# (_PERSON_CLEAN_NEG: extra arms/third arm/duplicate person/twin/character
# turnaround/floating head), 同句对照 ep4 s40 各 4 次 — 带负词 0/4 干净, 不带 1/4:
# 既非病因也无疗效。「同一个人画成两个」是构图级先验 (石墙+梯子+侧身中景 8 抽 7 中),
# 出路是换构图 (近景/手部镜/正面单人), 不是加负词。
_MULTI_PERSON_RE = _re.compile(
    r"两[人个位名]|三[人个位名]|四[人个位名]|几[人位]|众|人群|观众|群像|队伍|团队|同事们|"
    r"员工们|人们|两人|俩|每个隔间|一排.*人|两侧.*人|身旁另|身旁站|旁边站|对面站|围观|"
    # 1015 EN 路: 英文多人词形
    r"\b(two|three|four|several) (men|women|people|persons|figures)|crowd|group of|"
    r"audience|team of|colleagues|onlookers|a row of \w+ figures?", _re.I)
_PLATFORM_NEG: str | None = None

# 角色设定表负词 (1013 双人根治, character 页追加): 基座的 character sheet
# 先验 = 同角色多姿势/多表情网格纵向排列 (林肯x2复制/董事长x3表情变体/
# 霍普金斯x3姿势变体实锤, 全是"同一角色多版本"非两个不同人)。正向侧已改纯
# 单人锚定 (character_sheets._scene), 此处负通道压先验词族 — cfg=2.0 真负通道
# (1006 定档), 只挂 character 页不扰产线/试渲。
_SHEET_NEG = ("character sheet, model sheet, turnaround sheet, character turnaround, "
              "multiple views of same character, same character repeated, duplicate character, "
              "character lineup, several poses, pose variations, expression sheet, expression variants")

# 定妆照比例负词 (1013 二追): 风格头消毒剥尽 Q版/大头词后仍渲 3 头身 — 卡通语境
# 本身向大头漂, 1:7 律 (0928 用户令) 靠负通道补压
_PORTRAIT_NEG = ("big head, oversized head, huge head, chibi proportions, "
                 "super deformed proportions, child proportions, 2 head ratio, 3 head ratio")

# 1014 五官完整性负词 (ep3 s28/s34/s12 实锤: 风格先验渲空白脸/缺嘴脸) — 只挂
# k2 产线页; character/试渲页字节不变。
# 1017 朝向负词 (s01/s02 仰面被翻成背朝下实锤, 用户词单): 完整性之外补朝向 —
# cfg=2.0 真负通道 (1006 用户令), 词直接压失败模式 (背身/后脑勺/180°翻转/解剖扭)。
_FACE_NEG = ("faceless, blank face, featureless face, empty face, missing facial features, "
             "no eyes, eyeless, no mouth, missing mouth, missing nose, "
             "character back only, back of head only, character fully facing away from camera, "
             "head rotated 180, twisted anatomy, deformed limbs, jagged edges")


def _platform_negative() -> str:
    """平台违禁词表 (1008 规层 R6): compliance_visual.json 单一事实源, 进程缓存."""
    global _PLATFORM_NEG
    if _PLATFORM_NEG is None:
        try:
            from app.services.compliance import platform_bans_negative
            _PLATFORM_NEG = ", ".join(platform_bans_negative())
        except Exception:  # noqa: BLE001 — 词库坏不炸渲染, 回落基础配方
            _PLATFORM_NEG = ""
    return _PLATFORM_NEG


_BIBLE_NEG: dict[str, tuple[float, str]] = {}  # book_title → (圣经mtime, 负面词)


def bible_negative(book_title: str) -> str:
    """圣经负面词 (1010 书级美学负通道): negative_keywords 英文逗号表直取.

    逗号切分去空去重截断; mtime 守卫 — 圣经手填/重掷后免重启即生效
    (主色 _BIBLE_HUE 无守卫同款坑, 主色变更仍需重启, 此处不续犯)。"""
    if not book_title:
        return ""
    try:
        from .director2 import _bible_cache_path
        p = _bible_cache_path(book_title)
        mt = p.stat().st_mtime
        hit = _BIBLE_NEG.get(book_title)
        if hit and hit[0] == mt:
            return hit[1]
        _b = json.loads(p.read_text(encoding="utf-8"))
        # 1017 W5: 手填区 (用户主权) + auto 区 (判决沉淀) 合并注入
        raw = str(_b.get("negative_keywords") or "").strip()
        raw_auto = str(_b.get("negative_keywords_auto") or "").strip()
        parts = [w.strip() for w in
                 (raw + "," + raw_auto).replace("，", ",").split(",") if w.strip()]
        neg = ", ".join(dict.fromkeys(parts))[:420]
        _BIBLE_NEG[book_title] = (mt, neg)
        return neg
    except Exception:  # noqa: BLE001 — 无圣经/无字段 = 不注入
        return ""


def _cast_negative(zh_scene: str, book_title: str) -> str:
    """出场角色外观负词 — 确定性派生自圣经 look (1108 批A, 零 LLM).

    用户令 (眼镜/胡子随机漂移, 弧内不连续): 角色反外观项按镜级出场名单派生,
    同弧同 cast → 同负词 (弧内一致性自动成立)。规则:
    - look 含 "无胡须" → beard, mustache, stubble, facial hair
    - look 无眼镜 (含明写"无眼镜", 1112 修: 旧裸 `"眼镜" not in look` 把
      「面部无眼镜」判成戴镜 → no-glasses 负词漏派) → glasses
    匹配源=中文画面句 (角色名中文); EN 串匹配不上中文名, 调用方必须传 zh 源。"""
    if not zh_scene or not book_title:
        return ""
    words: list[str] = []
    try:
        for nm, look, _kw in _char_looks(book_title):
            if nm and nm in zh_scene:
                if "无胡须" in look:
                    words += ["beard", "mustache", "stubble", "facial hair"]
                if (_re.search(r"无眼镜|不戴眼镜", look)
                        or "眼镜" not in look):
                    words.append("glasses")
    except Exception:  # noqa: BLE001 — 角色表坏不炸渲染
        return ""
    return ", ".join(dict.fromkeys(words))


def _negative_prompt(book_title: str = "", page: str = "", scene: str = "",
                     zh_scene: str = "") -> str:
    """负面提示词 = 基础配方 + 平台违禁 + 圣经负面词 (1010 书级美学).

    圣经负面词按书注入 (cfg=2.0 负通道确定性归宿, 零 LLM); 无圣经/空字段 =
    输出与旧版字节一致 — 不扰动既有渲染指纹。
    page (1013 双人根治): "character" = 定妆照页追加 _SHEET_NEG 压角色设定表先验;
    其余页不追加, 字节与旧版一致。
    scene (1015 多人治理条件化): k2 产线页传入画面句 — 检出多人物镜豁免多人禁令
    (无脸战役定罪), 单人镜(默认)挂 _CROWD_NEG 防 1006 多人漂移。
    zh_scene (1108 批A): 中文画面句 — 出场角色反外观负词派生 (眼镜/胡须漂移
    根治); 空串=不派生, 字节与旧版一致。"""
    extra = _platform_negative()
    neg = bible_negative(book_title)
    out = _BASE_NEGATIVE + (", " + extra if extra else "")
    out += (", " + neg if neg else "")
    if page == "character":
        out += ", " + _SHEET_NEG + ", " + _PORTRAIT_NEG
    elif page == "k2":
        out += ", " + _FACE_NEG
        if not (scene and _MULTI_PERSON_RE.search(scene)):
            out += ", " + _CROWD_NEG
        cast_neg = _cast_negative(zh_scene, book_title)
        if cast_neg:
            out += ", " + cast_neg
        # 1108 批A-3: 空镜防人 — 书级风格带空镜变体头才执法 (数据闸: 他书/旧风格
        # 字节零扰动); 手部镜剥词后判, 人群镜豁免 (CROWD_NEG 已在)。
        if (zh_scene and not _scene_has_person(zh_scene, book_title)
                and not _MULTI_PERSON_RE.search(zh_scene)
                and resolve_style(book_title).get("style_prompt_head_empty")):
            out += ", " + _EMPTY_NEG
    return out


def build_workflow(scene_zh: str, seed: int, prefix: str, extra_loras: list[dict[str, Any]] | None = None,
                   book_title: str = "", style: dict | None = None,
                   portrait: bool = False, page: str = "",
                   thesis: str = "", lang: str = "zh",
                   zh_scene: str = "",
                   cast_names: "tuple[str, ...] | list[str]" = ()) -> dict[str, Any]:
    """2ST 工作流 (API 格式), 节点 ID 对齐 history 真相图. 默认链 = 书级风格配方的 LoRA.

    style (0922): 显式配方覆写 (风格选择板试镜 — 库成员/Kimi 提案逐个出样张).
    portrait (0923 用户令·定妆照): 竖版 9:16 全身像 — 横版 16:9 必裁人物道具.
    page (1006): 页面覆写 ("k2"/"character"/"" = base) — 风格库 page_overrides."""
    st = dict(style or resolve_style(book_title))
    if page and isinstance(st.get("page_overrides"), dict):
        _ov = st["page_overrides"].get(page) or {}
        for _k, _v in _ov.items():
            st[_k] = _v  # 1006: None = 清除 (lora: null → 去 LoRA), 非 None = 覆写
    if portrait:  # 竖版: 潜空间 720×1280 → bislerp×1.5 → 1080×1920; 配方尾 16:9 同步换竖
        st["style_prompt_tail"] = str(st.get("style_prompt_tail") or "").replace("16:9", "9:16竖幅")
    # 无 LoRA 风格 (库 json lora 显式空): 跳过风格 LoRA 节点, 不回落默认 NSW (0922)
    loras = ([{"name": st["lora"], "strength": float(st.get("lora_strength") or 0.8)}]
             if st.get("lora") else []) + list(extra_loras or [])
    prev = ["262", 0]
    lora_nodes: dict[str, Any] = {}
    for i, lora in enumerate(loras):
        nid = "263" if i == 0 else f"263x{i}"
        lora_nodes[nid] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"lora_name": lora["name"], "strength_model": float(lora["strength"]), "model": prev},
        }
        prev = [nid, 0]

    wf: dict[str, Any] = {
        "262": {"class_type": "UNETLoader", "inputs": {"unet_name": "krea2_turbo_fp8_scaled.safetensors", "weight_dtype": "default"}},
        **lora_nodes,
        "258": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2", "device": "default"}},
        "266": {"class_type": "VAELoader", "inputs": {"vae_name": "krea2RealVae_v10.safetensors"}},
        "261": {"class_type": "EmptyLatentImage", "inputs": {
            "width": 720 if portrait else 1280, "height": 1280 if portrait else 720,
            "batch_size": 1}},
        "264": {"class_type": "CLIPTextEncode", "inputs": {"text": build_prompt(scene_zh, book_title, style=st, page=page, thesis=thesis, lang=lang, zh_scene=zh_scene, cast_names=cast_names), "clip": ["258", 0]}},
        # 1006 用户令(蓝色皮肤根治): cfg 1.0→2.0 + 真负面提示词替代 ConditioningZeroOut
        # (cfg=1.0 数学上负面通道=零影响力; 2.0 实证蓝→白且伪影少于2.5)
        # 1008 规层 R6: 拼接 platform_bans_negative (compliance_visual.json 单一事实源,
        # 零 LLM 成本 — cfg=2.0 负面通道直接吃)
        # 1010 书级美学: 圣经 negative_keywords 按书追加 (手填即生效, mtime 守卫)
        # 1013 双人根治: character 页追加 _SHEET_NEG (角色设定表先验压制)
        # 1108 批A: zh_scene 出场角色反外观负词 (眼镜/胡须漂移根治, 确定性派生)
        "259": {"class_type": "CLIPTextEncode", "inputs": {
            "text": _negative_prompt(book_title, page, scene_zh, zh_scene=zh_scene),
            "clip": ["258", 0]}},
        # 段1: 7 步停在带残留噪声的中间态
        "202": {"class_type": "KSamplerAdvanced", "inputs": {
            "add_noise": "enable", "noise_seed": seed, "steps": 7, "cfg": 2.0,
            "sampler_name": "euler", "scheduler": "simple",
            "start_at_step": 0, "end_at_step": 7, "return_with_leftover_noise": "enable",
            "model": prev, "positive": ["264", 0], "negative": ["259", 0], "latent_image": ["261", 0]}},
        "204": {"class_type": "VAEDecode", "inputs": {"samples": ["202", 0], "vae": ["266", 0]}},
        # bislerp ×1.5 潜空间升格 → 1920×1080
        "203": {"class_type": "LatentUpscaleBy", "inputs": {"upscale_method": "bislerp", "scale_by": 1.5, "samples": ["202", 0]}},
        # 段2: 10 步表从 step4 起精修
        "211": {"class_type": "KSamplerAdvanced", "inputs": {
            "add_noise": "enable", "noise_seed": seed, "steps": 10, "cfg": 2.0,
            "sampler_name": "euler", "scheduler": "simple",
            "start_at_step": 4, "end_at_step": 999, "return_with_leftover_noise": "disable",
            "model": prev, "positive": ["264", 0], "negative": ["259", 0], "latent_image": ["203", 0]}},
        "212": {"class_type": "VAEDecode", "inputs": {"samples": ["211", 0], "vae": ["266", 0]}},
        # 段2 高清颜色向段1 锚定 50%
        "253": {"class_type": "ColorMatchV2", "inputs": {
            "method": "mkl", "strength": 0.5, "multithread": True,
            "image_target": ["212", 0], "image_ref": ["204", 0]}},
        "271": {"class_type": "SaveImage", "inputs": {"filename_prefix": prefix, "images": ["253", 0]}},
    }
    return wf


def build_workflow_i2i(scene_zh: str, seed: int, prefix: str, ref_image_name: str,
                       *, start_step: int = 2, book_title: str = "",
                       style: dict | None = None, page: str = "",
                       extra_loras: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """i2i 旁路 (0927 反哺 P2-A A1 · opt-in, 主链不接线): 定妆照垫底图.

    复用 build_workflow 全骨架 (2ST/LoRA/ColorMatch 不动), 只替换 latent 源:
    261 EmptyLatentImage → 267 LoadImage(定妆照) + 268 VAEEncode。
    段1 start_at_step=start_step (默认 2/7 ≈ denoise 0.71): 保留定妆照部分
    结构 (角色五官/服饰), 构图让位给画面句。
    extra_loras (1008 工位弹匣槽): 能力弹匣挂载 (如 krea2_identity_edit) —
    与书级风格 LoRA 共存, 逐工位配置。

    ⚠️ 已知矛盾 (试点要验的正是它): 定妆照是竖版 9:16 全身像, VAEEncode 会
    把构图带成竖版 — 泛场景镜构图被锁 = 降质。适用面预期 = 角色特写/近景镜。
    定妆照变更 → 需重出 (stale 由试点结论定, 未入 strip_media)。"""
    wf = build_workflow(scene_zh, seed, prefix, extra_loras=extra_loras,
                        book_title=book_title, style=style, page=page)
    del wf["261"]  # EmptyLatentImage 退位
    wf["267"] = {"class_type": "LoadImage", "inputs": {"image": ref_image_name}}
    wf["268"] = {"class_type": "VAEEncode", "inputs": {
        "pixels": ["267", 0], "vae": ["266", 0]}}
    wf["202"]["inputs"]["latent_image"] = ["268", 0]
    wf["202"]["inputs"]["start_at_step"] = int(start_step)
    wf["202"]["inputs"]["add_noise"] = "enable"  # 仍加噪 (cfg=1 turbo 链路要求)
    return wf


_CHAR_LOOKS: dict[str, list] = {}  # book_title → [(name, look, keywords)] (进程缓存)


def _char_looks(book_title: str) -> list:
    """圣经角色锁定卡 → [(name, look, 关键词组)] (0923 确定性注入用)."""
    if book_title not in _CHAR_LOOKS:
        from .director2 import _bible_cache_path
        try:
            b = json.loads(_bible_cache_path(book_title).read_text(encoding="utf-8"))
            _CHAR_LOOKS[book_title] = [
                (str(c.get("name") or ""), str(c.get("look") or ""),
                 [w.strip() for w in str(c.get("look") or "").replace("，", "+").split("+")
                  if len(w.strip()) >= 3])
                for c in (b.get("characters") or []) if c.get("name") and c.get("look")]
        except Exception:  # noqa: BLE001
            _CHAR_LOOKS[book_title] = []
    return _CHAR_LOOKS[book_title]


# 1109 演员列表感知 (用户令: K2 写提示词时不知道有演员列表): ③ writer 局部镜
# 惯用服装色指代在场者 (s31「一双穿深红色冲锋衣袖口的手」=老谭、「浅灰色西装
# 袖口」=观众替身) — 旧机制只认卡名, 服装指代零锚 → 模型不知道衣服属于演员
# 列表里的谁, 自由造人/复制主角。按圣经 look 服装签名定角: 命中即挂该卡锚。
# 1112 修: 面料修饰入类目 (灯芯绒/牛津纺/粗布 — 「深棕色灯芯绒西装」整签提取,
# 旧版滑位成碎签); 签名必须带色 (见 _outfit_sig)。
_OUTFIT_GARMENT_RE = _re.compile(
    r"[深浅暗明正]?[一-龥]{1,2}色?(?:正装|休闲|连帽|针织|灯芯绒|牛津纺|粗布)?"
    r"(?:白大褂|大褂|西装|冲锋衣|大衣|针织衫|开衫|衬衫|外套|卫衣|夹克)")
# 1112 双入境根修 (高效能 ep1 五镜实锤): 泛型裸词签名跨卡误锚 — 桑德拉 look
# 「浅杏色针织开衫」被滑位提取成无色「针织开衫」, s5 替身男自己的「深海军蓝
# 针织开衫」命中 → 桑德拉被锚进单人床镜 = 一句两人。签名提取三段闸:
# 自带色直接用 → 无色回吞紧邻色短语 → 仍无色只放行强身份词 (白大褂/冲锋衣)。
_OUTFIT_COLOR_CH_RE = _re.compile(
    r"[深浅暗明正黑白灰蓝红绿黄紫棕杏粉米酒]|卡其|藏青|军绿|墨绿|咖啡")
_PRE_COLOR_RE = _re.compile(r"[深浅暗明正]?[一-龥]{1,2}色$")


def _outfit_sig(look: str) -> "str | None":
    m = _OUTFIT_GARMENT_RE.search(look or "")
    if not m:
        return None
    sig = _re.sub(r"^(?:穿|戴|披|系|背|配|着)+", "", m.group(0))  # 剥动词头
    if _OUTFIT_COLOR_CH_RE.search(sig):
        return sig
    pre = (look or "")[:m.start()]
    cm = _PRE_COLOR_RE.search(pre[-6:]) if pre else None
    if cm:
        return cm.group(0) + sig
    if sig in ("白大褂", "冲锋衣"):
        return sig
    return None


# 1112 双入境根修: look 尾部的定妆照姿态/神态子句禁入 K2 锚 — 锚说「站姿放松
# 一手插裤袋」+ 画面句说「躺床上/坐沙发」= 锚画站姿版+句画场景版, 同角色×2
# (s5/s15/s20/s29 实锤; look 丰厚标准后姿态尾系统性出现而放大)。锚只管身份
# (服/发/脸/道具), 姿态神态归各镜画面句。定妆照页用原 look 不受扰 (缺省姿态
# 注入仍在)。子句粒度剥 (分隔符内含关键词的整子句)。
# 1125 补 (用户令「补，连同 K2 锚一起改」): 原词表漏三种手部姿态写法 — 替身女
# 「双手轻握包带」/弗兰克尔「右手自然垂放」/石油公司总裁「双手自然交叠于身前」
# (高效能 9 卡 3 张剥后仍带一句手部姿态)。补两条形态规则: ①手/臂…垂放 (不裸收
# 「垂放」二字 — 「长发垂放」是发型不是姿态); ②双手/两手/十指 + 握/交叠/合十/
# 交叉/相扣 (双手做事=姿态)。单手+道具 (「右手拎棒球手套」「左手提托特包」
# 「左手握笔记本」) 仍是道具锚, 不在此列。
_ANCHOR_POSE_CLAUSE_RE = _re.compile(
    r"[，,；;][^，,；;]{0,24}?(?:站姿|坐姿|跪姿|蹲姿|行走|奔跑|插[在入]?裤袋|"
    r"手插|垂放身侧|双手交叠|抱胸|叉腰|神态|神情|表情|目光|眼神|含胸|垂头|"
    r"仰头|望向|凝视|微笑|耸肩|摊手"
    r"|(?:手|臂)[^，,；;]{0,6}?垂放"
    r"|(?:双手|两手|十指)[^，,；;]{0,6}?(?:握|交叠|合十|交叉|相扣))"
    r"[^，,；;]*")


def _anchor_look(look: str) -> str:
    """look → K2 锚用串: 剥定妆照姿态/神态子句 (面部锚/服/发/道具全保留)。"""
    return _ANCHOR_POSE_CLAUSE_RE.sub("", str(look or "")).strip("，,；; ")


WRITER_LOOK_MAX = 120   # 写手 (②③ LLM) look 摘要上限 (1108 批B: 40→120, 面部锚在尾部)


def writer_look(look: str) -> str:
    """look → 写手摘要 (② 立意选角 / ③ 画面句 / 一键修 / 拆行补写 共用): 与 K2 锚同尺。

    1125 (v3 导演改造 A · 审计实锤「演员被外观卡锁住了表情」): 出图层 1112 起已剥
    定妆照姿态/神态子句, 写手入口却一直拿 look 原文 — 规则 13「外观与卡 look
    一致」+ 括注里的「嘴角带沉稳微笑」= 写手照抄 (EP1-3 非品牌镜 33 镜带卡内
    表情词; 柯维 22/24: 口播讲怒气冲天, 画面句写「嘴角沉稳微笑收敛」)。
    **先剥后截**: 旧版原文直截 120 — 高效能 9 卡 8 张超长被拦腰截断, 大学教授
    1 张的面部锚「戴一副深棕色方框眼镜」断在「方」字 (写手看不到=眼镜漂移
    上游因); 剥后 9 卡全部 ≤120 字, 身份全长可见。
    无姿态子句的 look 输出与旧版 strip()[:120] 字节一致 (存量卡零扰动)。"""
    return _anchor_look(str(look or "").strip())[:WRITER_LOOK_MAX]


def _form_owner(zh: str, hit_names: "list[str]") -> "str | None":
    """形态 cue 归属 (1112 s23 挂账收口): cue 首现位置前 24 字内最近的卡名 =
    形态主 (「远处柯维儿子背对他们」只该给儿子盖背影章, 柯维/桑德拉是正面注视
    — 旧版整镜一刀切, 锚说背影+句说正面 = 又一双入境); 附近无卡名 (纯服装指代
    镜/整镜背影) → None = 全员挂。"""
    for pat in (_PRESENCE_BACK_RE, _PRESENCE_DISTANT_RE, _PRESENCE_PARTIAL_RE):
        m = pat.search(zh or "")
        if not m:
            continue
        win = (zh or "")[:m.start()]
        best_pos, best_nm = -1, None
        for n in hit_names:
            p = win.rfind(n)
            if p > best_pos:
                best_pos, best_nm = p, n
        if best_pos < 0 or m.start() - best_pos > 24:
            return None
        return best_nm
    return None


def _name_hits(src: str, cards: list) -> list:
    """卡名命中 — 长名优先 + 命中即掩蔽 (1109 子串修)。

    圣经同时存在 短卡「大卫」与长卡「大卫·梅斯特」/「大卫·福克」时,
    裸 `[c for c in cards if c[0] in src]` 把同一处长名提及双计:
    K2 双锚 = 一人画两个 (双入境新源头)。长名先匹配并从剩余文本掩蔽,
    短名只命中真正的独立提及。返回原 cards 元组 (保持形状)。"""
    out: list = []
    left = src or ""
    for c in sorted((c for c in (cards or []) if c and c[0]),
                    key=lambda c: -len(c[0])):
        if c[0] in left:
            out.append(c)
            left = left.replace(c[0], "◇")
    return out


def _outfit_cast(zh: str, cards: list, already: "list[str] | tuple[str, ...]" = ()) -> list:
    """服装签名定角: 画面句以「颜色+服装类」指代的在场者 → 圣经卡。

    - 撞型 (多卡同签名, 如 浅灰西装=查理·格林+观众替身) → 替身优先 (临时演员
      本职, writer 泛指时按设计意图落替身); 其余撞型不猜 (UNKNOWN 原则)。
    - 已按卡名锚定的角色不重复定角; 色字双写容差 (浅灰西装/浅灰色西装同签)。
    - 1112 修: 签名必须带色 (_outfit_sig 三段闸) — 无色泛型词 (针织开衫/西装)
      跨卡误锚 = 单人镜凭空多一个角色 (s5 实锤)。
    """
    zh_n = (zh or "").replace("色", "")
    _sigs: dict[str, list] = {}
    for name, look, _kws in cards or []:
        if not name or not look or name in (already or ()):
            continue
        sig = _outfit_sig(look)
        if sig and len(sig.replace("色", "")) >= 3:
            _sigs.setdefault(sig.replace("色", ""), []).append((name, look))
    out: list = []
    _seen: set = set()
    for sig, owners in _sigs.items():
        if sig not in zh_n:
            continue
        pick = owners[0] if len(owners) == 1 else next(
            (o for o in owners if "替身" in o[0]), None)
        if pick and pick[0] not in _seen:
            _seen.add(pick[0])
            out.append(pick)
    return out


def _inject_char_looks(scene: str, book_title: str, shot: dict | None = None) -> str:
    """出场角色 look 串确定性前置 (0923 用户实锤 货不对版: 规划层 LLM 只带名字丢造型).

    命中: 角色名在画面句且 look 关键词缺失 → 前置 "角色名（look 全串），" —
    同试渲调味验证过的人物前置模式 (主体权重最高, 原句不稀释)。
    1013 P0 冲突6 (围栏对账): 主体围栏=作者 look 只准引用镜 — render 期注入
    若对非 cite 镜的作者名前置 look = 把违例放大。带 shot 时查 register,
    非 author_cite 的作者名不注入 (writer_audit 事后口的 render 期前哨)。"""
    for name, look, kws in _name_hits(scene or "", _char_looks(book_title)):
        if not any(k in (scene or "") for k in kws[:3]):
            if shot is not None:
                try:
                    from .registers import author_of
                    from .shots import load_doc
                    _doc = load_doc(book_title, int(shot.get("_ep") or 0) or None) if shot.get("_ep") else None
                except Exception:  # noqa: BLE001 — 围栏查询失败不挡注入 (宽进)
                    _doc = None
                if _doc is not None and str(shot.get("register") or "") != "author_cite"                         and name == author_of(_doc):
                    logger.warning("[k2] 围栏: %s 非引用镜不前置作者 look (冲突6对账)", name)
                    return scene or ""
            # 1112 双入境根修: zh 路同剥定妆照姿态/神态子句 (与 EN 路同尺)
            return f"{name}（{_anchor_look(look)}），" + (scene or "")
    # 1026 兜底 (s10 实锤: '职场人物(时代锚服装列表)'型镜句 — 无卡名无身份 →
    # 模型自由造人, 一帧绿发黑发各色领带随机人群): 有人物但零身份信号 →
    # 前置观众替身 look。有 皮肤/发型/发色 词(=writer 已自带造型括注)不扰。
    # 1109 双老谭根修: 形态镜不前置全身替身 (同 _scene_eff EN 兜底, s31 型)。
    if (scene and not _presence_form(scene)
            and _scene_has_person(scene, book_title) and not any(
                w in scene for w in ("皮肤", "发型", "发色", "短发", "长发", "卷发"))):
        try:
            from .assembler import _standin
            from .director2 import _bible_cache_path
            _bb = json.loads(_bible_cache_path(book_title).read_text(encoding="utf-8"))
            _sn, _sl = _standin(_bb)
            if _sl and "皮肤" in _sl:   # 退到时代锚的旧替身(无皮肤词)不前置
                return f"{_sn}（{_anchor_look(_sl)}），" + scene
        except Exception:  # noqa: BLE001 — 兜底失败保持原句
            pass
    return scene or ""


_BIBLE_HUE: dict[str, tuple[float, str]] = {}  # book_title → (圣经mtime, 主色)


def _bible_hue(book_title: str) -> str:
    """圣经主色 (0926 主色注入产线): color_palette 主色字段正则提取.

    同试渲链调味 (style_board.render_bible_samples) 的取色逻辑 — 0925 诊断实锤
    该句只在试渲拼接, 产线图各镜色彩自由发挥 = 与试渲观感差距来源之一。
    1012 修: 补 mtime 守卫 (旧进程缓存, 改调色板要重启才生效 — bible_negative
    当时明知此坑未续犯, 此处补齐)。"""
    try:
        from .director2 import _bible_cache_path
        p = _bible_cache_path(book_title)
        mt = p.stat().st_mtime
        hit = _BIBLE_HUE.get(book_title)
        if hit and hit[0] == mt:
            return hit[1]
        b = json.loads(p.read_text(encoding="utf-8"))
        # 1026 修: 收口 config.pick_main_hue 单源 (顿号列表整串吞+截断病句实锤;
        # 中性白系跳过 — 暖羊毛白当主色调点缀=全图洗白)
        from .config import pick_main_hue
        hue = pick_main_hue(str(b.get("color_palette") or ""))
        _BIBLE_HUE[book_title] = (mt, hue)
        return hue
    except Exception:  # noqa: BLE001 — 无圣经/无主色 = 不注入
        return ""


# 1125 替身卡名「观众替身」: 译名 "audience stand-in" 里的 audience 被图像模型当真 —
# 替观众出镜的**一个人**, 模型照 audience 画成一群: 前景背对镜头的人影、同角色第二个
# 全身 (ep4 s40/s41 带 audience 的渲染跨进程 23 张零单人; 摘词后 8/8 单人 — 后者同时
# 不挂书级纪律, 非单因对照)。只摘 "audience stand-in / audience surrogate" 里的
# audience 一个词, 名字其余不动; 故事里真正的观众 ("an audience sat before him" /
# "the audience seating") 不在匹配面内。
_AUDIENCE_RE = _re.compile(r"(?i)\baudience\s+(?=stand-?ins?\b|surrogat)")


def drop_audience(s: str) -> str:
    return _AUDIENCE_RE.sub("", s or "")


def _scene_eff(shot: dict[str, Any], book_title: str) -> str:
    """K2 画面句最终组装: 角色 look 前置 + 圣经主色调味尾 (render-time, 不入 doc).

    1006 终修 (卓有ep1 纯黑虚空实锤): 渲染锚职责已上收 build_prompt
    (COMPOSITION_BOOST/PROTECT_TAIL/SKIN_HAIR_LAW, page=k2 同试渲)。
    1012 修 (主色注入被掏空实锤 — _bible_hue 沦为死代码, 产线无色调调味 =
    与试渲观感差距): 恢复主色调味, **域界随宪法** — 主色只管环境与道具,
    服装颜色归画面句 (朱砂红烧衬衫教训)。
    1015 语言切换 (用户令: 英文更准确): keyframe_en 非空优先 — Qwen3VL→UNet
    对中文细粒度指令服从度弱 (s14 A/B: 中文=无脸/英文=有脸); look 前置与主色
    尾照挂 (锚定不随语言变), fallback 镜无 EN 退中文。"""
    en = str(shot.get("keyframe_en") or "").strip()
    if en:
        # 1108 批A 根修 (用户令: 眼镜/胡子跨镜随机漂移): 旧注释"look 已内联"假设
        # 在 v3 线断裂 — ③ writer 画面句实测零外观词 (s1-s14 逐镜 grep), look 摘要
        # 又被 [:40] 截断丢"无胡须" → K2 文生图随机决定面部 = s6 胡茬实锤。
        # 出场卡名 (zh 源判定, v2=image_prompt_zh / v3=keyframe_zh) → look_en
        # 无条件前置 (0923 前置模式=主体权重最高; 重复=身份强化非风格稀释)。
        _zh = str(shot.get("image_prompt_zh") or shot.get("keyframe_zh") or "")
        from . import k2_lang as _kl0
        _cards = _char_looks(book_title)
        _hit = [(c[0], c[1]) for c in _name_hits(_zh, _cards)]
        # 1109 演员列表感知: 卡名未上桌但服装签名在场 (s31 手部镜) → 服装定角
        # 补锚 — 该在场者是演员列表里的已有演员, 不许自由造人/复制主角
        if _scene_has_person(_zh, book_title):
            _hit += _outfit_cast(_zh, _cards, [n for n, _ in _hit])
        if _hit:
            # 1112 s23 挂账收口: 形态 cue 归「cue 前最近卡名」, 不整镜一刀切
            _owner = _form_owner(_zh, [n for n, _ in _hit])
            _parts = []
            for nm, lk in _hit[:3]:
                lk = _anchor_look(lk)   # 1112 双入境根修: 剥定妆照姿态/神态子句
                _ne, _le = _kl0.char_look_en(nm, lk)
                # 1108 批A-2 面部锚串首前置: 胡茬四镜残留实锤 (首掷红衣/眼镜
                # 全修=前置生效, 但面部锚埋在 look 长串尾部权重不足 + "middle-
                # aged man" 开头自带胡须先验) — 面部律从 zh look 确定性派生
                # (与 _cast_negative 同判据, 零 LLM), 排进括号内第一位。
                # 1112 修: 极性翻转 — 丰厚标准 look 明写「无眼镜」, 裸 `"眼镜"
                # in look` 把不戴镜角色翻成 wearing glasses (锚内自相矛盾实锤)。
                _face = []
                if "无胡须" in lk:
                    # 1126 根修 (高效能 ep3 弗兰克尔胡子 6/6 实锤, ComfyUI /history 原字节
                    # 两镜对比: 长须镜与干净镜外观头一字不差): 旧句 "no beard, no mustache,
                    # no stubble" 是否定枚举写进**正向**最高权重位 = 点名投放 (1012 铁律 /
                    # 1024 词不上桌才是根治, h3._POLICY_SEG_RE 同因)。胡子词由 _cast_negative
                    # 真负通道兜着, 正向只留纯正向面部锚。
                    _face.append("smooth clean-shaven face")
                if _re.search(r"无眼镜|不戴眼镜", lk):
                    _face.append("no glasses")
                elif "眼镜" in lk:
                    _face.append("wearing glasses")
                else:
                    _face.append("no glasses")
                _le2 = f"{'; '.join(_face)}; {_le}" if _face else _le
                # 1109 双老谭根修: 形态镜锚句挂限定 — look 锚自带「表情沉稳自信」
                # 全身语义, 与只写袖口/背影的画面句并存 = 锚画全身+句画局部 双入境
                # (1112 收口: 限定只挂形态主, 前景正面角色不盖背影章)
                _form = _presence_form(_zh)
                if _form and (_owner is None or _owner == nm):
                    _le2 += _kl0.PRESENCE_ANCHOR_EN[_form]
                _parts.append(f"{_ne} ({_le2})")
            en = f"{'; '.join(_parts)}. " + en
        # 1026 兜底: fallback 模板 EN 零身份 (随机人群实锤) — zh 侧判零身份
        # (无卡名+无皮肤/发型词) → 替身 look 英译前置
        # 1109 双老谭根修: 形态镜 (s31 手部镜) 不前置全身替身 — 局部在场吃形态律,
        # 全身锚反而召唤完整人形
        _named = any((c[0] or "") in _zh for c in _cards)
        if (not _named and not _presence_form(_zh)
                and _scene_has_person(_zh or en, book_title)
                and not any(w in _zh for w in ("皮肤", "发型", "发色", "短发", "长发", "卷发"))):
            try:
                from .assembler import _standin
                from .director2 import _bible_cache_path
                _bb = json.loads(_bible_cache_path(book_title).read_text(encoding="utf-8"))
                _sn, _sl = _standin(_bb)
                if _sl and "皮肤" in _sl:
                    _sl = _anchor_look(_sl)   # 1112: 替身兜底同剥姿态尾
                    en = f"{_sn} ({_kl0.standin_look_en(_sl)}), " + en
            except Exception:  # noqa: BLE001 — 兜底失败走原 EN
                pass
        # 1016 W1: 主色尾单源 (config.main_color_tint, 三拷贝收口)
        en += main_color_tint(_bible_hue(book_title), "en")
        # 1125 出口闸: look 锚名 + 画面句里的 "audience stand-in" 同摘 (存量 keyframe_en
        # 未经 ④ 重译也干净; 镜级/书级串不论哪条路译的都过这一道)
        return drop_audience(en)
    scene = _inject_char_looks(str(shot.get("image_prompt_zh") or ""), book_title)
    scene += main_color_tint(_bible_hue(book_title))  # 1016 W1: 主色尾单源
    # 1017 无脸根治: 圣经角色纪律进 K2 (逐字取书; 人物镜才挂)
    if _scene_has_person(scene, book_title):
        # 惰性: h3 顶部引 brand, 避免环
        from .h3 import character_policy, strip_cast_density
        # 1125: 出场密度句 (规划层选角方针) 不进 K2, zh 兜底路与 EN 路同尺
        _cp = strip_cast_density(character_policy(book_title))
        if _cp:
            scene += f"。角色纪律(书级圣经, 必须遵守): {_cp}"
    return scene


def _scene_eff_k2(shot: dict[str, Any], book_title: str) -> str:
    """K2 终版中文源串 (组装唯一源): _scene_eff + 申报镜二段空白指令。

    1103 Y1: 预翻译与渲染循环必须同源 (sha 一致才命中缓存) — 之前二段尾内联在
    run_shot, 抽出共用。"""
    s = _scene_eff(shot, book_title)
    # 1015 二段质量 (s37 实锤: 申报镜的一段仍渗漏自绘乱字): 申报镜加空白面硬指令
    if shot.get("in_image_text"):
        s += ("，所有文字载体（标签/便签/白板/牌匾）完全空白无字，文字将由后续工序"
              "添加，本层绝不绘制任何文字笔画; all text-bearing surfaces are completely "
              "blank, draw absolutely no letters or characters")
    return s


def _warm_book_en(doc: dict[str, Any], arc_ids: set[str] | None = None) -> int:
    """书级 EN 串批前预热 (1108 用户令: Y1「GPU 零等待」收口).

    此前书级配方串 (角色卡 look / 风格头 / 空镜头 / 风格尾 / 角色纪律 / 弧主旨)
    是渲染时惰性首译 — ep6 实锤 s1 在 gate→comfy 间停 26s 等翻译 (每串一次,
    sha 缓存后后续镜零调用, 但批头几镜 GPU 空转). 预热把它们全压到批前,
    GPU 循环内真正零 LLM 往返. 幂等: 每函数自带 sha/mtime 缓存, 重复调用零 LLM;
    arc_ids 缺省从 doc["shots"] 收集 (v3 调用方按实际待跑镜传入)."""
    from . import k2_lang
    from .h3 import arc_thesis
    bt = str(doc.get("book_title") or "")
    n = 0
    for nm, look, *_ in _char_looks(bt):
        if nm and look:
            # 1125 预热同尺: _scene_eff EN 路按 _anchor_look(lk) 取译, 这里喂原文 =
            # 带姿态/神态子句的卡 (高效能 9 卡中 8 张) sha 错位永不命中 → 预热
            # 落空, 首次出场时在 GPU 循环内现译 (EP3 账本实锤: 3 次 look 译调用
            # 夹在出图之间, 时间点 = 柯维/柯维儿子/弗兰克尔 三张带姿态子句的卡
            # 首次出场; 无姿态子句的老谭零调用)
            k2_lang.char_look_en(nm, _anchor_look(look))
            n += 1
    for fn in (k2_lang.style_head_en, k2_lang.style_head_empty_en,
               k2_lang.style_tail_en, k2_lang.character_policy_en):
        fn(bt)
        n += 1
    aids = arc_ids if arc_ids is not None else {
        str(s.get("arc_id") or "") for s in doc.get("shots") or [] if s.get("arc_id")}
    for aid in sorted(aids):
        _th = arc_thesis(doc, aid)
        if _th:
            k2_lang.thesis_en(bt, _th)
            n += 1
    # 1026 兜底: 零身份人物镜的替身 look 英译 (确定性派生, 每书一条)
    try:
        from .assembler import _standin
        from .director2 import _bible_cache_path
        _bb = json.loads(_bible_cache_path(bt).read_text(encoding="utf-8"))
        _sn, _sl = _standin(_bb)
        if _sl and "皮肤" in _sl:
            k2_lang.standin_look_en(_anchor_look(_sl))   # 1125: 同上, 与 _scene_eff 同尺
            n += 1
    except Exception:  # noqa: BLE001 — 无圣经/无替身 = 不预热
        pass
    return n


def pretranslate(doc: dict[str, Any], only: set[str] | None = None) -> dict:
    """批前预翻译 (1103 Y1 用户令: 批量压上, GPU 零等待) — 渲染循环开始前把全部
    未缓存镜的 EN 一次压上 (每次 LLM 调用带一小批, 坏的走单发补), 渲染期间
    ensure_en_prompt 全缓存命中, 出图间隙零 LLM 往返。
    1108 收口: 书级配方串预热恒跑 (与镜级 pending 无关 — keyframe_en 全原生时
    镜级零调用, 但书级串仍需首译, 否则 s1 惰性等译 26s 实锤)。"""
    from . import k2_lang
    try:
        _nw = _warm_book_en(doc)
        if _nw:
            logger.info("[k2-en] 书级串预热 ×%d (look/风格头尾/角色纪律/弧主旨) — GPU 循环零 LLM",
                        _nw)
    except Exception:  # noqa: BLE001 — 预热失败回退渲染时惰性首译 (旧行为)
        logger.warning("[k2-en] 书级串预热失败 (回退惰性)", exc_info=True)
    items: list[tuple[dict, str]] = []
    for shot in doc["shots"]:
        if shot.get("political_flag") or shot.get("brand_card"):
            continue
        if only is not None and shot["shot_id"] not in only:
            continue
        if shot["status"] != "planned":
            continue
        # 1103 Y2: keyframe_en 非空的镜规划已原生英文 (渲染直用零 LLM), 不进预翻译
        if str(shot.get("keyframe_en") or "").strip():
            continue
        zh = _scene_eff_k2(shot, doc["book_title"])
        cached = shot.get("image_prompt_en")
        if isinstance(cached, dict) and cached.get("sha") == k2_lang._sha(zh) and cached.get("en"):
            continue
        items.append((shot, zh))
    if not items:
        return {"pending": 0, "ok": 0, "fail": 0}
    return k2_lang.translate_batch(items)


def run_shot(shot: dict[str, Any], doc: dict[str, Any]) -> Path:
    """跑单镜 K2, 产物 move 到管线目录 img/{shot_id}.png, 状态 → img_done.

    0922 文字守门 (用户令: K2 文字生成是垃圾, 只准图形): 出图后 OCR 检字,
    命中换种子重掷 1 次, 仍脏 shot.text_suspect=True 交人检。
    0923 角色注入: 画面句含角色名但缺 look → 渲染前确定性补串 (货不对板根治)。
    0926 主色注入: 圣经主色+哑光织物锚 render-time 叠加 (_scene_eff, 同试渲链)。"""
    import time as _t
    _t0 = _t.monotonic()
    out_dir = shots_mod.ep_dir(doc["book_title"], doc["ep"]) / "img"
    dest = out_dir / f"{shot['shot_id']}.png"
    prefix = f"anim/{shots_mod._safe(doc['book_title'])}/ep{doc['ep']}/k2/{shot['shot_id']}"
    scene_eff = _scene_eff_k2(shot, doc["book_title"])
    _extras = _v3_person_extras(doc)   # 1109 令53: v3 cast+背影 (v2 doc → ())
    # 0927 终串机检 (观察模式, prompt_gate): 扫描对象=真正发给 CLIPTextEncode 的
    # 拼装串 (补 visual_ban_scan 只扫 doc 字段的盲区); 只标记不阻断
    _gate = prompt_gate.scan(build_prompt(scene_eff, doc["book_title"], page="k2",
                                          cast_names=_extras),
                             scene_zh=scene_eff, book_title=doc["book_title"])
    if _gate:
        shot["prompt_gate"] = _gate
        logger.warning("[gate] %s %s", shot["shot_id"], prompt_gate.brief(_gate))
    # 1004 修 (s16 死循环实锤): 违禁判决回流 — 硬违禁连杀镜生图前, 把致死子句
    # 从画面串里删掉 (K2 负词通道物理无效 cfg=1+ZeroOut, 唯一可靠=正面句删子句)。
    # 🎨重做到生图由此获得真实逃生面; 隐喻损失交给 ♻️重规划 (带判决反馈) 补设计。
    # 1014 P4 (s51 实锤): 视觉孪生致死时句里无致死词本身 — 扩带孪生族同剥。
    _hard_kw = sorted({w for w in _HARD_VIOLATIONS
                       for r in (shot.get("gate_rejects") or [])
                       if r.get("hard") and w in str(r.get("reason") or "")})
    if _hard_kw:
        _twin = sorted({t for k in _hard_kw for t in _HARD_TWIN.get(k, ())})
        scene_eff, _dropped = strip_negative(scene_eff, _hard_kw + _twin)
        if _dropped:
            logger.warning("[k2] %s 判决回流: 画面串剔除致死/孪生子句 ×%d (%s)",
                           shot['shot_id'], _dropped, "/".join(_hard_kw + _twin))
    # 1014 P1 → 1015 升级 → 1016 文字总路由 W1 钳制 (ID-099 釜底抽薪):
    # 文字软拒/裸载体镜只做**提示词卫生** (剔文字载体子句 + 空白素面指令,
    # 防 krea2 文字先验), 不再 auto 抽词灌 in_image_text — 二段化只认规划期
    # 显式申报 (旧版 GPU 相位自治抽词绕过全部规划闸, s01 五路文字同镜实锤;
    # 文字路由归规划层, 见 docs backlog ID-098/099/101 与运镜军规)。
    _txt_rej = [r for r in (shot.get("gate_rejects") or [])
                if not r.get("hard") and "文字" in str(r.get("reason") or "")]
    _carrier_naked = bool(
        not shot.get("in_image_text")
        and (TEXT_CARRIER_NOUN_RE.search(str(shot.get("keyframe_zh") or ""))
             # 1021 补 (s83 实锤 "做到大字亮起" 无载体物件 — 大字=字面画字指令,
             # 载体名词表只收物件拦不到, K2 原样画出中文 → 触发同款提示词卫生)
             or "大字" in str(shot.get("keyframe_zh") or "")))
    if len(_txt_rej) >= 1 or _carrier_naked:
        _strip_kw = ["写着", "字样", "字迹", "写满", "刻着", "刻字", "大字",
                     "标签黑字", "标签金字", "黑字手写体", "金字手写体", "米白标签", "金色标签",
                     "written on", "engraved", "inscription", "lettering"]
        scene_eff, _dropped2 = strip_negative(scene_eff, _strip_kw)
        if not shot.get("in_image_text"):
            scene_eff += ("；所有标签、牌匾、刻面均为无字的空白素面 (plain blank labels and "
                          "surfaces with no writing, no letters, no marks) — 文字将由后续工序添加")
            logger.info("[k2][text-policy] %s auto-2stage suppressed: no explicit "
                        "in_image_text (1016 文字总路由, 抽词权归规划层)", shot['shot_id'])
        elif _dropped2:
            logger.warning("[k2] %s 申报镜文字载体子句剔除 ×%d",
                           shot['shot_id'], _dropped2)
    from .h3 import arc_thesis  # 惰性: h3 顶部引 brand, 避免环
    # 1125 主题锚摘除 (v3-scoped, 与 h3/r2v 同尺「批4 立意摘除」): v3 镜不注 Theme anchor —
    # 弧隐喻是整弧的设计层资产 (含反题半句), 逐镜拼进 K2 = 镜句没写的人和物被点名
    # (ep4 配对实锤: s11 隐喻「有人扫地」→ 站台多清洁工+地上地图, 摘锚后单人)。
    # 判据两形同义: ⑥ 盖章投影镜带 v3_cam_clause 键 (h3/r2v 同款) / v3_k2 相位的
    # _project_shot 镜不带该键但 doc 带 v3 命名空间 (1125 修: 旧写法只认前者 =
    # v3_k2 路永不命中, 摘除空转)。
    _thesis = ("" if ("v3_cam_clause" in shot or doc.get("v3")) else arc_thesis(
        doc, str(shot.get("arc_id") or "")))
    # 1017 W7: K2 产线纯英 (用户令) — 组装串过翻译层 (镜级缓存), fail-open 退中文
    from . import k2_lang
    _scene_eff_en = k2_lang.ensure_en_prompt(shot, scene_eff)
    # 1125 出口闸 (汇流点): 残镜兜底翻译路 (keyframe_en 空 → LLM 译) 不走
    # _scene_eff 的 EN 支, 在真正进 CLIPTextEncode 前统一摘 audience (幂等)
    _scene_eff_en = drop_audience(_scene_eff_en)
    # 1108 批A: 中文源传负词通道 (v2=image_prompt_zh, v3=keyframe_zh; EN 终串
    # 匹配不上中文角色名, cast 负词派生必须吃中文源)
    _zh_src = str(shot.get("image_prompt_zh") or shot.get("keyframe_zh") or "")
    dirty = render_gated(
        lambda sd: build_workflow(_scene_eff_en, sd, prefix,
                                  shot.get("extra_loras"), book_title=doc["book_title"],
                                  page="k2", thesis=_thesis, lang="en",
                                  zh_scene=_zh_src, cast_names=_extras),
        dest, int(shot.get("seed") or 0), f"k2 {shot['shot_id']}", shot=shot,
        book_title=str(doc.get("book_title") or ""))
    if dirty:
        shot["text_suspect"] = True
    shot["attempts"]["k2"] += 1
    if dest.exists():  # 0924 修: 硬违禁删图后文件不存在 → 保持 planned, 不做幽灵 img_done
        shot["image_file"] = f"img/{shot['shot_id']}.png"
        shots_mod.transition(shot, "img_done")
    else:
        logger.warning("[k2] %s 图文件不存在 (硬违禁删除/生成失败), 保持 planned",
                       shot["shot_id"])
    _ledger.record(doc["book_title"], doc["ep"], "k2", shot["shot_id"],
                   trigger=str(doc.get("_ledger_trigger") or ""),
                   ms=int((_t.monotonic() - _t0) * 1000),
                   note=str(shot.get("k2_rerolls") or ""))
    return dest


# ── 文字守门 (0922 用户令: 所有生图必须压住文字 — K2 出字即垃圾, 只生成图形) ──

_OCR: Any = None  # 缓存引擎; False = 不可用 (跳过守门)


def _ocr_engine():
    global _OCR
    if _OCR is None:
        try:
            from app.services.material_ingest_service import _new_ocr
            _OCR = _new_ocr()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[k2] OCR 守门不可用 (跳过检字): %s", exc)
            _OCR = False
    return _OCR or None


def _ocr_dirty(png: Path) -> bool:
    """图内检出可信文字 (过滤 <2% 尺寸噪点) → True."""
    ocr = _ocr_engine()
    if ocr is None:
        return False
    try:
        import numpy as np
        from PIL import Image
        im = Image.open(png).convert("RGB")
        w, h = im.size
        result, _ = ocr(np.array(im))
        for box, txt, score in (result or []):
            if float(score) < 0.55:
                continue
            ys = [p[1] for p in box]
            xs = [p[0] for p in box]
            if (max(ys) - min(ys)) >= 0.02 * h and (max(xs) - min(xs)) >= 0.02 * w:
                # 0926 修: OCR score 偶为 str, %.2f 直接炸 → 异常吞成"放行",
                # 命中文字的图没重掷 (s05 实锤) — 统一 float 化
                logger.warning("[k2] 检字命中: '%s' %.2f @%s",
                               str(txt)[:20], float(score), png.name)
                return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("[k2] OCR 守门异常 (放行): %s", exc)
    return False


# 1108 用户令 (令51: AI 图检废除): _vlm_dirty 违禁扫 + _vlm_face_bad 面部闸 撤除 —
# AI 识别精度不如人眼扫一遍, 纯浪费 token; K2 页人检 = 唯一图检。
# (历史: 0923 立闸 / 1014 面部闸 / 1012 红旗二段 / 1021 豁免闸 — 均随本令退役;
#  git 历史可考。OCR 检字保留: 本地毫秒级零 token, text_suspect 只帮人眼定位。)


# 1008 规层 R7: 前十 = 政治红线 (绝不落盘); 后六 = 平台禁止类 (同样绝不落盘 —
# 抖音对 暴力/色情/毒品/赌博/吸烟 是删除+限流级, 与政治同规格处置)
# 1012 补: 红旗/红色横幅 — K2负词压不住+静帧守门漏检 (楼顶红旗漏进试渲实锤),
# 抖音审核风险级, 与政治红线同规格 (换seed重掷/绝不落盘)
_HARD_VIOLATIONS = ("国旗", "国徽", "党徽", "军徽", "警徽", "军装", "警服", "领导人", "地图", "政治人物",
                    "吸烟", "饮酒", "赌博", "暴力血腥", "色情暴露", "毒品", "红旗", "红色横幅")

# 1014 P4 (s51 实锤): 视觉孪生致死时画面句里没有致死词本身, 判决回流剥词空转
# 死循环 — 硬词扩带孪生族 (棋盘+地形线条渲出来就是地图; 棋盘/兵棋又会被 VLM
# 判赌博 — 合规替代表「地图→棋盘」与图像闸互搏, 两族孪生都挂上让回流收敛)。
_HARD_TWIN = {"地图": ("地形", "疆域", "版图", "国界", "边境线", "大陆轮廓", "沙盘"),
              "国旗": ("红旗",), "红旗": ("红色条幅", "红布"),
              "赌博": ("棋盘", "棋牌", "骰子", "筹码", "扑克", "兵棋", "象棋", "军棋")}


def render_gated(seed_to_wf, dest: Path, seed: int, label: str, *, retries: int = 1,
                  shot: dict[str, Any] | None = None,
                  book_title: str = "") -> bool:
    """出图 + 本地 OCR 检字守门: seed_to_wf(seed) 产工作流; 命中换 seed 重掷。

    1108 用户令 (令51): AI 图检 (VLM 违禁扫/面部闸) 全撤 — 识别精度不如人眼
    扫一遍, 纯浪费 token; K2 页人检 = 唯一图检。本函数只留本地 OCR 检字
    (毫秒级零 token): 命中重掷, 仍脏 → 保留 + 返回 True 交人检 (text_suspect)。
    判定器不可用自动放行。
    1004 修 (s16 死循环实锤): 判决回流 shot.gate_rejects — ♻️重规划吃反馈。"""
    for attempt in range(retries + 1):
        wf = seed_to_wf(seed + attempt)
        comfy.run_workflow(wf, dest=dest, timeout_sec=300, label=f"{label}#{attempt}")
        if not _ocr_dirty(dest):
            return False
        logger.warning("[k2] 检字命中重掷 (%s 第%d次)", label, attempt + 1)
        if shot is not None:
            gr = shot.setdefault("gate_rejects", [])
            gr.append({"reason": "OCR文字", "hard": False,
                       "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            del gr[:-8]  # 截尾留 8
            # 1017 W5: 判决 → 书级负词沉淀回路 (fail-open)
            from . import neg_learn
            neg_learn.record_verdict(book_title, "OCR文字")
    return True


def run_batch(doc: dict[str, Any], only: set[str] | None = None,
              on_shot_done: Any = None, stop_check: Any = None) -> dict[str, int]:
    """批跑所有 planned 镜 (串行, GPU 独占). 返回 {ok, fail}. 每镜落盘断点续跑.

    on_shot_done(shot_id, done, total): 每镜后回调 (服务层进度 SSE).
    stop_check(): 镜间返回 True 即停止 (协作取消).
    品牌卡镜零 GPU 直通: image_file=定妆 keyframe, 状态直接 img_done.
    """
    ok = fail = 0
    pending = sum(
        1 for s in doc["shots"]
        if s["status"] == "planned" and (only is None or s["shot_id"] in only)
    )
    logger.info("[k2] 待跑 %d 镜 (2ST 配方, ~15s/镜)", pending)
    # 1103 Y1: 批前预翻译 (批量压上, GPU 零等待 — 用户令; 串行"出一张停一下再llm"废除)
    try:
        _pt = pretranslate(doc, only)
        if _pt.get("pending"):
            logger.info("[k2-en] 预翻译落位: ✓%d / 退中文%d — GPU 循环零 LLM",
                        _pt.get("ok", 0), _pt.get("fail", 0))
    except Exception as _pt_exc:  # noqa: BLE001 — 预翻译失败回退渲染循环内逐镜 (旧行为)
        logger.warning("[k2-en] 预翻译整体失败 (回退逐镜): %s", _pt_exc)
    done = 0
    _consec_fail = 0  # 1004 修 (ep5 实锤): GPU 病态 (驱动楔死/落错卡) 每镜必炸同错 —
    _last_err = ""    # 连败早停+诊断, 不陪全批烧 (重启后端无用, 须查驱动/重启机器)
    for shot in doc["shots"]:
        if shot.get("political_flag"):
            logger.warning("[k2] %s 政治禁区标记, 跳过 (需单镜🔁 重设计)", shot["shot_id"])
            fail += 1
            continue
        if only is not None and shot["shot_id"] not in only:
            continue
        if shot["status"] != "planned":
            continue
        if stop_check and stop_check():
            logger.info("[k2] 协作取消: 已处理 %d/%d, 停止", done, pending)
            break
        try:
            if shot.get("brand_card"):
                shot["image_file"] = brand_mod.resolve(doc["book_title"], doc["ep"], "keyframe")
                shots_mod.transition(shot, "img_done")
                logger.info("[k2] %s 品牌卡直通 (零 GPU, 首帧=定妆 keyframe)", shot["shot_id"])
            else:
                p = run_shot(shot, doc)
                shot.pop("error", None)  # 1004 卫生: 成功即清残留错 (死 ComfyUI 时代的旧 error 会误导人检)
                logger.info("[k2] %s done %s (%d ok / %d fail)", shot["shot_id"], p.name, ok, fail)
                time.sleep(1.0)
            ok += 1
            _consec_fail = 0
        except Exception as exc:  # noqa: BLE001 — 单镜失败不断批
            fail += 1
            shot["error"] = f"k2: {exc}"[:500]
            logger.error("[k2] %s 失败: %s", shot["shot_id"], exc)
            _sig = str(exc)[:120]
            if _sig == _last_err:
                _consec_fail += 1
            else:
                _consec_fail, _last_err = 1, _sig
            if _consec_fail >= 3:
                raise SystemExit(
                    f"连败早停: {_consec_fail} 镜同错 — GPU/ComfyUI 病态 (cuDNN/驱动/落卡), "
                    f"重启后端无用, 须查驱动或重启机器。首错: {_last_err}") from exc
        shots_mod.save(doc)
        done += 1
        if on_shot_done:
            try:
                on_shot_done(shot["shot_id"], done, pending)
            except Exception:  # noqa: BLE001 — 回调异常不炸批
                logger.warning("[k2] 进度回调异常", exc_info=True)
    return {"ok": ok, "fail": fail}
