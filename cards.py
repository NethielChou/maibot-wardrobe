"""穿搭卡片渲染（v0.3.0 视觉重构）。

设计约束（不可破）：
- 固定 760px 宽、零外链（allow_network=False）、**严格无 emoji**
- 禁止 filter:blur() 与高开销模糊阴影（适配 SwiftShader 软件合成）
- 只吃 ViewOutfit，隐私层不可能泄露

版式：**分层自适应网格**（压缩总高度、消灭留白空洞）
```
Hero（左右分栏：标题+天气 | 今日配色条）
L1 主穿搭   top/bottom/onepiece/set/outer 合并自适应网格，Pantone 顶色带大卡
L2 配套     socks/shoes/wig/eyewear 合并自适应网格，28×28 紧凑卡
L3 嵌入     implant，仅非空时渲染（金属/科技纹理）
L4 细节     左 1.15 : 右 1 —— 左=首饰/配饰/随身分组行；右=妆造卡+香水化妆品
L5 贴身层   严格由 effective_mode 驱动（full 大卡 / count 计数条 / off 不渲染）
手记 reason
页脚
```

双主题用 data-theme 切换，不是两套 HTML。
"""

from __future__ import annotations

import html as html_lib
from typing import Any

from .visibility import ViewOutfit

# 单张卡片的渲染预算（毫秒）。卡片是零外链静态页，正常 2~4 秒出图；
# 给到 25s 是为了容下首次启动浏览器的冷启动，同时不让一张卡长期占住渲染槽位。
RENDER_TIMEOUT_MS = 25000

# 卡片固定宽度。显式声明 viewport，避免不同渲染端点按自己的视口重排导致留白或裁切。
CARD_WIDTH = 760
_VIEWPORT = f'<meta name="viewport" content="width={CARD_WIDTH}, initial-scale=1.0">'

# 色名 → 色值；生成时模型给的是中文颜色词，这里做受控映射
COLOR_HEX = {
    # 「白」用微暖米白，避免在浅色底上隐身；「透明」用于镜框/香水瓶
    "白": "#f4f4f0", "米白": "#f1e7d6", "奶白": "#f7f0e2", "透明": "#e8eef2",
    "黑": "#23232b", "灰": "#9aa0ab", "浅灰": "#c3c7ce", "银": "#d7dae2",
    "藏青": "#2c3a55", "navy": "#2c3a55", "蓝": "#5a8fd6", "浅蓝": "#a8cdf0", "深蓝": "#2f4a7a",
    "奶黄": "#f6e2a8", "黄": "#f2d24b", "米黄": "#f2e6c9", "驼": "#c8a37a", "卡其": "#c2b280",
    "橘": "#f0a04b", "橙": "#f0873c", "樱粉": "#f7c6da", "粉": "#f4a9c4", "红": "#d9534f",
    "酒红": "#8c2f39", "绿": "#7fb069", "墨绿": "#33544a", "紫": "#a98cd6", "浅紫": "#c9b8e8",
    "金": "#d4b03c", "棕": "#8b5e3c", "咖啡": "#6f4e37",
    # ── 国风／文学化颜色词（模型爱用，必须认得，否则全成灰块）──
    "月白": "#e8eef0", "素白": "#f2f2ec", "玉白": "#eef0e4", "珍珠白": "#f5f1e6",
    "墨黑": "#1e1e24", "墨灰": "#4a4c52", "黛色": "#3a3f4b", "黛": "#3a3f4b",
    "竹青": "#6f8f6a", "青碧": "#5fa8a0", "青玉": "#9dc4b0", "松石绿": "#4a9e8f",
    "松霜绿": "#8fb39a", "松绿": "#5e8b6a",
    "烟青": "#718b87", "栗色": "#754a36", "珠白": "#f5f1e6",
    "浅杏": "#f0d8bd", "杏": "#ecc79f", "藕荷": "#d8c4d8", "藕": "#e3cdd4",
    "靛蓝": "#3f5a8c", "靛": "#3f5a8c", "群青": "#3b4f9e", "天青": "#a8cfd8",
    "暗绯": "#a84b52", "绯": "#c95f68", "绛": "#7a2b33", "朱": "#c9433b",
    "缃": "#e8c25e", "琥珀": "#c98a2e", "茶": "#8a6a4a", "褐": "#6b5340",
    "檀": "#9c6b4a", "绛紫": "#5d3a5e", "烟": "#8d8f96",
}
FALLBACK_COLOR = "#cfcfd8"

# ── 织物材质：按品名关键词叠加轻量 CSS 纹理（零图片、零 blur）──
# key → 关键词元组；顺序敏感，先匹配的先命中。
# Codex 复核指出单字泛匹配会误伤：「纱巾」被「纱」画成蕾丝、「橡皮筋」被「皮」画成皮革。
# 所以这里**不用单字关键词**，只保留语义明确的词。
# 优先级说明：**纹样优先于材质**（条纹工装裤画条纹而不是工装布），
# 因为纹样是肉眼最先识别到的特征。
_TEX_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tex-lace",   ("蕾丝", "网纱", "纱裙", "薄纱", "镂空", "纱质")),
    ("tex-plaid",  ("格纹", "格子", "苏格兰", "千鸟格", "方格", "方格纹")),
    ("tex-knit",   ("针织", "毛线", "毛衣", "羊绒", "羊毛", "线衣", "罗纹针织", "粗花呢", "毛呢")),
    ("tex-stripe", ("条纹", "罗纹", "竖条", "横条", "细条纹")),
    ("tex-denim",  ("牛仔", "丹宁", "帆布", "工装", "卡其布")),
    ("tex-sheen",  ("皮革", "漆皮", "丝缎", "缎面", "绸缎", "丝绸", "金属", "镜面", "亮片", "皮质")),
    ("tex-tech",   ("义体", "核心", "仿生", "机械", "芯片", "关节", "脊椎", "骨骼", "魔导", "结晶", "符文")),
)

# ── 今日配色条：按槽位权重取色 ──
# 权重越大越靠前；隐私层**绝不参与**（防止反推）
_PALETTE_WEIGHT: tuple[tuple[str, float], ...] = (
    ("onepiece", 3.0), ("set", 3.0),
    ("top", 2.6), ("bottom", 2.6),
    ("outer", 2.2),
    ("shoes", 1.6), ("socks", 1.2),
    ("wig", 1.5), ("eyewear", 0.8),
    ("jewelry", 0.9), ("accessory", 0.7), ("prop", 0.5),
)


def _warn(ctx: Any, message: str) -> None:
    """渲染链路的日志兜底：ctx.logger 不可用时也不能让降级路径抛错。"""

    try:
        ctx.logger.warning(message)
    except Exception:  # noqa: BLE001 - 日志不可用不影响主流程
        pass


def color_of(value: str) -> str:
    """中文颜色词 → 色值。未知色走灰，不抛错。"""

    text = str(value or "").strip()
    if text in COLOR_HEX:
        return COLOR_HEX[text]
    # A compound name leads with its main colour. For overlapping words at
    # the same position, use the more specific colour (烟青 before 烟).
    matches = [(text.index(key), -len(key), value) for key, value in COLOR_HEX.items() if key in text]
    if matches:
        return min(matches)[2]
    return FALLBACK_COLOR


def texture_of(name: str) -> str:
    """按品名判断织物材质 class；认不出返回空串（不叠纹理）。"""

    text = str(name or "")
    for tex_class, keywords in _TEX_RULES:
        if any(kw in text for kw in keywords):
            return tex_class
    return ""


def _esc(text: Any) -> str:
    """所有进入 HTML 的文本都必须转义（数据来自模型生成）。"""

    return html_lib.escape(str(text or ""), quote=True)


# ══════════════════════ CSS ══════════════════════

_CSS_BASE = f"""
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:{CARD_WIDTH}px;padding:18px;}}
.card{{overflow:hidden;}}

/* ── Hero：左右分栏 ── */
.hero{{display:flex;align-items:flex-start;gap:20px;padding:20px 24px 16px;}}
.hero-main{{flex:1;min-width:0;}}
.kicker{{font-size:11.5px;letter-spacing:.22em;font-weight:800;text-transform:uppercase;}}
.title{{font-size:31px;font-weight:800;margin-top:4px;letter-spacing:.02em;}}
.date{{font-size:13px;margin-top:5px;font-weight:600;}}

/* ── 配色条 ── */
.palette{{flex:none;width:186px;text-align:right;}}
.palette-label{{font-size:10.5px;letter-spacing:.18em;font-weight:800;margin-bottom:6px;}}
.palette-bar{{display:flex;height:13px;overflow:hidden;}}
.palette-bar i{{display:block;height:100%;}}
.palette-words{{font-size:10.5px;margin-top:5px;line-height:1.5;font-weight:600;}}

/* ── 区块 ── */
.body{{padding:16px 22px 18px;}}
.sec{{margin-bottom:15px;}}
.sec:last-child{{margin-bottom:0;}}
.sec-h{{display:flex;align-items:center;gap:8px;font-size:11.5px;
       letter-spacing:.16em;font-weight:800;margin-bottom:9px;}}
.sec-h .num{{font-variant-numeric:tabular-nums;opacity:.55;font-size:10.5px;}}

/* ── L1/L5：Pantone 顶色带大卡 ── */
.grid-p{{display:grid;gap:9px;}}
.grid-p.c1{{grid-template-columns:1fr}}
.grid-p.c2{{grid-template-columns:1fr 1fr}}
.grid-p.c3{{grid-template-columns:1fr 1fr 1fr}}
.grid-p.c4{{grid-template-columns:1fr 1fr}}
.pcard{{overflow:hidden;position:relative;}}
.pband{{height:46px;position:relative;}}
.pchip{{position:absolute;right:5px;top:5px;font-size:9.5px;font-weight:800;
        padding:2px 5px;letter-spacing:.02em;}}
.pmeta{{padding:8px 10px 9px;}}
.pname{{font-size:16.5px;font-weight:800;line-height:1.25;}}
.pname.is-long{{font-size:14.5px;}}
.pslot{{font-size:11.5px;margin-top:3px;font-weight:700;opacity:.78;
        white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}}

/* ── L2/L3：紧凑横卡 ── */
.grid-c{{display:grid;gap:8px;}}
.grid-c.c1{{grid-template-columns:1fr}}
.grid-c.c2{{grid-template-columns:1fr 1fr}}
.grid-c.c3{{grid-template-columns:1fr 1fr 1fr}}
.grid-c.c4{{grid-template-columns:1fr 1fr}}
.ccard{{display:flex;align-items:center;gap:10px;padding:8px 10px;min-width:0;}}
.csw{{width:28px;height:28px;flex:none;position:relative;overflow:hidden;}}
.cmeta{{min-width:0;flex:1;}}
.cname{{font-size:14.5px;font-weight:800;line-height:1.25;
        white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}}
.cname.is-long{{font-size:13px;}}
.cslot{{font-size:10.5px;margin-top:2px;font-weight:700;opacity:.72;
        white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}}

/* ── L4：左右双栏 ── */
.dual{{display:flex;gap:13px;align-items:flex-start;}}
.dual-l{{flex:1.15;min-width:0;}}
.dual-r{{flex:1;min-width:0;}}
.dual.full .dual-l,.dual.full .dual-r{{flex:1;}}

/* 左：分组列表 */
.alist{{}}
.aitem{{display:flex;align-items:center;gap:8px;padding:5px 0;min-width:0;}}
.aitem + .aitem{{}}
.abar{{flex:none;position:relative;overflow:hidden;}}
.awrap{{min-width:0;flex:1;}}
.aname{{font-size:12.5px;font-weight:700;line-height:1.35;}}
.akind{{font-size:10px;font-weight:700;opacity:.6;margin-left:5px;}}

/* 右：妆造卡 */
.styling{{padding:10px 12px;}}
.styling + .styling{{margin-top:9px;}}
.srow{{display:flex;gap:7px;font-size:12px;line-height:1.55;}}
.srow + .srow{{margin-top:4px;}}
.sk{{flex:none;font-weight:800;letter-spacing:.06em;opacity:.72;}}
.sv{{min-width:0;}}
.sdiv{{border-top:1px dashed;margin:9px 0;}}
.tags{{display:flex;flex-wrap:wrap;gap:6px;}}
.tag{{display:inline-flex;align-items:center;gap:6px;font-size:11.5px;font-weight:700;
      padding:4px 9px 4px 6px;}}
.tdot{{flex:none;position:relative;overflow:hidden;}}

/* ── L5 贴身层计数条 ── */
.countbar{{font-size:12.5px;font-weight:700;padding:10px 13px;}}
.pbrand{{position:absolute;left:9px;top:7px;font-size:9.5px;font-weight:800;
         letter-spacing:.2em;}}

/* ── 手记 ── */
.note{{padding:11px 14px;}}
.note-l{{font-size:10.5px;letter-spacing:.18em;font-weight:800;margin-bottom:5px;}}
.note-t{{font-size:13px;line-height:1.62;font-weight:600;}}

/* ── 页脚 ── */
.foot{{display:flex;justify-content:space-between;align-items:center;
       padding:9px 22px 10px;font-size:11.5px;font-weight:700;}}

/* ══════════ 织物材质（零图片、零 blur）══════════ */
.pband.tex-knit,.csw.tex-knit,.abar.tex-knit{{
  background-image:repeating-linear-gradient(45deg,rgba(255,255,255,.22) 0 2px,transparent 2px 5px),
                   repeating-linear-gradient(-45deg,rgba(0,0,0,.10) 0 2px,transparent 2px 5px);}}
.pband.tex-plaid,.csw.tex-plaid,.abar.tex-plaid{{
  background-image:repeating-linear-gradient(0deg,rgba(0,0,0,.16) 0 3px,transparent 3px 13px),
                   repeating-linear-gradient(90deg,rgba(0,0,0,.16) 0 3px,transparent 3px 13px);}}
.pband.tex-stripe,.csw.tex-stripe,.abar.tex-stripe{{
  background-image:repeating-linear-gradient(90deg,rgba(255,255,255,.30) 0 3px,transparent 3px 8px);}}
.pband.tex-denim,.csw.tex-denim,.abar.tex-denim{{
  background-image:repeating-linear-gradient(90deg,rgba(255,255,255,.13) 0 1px,transparent 1px 3px),
                   linear-gradient(180deg,rgba(255,255,255,.16),rgba(0,0,0,.13));}}
.pband.tex-sheen,.csw.tex-sheen,.abar.tex-sheen{{
  background-image:linear-gradient(135deg,rgba(255,255,255,.52) 0%,transparent 38%,
                   rgba(0,0,0,.16) 100%);}}
.pband.tex-lace,.csw.tex-lace,.abar.tex-lace{{
  background-image:radial-gradient(circle at 3px 3px,rgba(255,255,255,.55) 1px,transparent 1.4px);
  background-size:6px 6px;}}
.pband.tex-tech,.csw.tex-tech,.abar.tex-tech{{
  background-image:linear-gradient(160deg,rgba(255,255,255,.46) 0%,transparent 32%),
                   repeating-linear-gradient(90deg,rgba(0,0,0,.13) 0 1px,transparent 1px 7px);}}
"""

# ── retro：深青细框 + 票据撕裂线 + 零模糊硬阴影 + 反白数字徽标 + 竖色条 ──
_CSS_RETRO = """
body{background:#efe9e0;}
.card{background:#fbf3e8;border:2px solid rgba(13,70,80,.82);border-radius:4px;
      box-shadow:0 3px 0 rgba(13,70,80,.18);}
.hero{background:#f3e3cc;border-bottom:2px solid rgba(13,70,80,.82);position:relative;}
.hero::after{content:"";position:absolute;left:0;right:0;bottom:-2px;height:0;
             border-bottom:2px dashed rgba(168,63,28,.5);}
.kicker{color:#a83f1c;}
.title{color:#0a4550;}
.date{color:#4a6b70;}
.palette-label{color:#a83f1c;}
.palette-bar{border:1.5px solid rgba(13,70,80,.82);border-radius:2px;}
.palette-words{color:#4a6b70;}
.body{color:#0a4550;}
.sec-h{color:#a83f1c;}
.pcard{background:#f1ece4;border:2px solid rgba(13,70,80,.82);border-radius:3px;
       box-shadow:3px 3px 0 rgba(13,70,80,.20);}
.pchip{background:#0a4550;color:#fbf3e8;border-radius:2px;}
.pband{border-bottom:2px solid rgba(13,70,80,.82);}
.pslot{color:#4a6b70;}
.pbrand{color:#fbf3e8;}
.ccard{background:#f1ece4;border:2px solid rgba(13,70,80,.82);border-radius:3px;}
.csw{border:1.5px solid rgba(13,70,80,.82);border-radius:2px;}
.cslot{color:#4a6b70;}
.aitem{border-bottom:1px solid rgba(13,70,80,.14);}
.abar{width:4px;height:15px;border-radius:1px;}
.aname{color:#0a4550;}
.akind{color:#a83f1c;}
.styling{background:#f1ece4;border:2px solid rgba(13,70,80,.82);border-radius:3px;}
.sk{color:#a83f1c;}
.sv{color:#0a4550;}
.sdiv{border-color:rgba(13,70,80,.30);}
.tag{background:#f1ece4;border:1.5px solid rgba(13,70,80,.82);border-radius:3px;color:#0a4550;}
.tdot{width:9px;height:9px;border:1px solid rgba(13,70,80,.6);border-radius:1px;}
.countbar{background:#f1ece4;border:2px dashed rgba(13,70,80,.5);border-radius:3px;color:#4a6b70;}
.note{background:#f3e3cc;border:2px dashed #a83f1c;border-radius:3px;}
.note-l{color:#a83f1c;}
.note-t{color:#0a4550;}
.foot{background:#f1ece4;border-top:2px solid rgba(13,70,80,.82);color:#4a6b70;}
"""

# ── soft：去内卡重描边 + 浅薰衣草底板 + 纯白卡 + 紫罗兰圆角竖条 + 胶囊圆点 ──
_CSS_SOFT = """
body{background:#f2eefb;}
.card{background:#fffdfb;border-radius:20px;border:1px solid #ece6f6;}
.hero{background:linear-gradient(135deg,#ffd9e8 0%,#e3dcff 52%,#d6ecff 100%);}
.kicker{color:#7b5ea7;}
.title{color:#2f2b3d;}
.date{color:#5f5878;}
.palette-label{color:#7b5ea7;}
.palette-bar{border-radius:7px;}
.palette-words{color:#5f5878;}
.body{color:#2f2b3d;}
.sec-h{color:#7b5ea7;}
.pcard{background:#fff;border:1px solid #ece6f6;border-radius:14px;}
.pchip{background:rgba(255,255,255,.94);color:#4a4160;border-radius:6px;}
.pband{border-radius:12px 12px 0 0;}
.pslot{color:#5f5878;}
.pbrand{color:rgba(60,50,80,.62);}
.ccard{background:#fff;border:1px solid #ece6f6;border-radius:12px;}
.csw{border-radius:8px;}
.cslot{color:#5f5878;}
.aitem{border-bottom:1px solid #f3eefb;}
.abar{width:9px;height:9px;border-radius:50%;}
.aname{color:#2f2b3d;}
.akind{color:#7b5ea7;}
.styling{background:#fdf4fb;border:1px solid #f0e2f5;border-radius:14px;}
.sk{color:#7b5ea7;}
.sv{color:#2f2b3d;}
.sdiv{border-color:#e8dcf2;}
.tag{background:#f7f4fc;border:1px solid #ece6f6;border-radius:999px;color:#2f2b3d;}
.tdot{width:9px;height:9px;border-radius:50%;}
.countbar{background:#f7f4fc;border:1px dashed #d8ccec;border-radius:12px;color:#5f5878;}
.note{background:#fdf4fb;border:1px solid #f0e2f5;border-radius:14px;}
.note-l{color:#7b5ea7;}
.note-t{color:#2f2b3d;}
.foot{background:#faf7ff;border-top:1px solid #ece6f6;color:#5f5878;}
"""

_FONT_RETRO = '"Bahnschrift Condensed","Bahnschrift","Noto Sans SC","Microsoft YaHei",sans-serif'
_FONT_SOFT = '"Microsoft YaHei","Noto Sans SC",system-ui,sans-serif'


def _css(theme: str) -> str:
    """拼出完整 CSS：基础版式 + 主题令牌。"""

    theme_css = _CSS_SOFT if theme == "soft" else _CSS_RETRO
    font = _FONT_SOFT if theme == "soft" else _FONT_RETRO
    return f"{_CSS_BASE}\nbody{{font-family:{font};}}\n{theme_css}"


# ══════════════════════ 片段构造 ══════════════════════


def _long_class(name: str, limit: int = 9) -> str:
    """品名过长时加 is-long 轻微缩字号，防丑陋换行。"""

    return " is-long" if len(str(name or "")) >= limit else ""


def _pcard(entry: dict[str, Any], slot: str, slot_label: str,
           t_theme: str = "", brand: str = "") -> str:
    """Pantone 顶色带大卡（L1 主穿搭 / L5 贴身层共用）。"""

    name = str(entry.get("name", "") or "").strip()
    color = str(entry.get("color", "") or "")
    detail = str(entry.get("detail", "") or "").strip()
    tex = texture_of(name)
    slot_line = slot_label + (f" · {detail}" if detail else "")
    badge = f'<span class="pbrand">{_esc(brand)}</span>' if brand else ""
    chip = f'<span class="pchip">{_esc(color)}</span>' if color else ""
    return (
        f'<div class="pcard">{badge}'
        f'<div class="pband {tex}" style="background-color:{color_of(color)}">{chip}</div>'
        f'<div class="pmeta"><div class="pname{_long_class(name)}">{_esc(name)}</div>'
        f'<div class="pslot">{_esc(slot_line)}</div></div></div>'
    )


def _ccard(entry: dict[str, Any], slot_label: str) -> str:
    """28×28 左侧小色块紧凑卡（L2 配套 / L3 嵌入）。"""

    name = str(entry.get("name", "") or "").strip()
    color = str(entry.get("color", "") or "")
    tex = texture_of(name)
    return (
        f'<div class="ccard">'
        f'<div class="csw {tex}" style="background-color:{color_of(color)}"></div>'
        f'<div class="cmeta"><div class="cname{_long_class(name)}">{_esc(name)}</div>'
        f'<div class="cslot">{_esc(slot_label)}</div></div></div>'
    )


def _aitem(entry: dict[str, Any], kind: str) -> str:
    """L4 左栏：竖色条 + 品名 + 类别。废弃旧的描边方块（消除复选框错觉）。"""

    name = str(entry.get("name", "") or "").strip()
    color = str(entry.get("color", "") or "")
    tex = texture_of(name)
    return (
        f'<div class="aitem">'
        f'<div class="abar {tex}" style="background-color:{color_of(color)}"></div>'
        f'<div class="awrap"><span class="aname">{_esc(name)}</span>'
        f'<span class="akind">{_esc(kind)}</span></div></div>'
    )


def _tag(entry: dict[str, Any]) -> str:
    """L4 右栏：胶囊标签（色点 + 品名）。"""

    name = str(entry.get("name", "") or "").strip()
    color = str(entry.get("color", "") or "")
    tex = texture_of(name)
    return (f'<span class="tag"><span class="tdot {tex}" '
            f'style="background-color:{color_of(color)}"></span>{_esc(name)}</span>')


def _sec(index: int, title: str, body: str, show_num: bool) -> str:
    num = f'<span class="num">{index:02d}</span>' if show_num else ""
    return f'<div class="sec"><div class="sec-h">{num}<span>{title}</span></div>{body}</div>'


def _grid_class(count: int) -> str:
    """自适应列数：1→单列, 2→双列, 3→三列, 4+→2×2。"""

    if count <= 1:
        return "c1"
    if count == 2:
        return "c2"
    if count == 3:
        return "c3"
    return "c4"


def _entries(value: Any) -> list[dict[str, Any]]:
    """把槽位值统一成 list[dict]。"""

    if not value:
        return []
    items = value if isinstance(value, list) else [value]
    return [e for e in items if isinstance(e, dict) and str(e.get("name") or "").strip()]


def _palette(view: ViewOutfit) -> tuple[list[tuple[str, float]], list[str]]:
    """今日配色条：按权重取非隐私槽位色值。

    **严禁读取隐私层**（bra/panties/base/intimate）颜色——否则可反推。
    返回 (segments[(hex, weight)], words[前4个色词])。
    """

    segments: list[tuple[str, float]] = []
    words: list[str] = []
    for slot, weight in _PALETTE_WEIGHT:
        for entry in _entries(view.slots.get(slot)):
            color = str(entry.get("color", "") or "").strip()
            if not color:
                continue
            segments.append((color_of(color), weight))
            if color not in words:
                words.append(color)
    return segments, words[:4]


def _palette_html(segments: list[tuple[str, float]], words: list[str]) -> str:
    """渲染配色条；无数据时返回空串（Hero 右栏整块不渲染）。"""

    if not segments:
        return ""
    total = sum(w for _h, w in segments) or 1.0
    bars = "".join(
        f'<i style="background:{hex_value};flex:{weight / total:.4f} 1 0"></i>'
        for hex_value, weight in segments
    )
    word_line = " · ".join(_esc(w) for w in words)
    return (
        f'<div class="palette">'
        f'<div class="palette-label">PALETTE</div>'
        f'<div class="palette-bar">{bars}</div>'
        f'<div class="palette-words">{word_line}</div></div>'
    )


# ══════════════════════ 主入口 ══════════════════════

_SLOT_CN = {
    "top": "上衣", "bottom": "下装", "onepiece": "全身装", "set": "套装", "outer": "外套",
    "socks": "袜子", "shoes": "鞋子", "wig": "假发", "eyewear": "眼镜",
    "jewelry": "首饰", "accessory": "配饰", "prop": "随身",
    "implant": "嵌入", "cosmetics": "妆品", "perfume": "香水",
    "bra": "文胸", "panties": "内裤", "base": "打底", "intimate": "私密穿戴物",
}

_STYLING_CN = {
    "hair": "发型", "hair_color": "发色", "makeup": "妆容", "scent": "香型",
}


def build_html(
    view: ViewOutfit,
    *,
    theme: str = "retro",
    weather_text: str = "",
    day_text: str = "",
    footer_right: str = "",
    nickname: str = "麦麦",
) -> str:
    """按投影结果生成卡片 HTML。**只吃 ViewOutfit，不可能泄露隐私层。**"""

    slots = view.slots
    show_num = theme != "soft"
    sections: list[str] = []
    sec_no = 0

    # ── L1 主穿搭：top/bottom/onepiece/set + outer 合并自适应网格 ──
    main_entries: list[tuple[dict[str, Any], str]] = []
    for key in ("onepiece", "set"):
        for e in _entries(slots.get(key)):
            main_entries.append((e, _SLOT_CN[key]))
    if not main_entries:
        for key in ("top", "bottom"):
            for e in _entries(slots.get(key)):
                main_entries.append((e, _SLOT_CN[key]))
    for e in _entries(slots.get("outer")):
        main_entries.append((e, _SLOT_CN["outer"]))

    if main_entries:
        sec_no += 1
        cards = "".join(_pcard(e, "", label) for e, label in main_entries)
        sections.append(_sec(sec_no, "主穿搭",
                             f'<div class="grid-p {_grid_class(len(main_entries))}">{cards}</div>',
                             show_num))

    # ── L2 配套：socks / shoes / wig / eyewear 合并 ──
    pair_entries: list[tuple[dict[str, Any], str]] = []
    for key in ("socks", "shoes", "wig", "eyewear"):
        for e in _entries(slots.get(key)):
            pair_entries.append((e, _SLOT_CN[key]))
    if pair_entries:
        sec_no += 1
        cards = "".join(_ccard(e, label) for e, label in pair_entries)
        sections.append(_sec(sec_no, "鞋袜 · 头面",
                             f'<div class="grid-c {_grid_class(len(pair_entries))}">{cards}</div>',
                             show_num))

    # ── L3 嵌入结构：仅 implant 非空时渲染 ──
    implant_entries = _entries(slots.get("implant"))
    if implant_entries:
        sec_no += 1
        cards = "".join(_ccard(e, _SLOT_CN["implant"]) for e in implant_entries)
        sections.append(_sec(sec_no, "嵌入结构",
                             f'<div class="grid-c {_grid_class(len(implant_entries))}">{cards}</div>',
                             show_num))

    # ── L4 细节与妆造：左右 1.15 : 1，单侧全空则另一侧撑满 ──
    left_rows = ""
    for key in ("jewelry", "accessory", "prop"):
        for e in _entries(slots.get(key)):
            left_rows += _aitem(e, _SLOT_CN[key])

    styling_rows = ""
    if view.has_styling():
        for key in ("hair", "hair_color", "makeup", "scent"):
            value = str(view.styling.get(key) or "").strip()
            if value:
                styling_rows += (f'<div class="srow"><span class="sk">'
                                 f'{_STYLING_CN[key]}</span><span class="sv">'
                                 f'{_esc(value)}</span></div>')

    perfume_tags = "".join(_tag(e) for e in _entries(slots.get("perfume")))
    cosmetics_tags = "".join(_tag(e) for e in _entries(slots.get("cosmetics")))
    right_extra = ""
    if perfume_tags or cosmetics_tags:
        right_extra = "<div class=\"tags\" style=\"margin-top:8px\">" \
                      + perfume_tags + cosmetics_tags + "</div>"

    right_inner = ""
    if styling_rows:
        right_inner += f'<div class="styling">{styling_rows}</div>'
    if right_extra:
        divider = '<div class="sdiv"></div>' if styling_rows else ""
        if not styling_rows:
            right_inner += f'<div class="styling">{right_extra}</div>'
        else:
            right_inner += f'<div class="styling">{divider}{right_extra}</div>'

    if left_rows or right_inner:
        sec_no += 1
        both = bool(left_rows) and bool(right_inner)
        dual_cls = "dual" if both else "dual full"
        left_html = f'<div class="dual-l"><div class="alist">{left_rows}</div></div>' if left_rows else ""
        right_html = f'<div class="dual-r">{right_inner}</div>' if right_inner else ""
        sections.append(_sec(sec_no, "细节 · 妆造",
                             f'<div class="{dual_cls}">{left_html}{right_html}</div>',
                             show_num))

    # ── L5 贴身层：严格由 effective_mode 驱动 ──
    if view.effective_mode == "full" and view.discreet_items:
        sec_no += 1
        cards = "".join(
            _pcard(e, "", _SLOT_CN.get(str(e.get("slot") or ""), "贴身"), brand="PRIVATE")
            for e in view.discreet_items
        )
        sections.append(_sec(sec_no, "贴身层",
                             f'<div class="grid-p {_grid_class(len(view.discreet_items))}">{cards}</div>',
                             show_num))
    elif view.effective_mode == "count" and view.discreet_count:
        sec_no += 1
        bar = (f'<div class="countbar">已穿戴 {view.discreet_count} 件'
               f'（明细已按设置隐藏）</div>')
        sections.append(_sec(sec_no, "贴身层", bar, show_num))

    # ── 手记 ──
    note_html = ""
    if view.reason:
        note_html = (f'<div class="note"><div class="note-l">搭配手记</div>'
                     f'<div class="note-t">{_esc(view.reason)}</div></div>')

    # ── Hero：左右分栏；天气副标过滤空字段后再拼 · ──
    # 调用方可能已经在字段尾部/头部自带分隔符（如 day_text="杭州 · "、
    # weather_text=" · 冬 晴 8°C"），先剥掉首尾的 · 再统一用一个 · 拼接，
    # 避免出现「杭州 · · · 冬 晴」这种双/三中点。
    date_parts = []
    for raw in (day_text, weather_text):
        cleaned = str(raw or "").strip().strip("·").strip()
        if cleaned:
            date_parts.append(cleaned)
    date_line = " · ".join(date_parts)
    date_html = f'<div class="date">{_esc(date_line)}</div>' if date_line else ""
    segments, words = _palette(view)
    palette_html = _palette_html(segments, words)

    theme_attr = "soft" if theme == "soft" else "retro"
    return f"""<!doctype html><html data-theme="{theme_attr}"><head><meta charset="utf-8">{_VIEWPORT}<style>{_css(theme)}</style></head><body>
<div class="card">
  <div class="hero">
    <div class="hero-main">
      <div class="kicker">Today&nbsp;·&nbsp;Outfit</div>
      <div class="title">今日穿搭</div>
      {date_html}
    </div>
    {palette_html}
  </div>
  <div class="body">
    {''.join(sections)}
    {note_html}
  </div>
  <div class="foot"><span>{_esc(nickname)}的衣柜</span><span>{_esc(footer_right)}</span></div>
</div></body></html>"""


async def render_png(ctx: Any, html: str, *, width: int = 800) -> str:
    """渲染成 PNG base64。失败返回空串，由调用方降级为纯文本。

    渲染护栏对齐参考插件（群聊每日分析 v1.7.0）的加固做法：

    - ``allow_network=False``：卡片是零外链静态页，断网渲染让任何残留外部请求立即失败，
      避免"外链挂住 → 等满超时"拖长渲染窗口（渲染窗口越长，越容易和宿主停机窗口重叠）。
    - ``wait_until="domcontentloaded"``：没有外链资源要等，用 ``load`` 只是白等。
    - ``render_timeout_ms`` 显式收紧到 25s：不用宿主默认值，避免单张卡片占住渲染槽位过久。
    - 失败时写日志而不是静默吞掉：之前 ``except: return ""`` 完全看不出失败原因。
    """

    try:
        result = await ctx.render.html2png(
            html,
            viewport={"width": width, "height": 900},
            full_page=True,
            device_scale_factor=2.0,
            allow_network=False,
            wait_until="domcontentloaded",
            render_timeout_ms=RENDER_TIMEOUT_MS,
        )
    except Exception as exc:  # noqa: BLE001 - 渲染失败不阻塞文本播报
        _warn(ctx, f"卡片渲染失败，降级为纯文本：{type(exc).__name__}: {exc}")
        return ""
    if isinstance(result, dict):
        image = str(result.get("image_base64") or "")
        if not image:
            _warn(ctx, "卡片渲染返回空图，降级为纯文本")
        return image
    return ""
