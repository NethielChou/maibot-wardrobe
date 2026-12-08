"""衣橱管理页的数据构建（对齐 Codex 管理页设计单）。

四个关注点：

1. **找得到**：搜索名称、按部位/主色/收藏过滤、分页；
2. **知道它用在哪**：单品详情列出「被哪些搭配引用」；
3. **能锁定**：``signature`` = 收藏（喜欢），``locked`` = 锁定（阻止误清理）；
4. **能逐件处理**：每条待办带独立申请 ID，批准/驳回只对那一条生效。

隐私纪律与只读页面一致：受限视图在**构建阶段**就过滤掉贴身层明细，
不依赖前端隐藏。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .cards import color_of, texture_of
from .decision import DISCREET_SLOTS, SLOTS
from .icons import normalize
from .webui_data import inventory_item, pending_items

SLOT_ORDER = list(SLOTS.keys())

# 首页概览里的待办上限
PENDING_PREVIEW = 3

# 每行依次为叶子键、显示名、形制词。同槽内具体形制优先于面料；最后的空词组为兜底。
# 词已按 icons.normalize 的规则写为小写、无空格。版型、名称与原穿搭槽位分别保存。
_HIGH_HEELS = ("高跟", "恨天高", "highheel")
_LOOSE_SOCKS = ("泡泡袜", "堆堆袜", "loosesock", "slouchsock", "slouchysock",
                "袜筒自然堆叠", "袜筒堆叠", "袜筒堆褶", "袜筒层层堆起")
_STYLE_GROUPS = {
    "tops": (
        ("cami", "吊带上衣", ("吊带", "细肩带", "camisole")),
        ("tank", "背心", ("背心", "工字衫", "背心式", "tanktop")),
        ("hoodie", "卫衣", ("卫衣", "hoodie", "sweatshirt")),
        ("polo", "Polo 衫", ("polo", "马球衫")),
        ("tee", "T 恤", ("t恤", "tshirt", "体恤衫", "文化衫")),
        ("shirt", "衬衫", ("衬衫", "衬衣", "blouse", "shirt")),
        ("knit", "针织上衣", ("针织", "毛衣", "线衣", "毛线衫", "羊毛衫", "羊绒衫", "sweater")),
        ("other_top", "其他上衣", ()),
    ),
    "outer": (
        ("cardigan", "开衫", ("开衫", "cardigan")),
        ("blazer", "西装外套", ("西装", "西服", "blazer")),
        ("puffer", "羽绒服／棉服", ("羽绒", "棉服", "棉衣", "棉袄", "puffer")),
        ("trench", "风衣", ("风衣", "trench")),
        ("jacket", "夹克", ("夹克", "茄克", "棒球服", "飞行员外套", "jacket")),
        ("coat", "大衣", ("大衣", "overcoat")),
        ("other_outer", "其他外套", ()),
    ),
    "dress": (
        ("shirt_dress", "衬衫裙", ("衬衫裙", "衬衣裙", "衬衫连衣裙", "shirtdress")),
        ("slip_dress", "吊带裙", ("吊带", "细肩带", "slipdress")),
        ("qipao", "旗袍", ("旗袍", "qipao", "cheongsam")),
        ("pinafore", "背带裙", ("背带裙", "背带连衣裙", "pinafore")),
        ("occasion", "礼服裙", ("婚纱", "礼服", "eveninggown", "weddingdress")),
        ("dress_other", "其他连衣裙", ()),
    ),
    "skirt": (
        ("horse_skirt", "马面裙", ("马面裙", "马面半裙")),
        ("pleat_skirt", "百褶裙", ("百褶", "褶裥", "pleated")),
        ("wrap_skirt", "围裹裙", ("围裹", "裹身", "裹裙", "一片裙", "wrapskirt")),
        ("a_skirt", "A 字裙", ("a字", "伞裙", "alineskirt")),
        ("fishtail", "鱼尾裙", ("鱼尾", "人鱼裙", "mermaidskirt")),
        ("pencil_skirt", "包臀／铅笔裙", ("包臀", "铅笔裙", "铅笔半裙", "pencilskirt")),
        ("straight", "直筒裙", ("直筒", "一步裙", "straightskirt")),
        ("other_skirt", "其他半身裙", ()),
    ),
    "pants": (
        ("skort", "裙裤", ("裙裤", "裤裙", "skort", "culottes")),
        ("shorts", "短裤", ("短裤", "热裤", "五分裤", "百慕大裤", "shorts")),
        ("cropped", "中长裤", ("七分裤", "八分裤", "九分裤", "cropped", "capri")),
        ("long_pants", "长裤", ("长裤", "拖地裤", "及地裤")),
        ("other_pants", "其他裤装", ()),
    ),
    "set": (
        ("set_maid", "女仆套装", ("女仆", "女佣", "maiduniform", "maidset", "maidoutfit")),
        ("set_suit", "西服套装", ("西服", "西装", "燕尾服", "businesssuit", "tailoredsuit", "pantsuit", "tuxedo")),
        ("set_hanfu", "汉服套装", ("汉服", "襦裙", "袄裙", "齐胸衫裙", "齐腰衫裙", "交领右衽", "曲裾深衣", "直裾深衣", "马面裙套装", "hanfu")),
        ("set_sport", "运动套装", ("运动", "田径", "训练服", "球服", "球衣", "健身", "tracksuit", "sportswear")),
        ("set_academy", "学院套装", ("学院", "学园", "校服", "学生制服", "水手服", "jk制服", "jk套装", "schooluniform", "collegiate", "preppy")),
        ("set_garden", "衫裙两件套", ("短衫半裙", "衫裙套装", "衫裙两件套", "游园两件套", "游园套装", "游园裙装")),
        ("set_other", "其他套装", ()),
    ),
    "shoes": (
        ("tall_boots", "长筒靴", ("长筒靴", "长靴", "高筒靴", "过膝靴", "及膝靴", "骑士靴", "kneehighboot", "thighhighboot", "tallboot")),
        ("ankle_boots", "短靴", ("短靴", "短筒靴", "及踝靴", "踝靴", "切尔西靴", "ankleboot", "chelseaboot", "booties")),
        ("boots", "其他靴", ("靴", "boot")),
        ("slippers", "拖鞋", ("拖鞋", "凉拖", "人字拖", "穆勒鞋", "slipper", "mules")),
        ("sandals", "凉鞋", ("凉鞋", "凉履", "sandals")),
        ("sneakers", "运动鞋", ("运动鞋", "球鞋", "跑鞋", "板鞋", "sneaker")),
        ("clogs", "木屐", ("木屐", "谢公屐", "齿屐", "clogs")),
        ("platforms", "厚底／高台鞋", ("花盆底", "马蹄底旗鞋", "厚底鞋", "高台鞋", "platformshoe")),
        ("heels", "高跟鞋", _HIGH_HEELS),
        ("flats", "单鞋", ("单鞋", "芭蕾鞋", "玛丽珍", "乐福鞋", "浅口鞋", "flatshoes", "loafers", "maryjane", "pumps")),
        ("cloth_shoes", "布鞋", ("布鞋", "布履", "千层底布")),
        ("other_shoes", "其他鞋履", ()),
    ),
    "socks": (
        ("tights", "裤袜", ("连裤袜", "裤袜", "连裤设计", "连到腰", "连至腰", "tights", "pantyhose")),
        ("garter_socks", "吊带袜", ("吊带", "吊袜", "garter", "suspenderstocking")),
        ("loose_socks", "泡泡袜／堆堆袜", _LOOSE_SOCKS),
        ("high_thigh", "大腿袜（高位）", ("大腿根", "腿根", "大腿袜", "大腿高位", "大腿上部", "大腿上段", "大腿中部", "到大腿", "至大腿", "高位过膝", "超长过膝", "thighhigh")),
        ("thigh_socks", "过膝袜", ("过膝", "膝上", "超过膝", "overtheknee", "overknee")),
        ("knee_socks", "及膝袜", ("及膝", "齐膝", "到膝盖", "膝下缘", "膝盖下方", "kneehigh")),
        ("crew_socks", "小腿袜", ("中筒袜", "小腿袜", "半筒袜", "小腿中", "小腿肚", "crewsock", "midcalf")),
        ("ankle_socks", "短袜", ("短袜", "短筒", "踝袜", "船袜", "隐形袜", "及踝", "止于脚踝", "到脚踝", "至脚踝", "袜口在脚踝", "anklesock")),
        ("other_socks", "袜长未注明／其他", ()),
    ),
    "adorn": (
        ("gloves", "手部 · 手套", ("手套", "手笼", "连指手闷", "glove", "mitten")),
        ("brooch", "胸饰", ("胸针", "胸花", "领针", "brooch")),
        ("hairpiece", "发饰", ("发夹", "钗", "簪", "发箍", "发带", "发饰", "发绳", "发圈", "步摇", "发冠", "hairpin")),
        ("earring", "耳饰", ("耳饰", "耳钉", "耳环", "耳夹", "耳坠", "earring")),
        ("necklace", "项饰", ("项链", "项圈", "颈链", "颈饰", "necklace", "choker")),
        ("wrist", "腕饰", ("手链", "手镯", "腕带", "腕饰", "手表", "腕表", "腕链", "护腕", "bracelet")),
        ("ring", "手部 · 戒指", ("戒指", "指环", "尾戒", "扳指")),
        ("hat", "帽子", ("帽子", "礼帽", "草帽", "贝雷帽", "棒球帽", "渔夫帽", "针织帽", "毛线帽")),
        ("scarf", "围巾／领饰", ("围巾", "披肩", "丝巾", "领带", "领结", "领巾", "围脖")),
        ("armwear", "臂饰／袖套", ("袖套", "臂套", "臂环", "臂钏")),
        ("belt", "腰饰", ("腰带", "腰封", "腰链", "腰饰", "腰佩", "禁步")),
        ("other_adorn", "其他饰品", ()),
    ),
}


def _styles(group: str) -> tuple[tuple[str, str], ...]:
    return tuple((key, label) for key, label, _ in _STYLE_GROUPS[group])


_CABINET = (
    ("tops", "上衣", _styles("tops")),
    ("outer", "外套", _styles("outer")),
    ("dress", "连衣裙", _styles("dress")),
    ("skirt", "半身裙", _styles("skirt")),
    ("pants", "裤装", _styles("pants")),
    ("set", "套装", _styles("set")),
    ("shoes", "鞋子", _styles("shoes")),
    ("socks", "袜子", _styles("socks")),
    ("adorn", "穿戴配饰", _styles("adorn")),
    ("vanity", "妆发", (("wig", "假发"), ("eyewear", "眼镜"), ("cosmetics", "化妆品"), ("perfume", "香水"))),
    ("prop", "携带物", ()),
    ("other_wear", "其他衣装", (("other_bottom", "其他下装"), ("other_one", "其他全身装"))),
    ("implant", "嵌入结构", ()),
    ("private", "贴身层", tuple((key, SLOTS[key][0]) for key in DISCREET_SLOTS)),
    ("extra", "其他单品", ()),
)
_LEAF_LABEL = {leaf: title for key, label, children in _CABINET for leaf, title in (children or ((key, label),))}
_PARENT = {leaf: key for key, _, children in _CABINET for leaf, _ in children}

# 裙长与版型可以同时成立。分类计数按版型互斥；长度只作为第二种检索入口。
_HEMS = (
    ("mini", "短款", ("迷你", "超短", "短裙", "短款", "膝上", "大腿中段", "miniskirt", "minidress")),
    ("midi", "中长", ("中长", "半长裙", "膝下", "过膝", "及小腿", "小腿中", "midiskirt", "mididress")),
    ("knee", "及膝", ("及膝", "齐膝", "到膝", "至膝盖", "膝长", "kneelength")),
    ("maxi", "长款", ("长裙", "长款", "及踝", "曳地", "拖地", "及地", "maxiskirt", "maxidress")),
)
_HEM_LABEL = {key: label for key, label, _ in _HEMS}

# New and historic items share the same stored fields: slot, name, color, detail.
# Keep free-form comments in the detail view and return bounded visual attributes.
_OTHER_ITEM = re.compile(r"适[合宜]搭配|可搭配|搭配|配搭|配穿|配上|叠穿在|叠穿于|叠在|叠着|套在|内搭一件|外搭|口袋里|口袋中|收纳|装着|仿佛|令人想起|避免|曾经|想要")
_FABRICS = (
    ("canvas", ("帆布", "canvas")), ("brocade", ("织锦", "锦缎", "brocade")),
    ("denim", ("牛仔", "丹宁", "denim")), ("lace", ("蕾丝", "蕾絲", "lace")),
    ("sheer", ("薄纱", "网纱", "雪纺", "欧根纱", "chiffon", "organza", "tulle")),
    ("knit", ("罗纹", "绞花", "针织", "毛线", "knit")),
    ("hosiery", ("丝袜", "尼龙袜", "锦纶袜", "nylonstocking")),
    ("satin", ("缎面", "绸缎", "丝缎", "素缎", "缎纹", "satin")),
    ("silk", ("真丝", "丝绸", "绢丝", "丝绢", "silk")),
    ("leather", ("真皮", "皮革", "皮质", "漆皮", "羊皮", "牛皮", "leather")),
    ("wool", ("毛呢", "粗花呢", "羊毛", "羊绒", "wool", "cashmere")),
    ("linen", ("亚麻", "麻布", "棉麻", "linen")),
    ("twill", ("斜纹", "twill")), ("cotton", ("纯棉", "全棉", "棉质", "棉布", "cotton")),
)
_MOTIFS = (("cloud", ("云纹", "祥云纹")), ("jacquard", ("提花", "暗纹", "暗织", "jacquard")),
           ("plaid", ("格纹", "格子", "plaid")), ("stripe", ("条纹", "条道", "stripe")))
_TRIMS = re.compile(r"(?:蕾丝|缎面|丝缎|罗纹|皮革|真丝)(?:镶边|花边|滚边|饰边|领边|袖边|袖口|滚条|包边|边饰|边|鞋带)|缎带")
_SOCK_LENGTHS = {"ankle_socks":"ankle", "crew_socks":"crew", "knee_socks":"knee",
                 "thigh_socks":"overknee", "high_thigh":"thigh"}
_SOCK_KEYS = {key for key, _, _ in _STYLE_GROUPS["socks"]}
_SOCK_LENGTH_FILTER = {length: key for key, length in _SOCK_LENGTHS.items()}
_SLEEVES = (("sleeveless", ("无袖", "无衣袖", "sleeveless")),
            ("short", ("短袖", "半袖", "shortsleeve")),
            ("long", ("长袖", "全长袖", "longsleeve")))
_FITS = (("straight", ("直筒", "直身", "直裁", "h型剪裁", "h型版型", "straightfit")),
         ("loose", ("宽松", "宽身", "廓形宽大", "oversize", "loosefit", "relaxedfit")),
         ("fitted", ("收腰", "修身", "紧身", "贴身剪裁", "贴身版型", "slimfit", "fittedcut")))
_FIT_BY_TERM = {word:key for key, terms in _FITS for word in terms}
_FIT_TERMS = "|".join(re.escape(t) for t in sorted(_FIT_BY_TERM, key=len, reverse=True))
_FIT_PART = r"(?:袖口|袖筒|衣袖|袖子|裤管|裤腿|裙摆|领口)"
_LOCAL_FIT = re.compile(rf"{_FIT_PART}(?:采用|做成|较为|比较|比较偏|稍显|略显|偏|略|较|很)?(?:{_FIT_TERMS})"
                        rf"|(?:{_FIT_TERMS})(?:的)?(?:袖口|袖筒|袖子|泡泡袖|裤腿|领口|裙摆)")
_TERMS = {word for _, terms in (*_FABRICS, *_MOTIFS, *_SLEEVES, *_FITS) for word in terms}
_TERMS.update(_LOOSE_SOCKS)
_TERMS.update("高跟 平底 刺绣 绣花 刺繡 云头 翘头 吊带 及膝 过膝 长筒 短筒 短袜 小腿袜 过膝袜 踝袜 船袜 膝上 清式 花盆底 连裤 厚底 木齿 屐齿 前后齿 前后两齿 两齿 双齿 齿".split())
_FEATURE = "|".join(re.escape(term) for term in sorted(_TERMS, key=len, reverse=True))
_ABSENCE = re.compile(
    rf"(?:并非|不是|并不|不带|不含|没有|不用|未用|未采用|未带|非|无|不)(?:使用|采用|带有|带|任何)*"
    rf"(?P<before>{_FEATURE})(?:的)?|(?P<after>{_FEATURE})(?:装饰|工艺|面料|设计)?\s*"
    rf"(?:[：:]\s*(?:没有|无)|(?:现已|已经|已)?(?:去除|拆下|拆除|取消|移除))", re.I)
_TRIM_POSITION = re.compile(r"(?:仅|只)?(?:在)?(?:袖口|领口|裙边|下摆边缘|鞋带|鞋口)(?:部位)?(?:采用|使用|用|是|为|缀以|饰以)(?:蕾丝|缎面|丝缎|罗纹|皮革|真丝)")


def _absent_feature(match: re.Match) -> str:
    term = (match.group("before") or match.group("after")).lower()
    if term in _FIT_BY_TERM:
        return "〔排除" + _FIT_BY_TERM[term] + "〕"
    if term in _LOOSE_SOCKS:
        return "〔非堆筒〕"
    if term in {"刺绣", "绣花", "刺繡"}:
        return "无绣饰"
    if term.endswith("齿"):
        return "无齿"
    return ""


def _evidence(raw: str) -> str:
    clauses = re.split(r"[，,。；;、\n]", str(raw or ""))
    own = []
    for clause in clauses:
        clause = _OTHER_ITEM.split(clause, maxsplit=1)[0]
        clause = re.sub(r"印有.{1,16}?(?:图案|图样)(?:的)?", "", clause)
        clause = re.sub(r"(?:泡泡袜|堆堆袜)(?:造型|图案|纹样|印花)(?:的)?","",clause)
        clause = re.sub(r"(?:手套|袜子|衬衫|小裙子|外套|鞋子)(?:造型|图案|形状)(?:的)?", "", clause)
        own.append(_ABSENCE.sub(_absent_feature, clause))
    return normalize("，".join(own))


def _attribute(evidence: str, vocabulary: tuple) -> str:
    return next((key for key, terms in vocabulary if any(word in evidence for word in terms)), "")


def _garment_fit(title: str, description: str) -> str:
    text = _LOCAL_FIT.sub("", title + "，" + description)
    matches = [key for key, terms in _FITS if f"〔排除{key}〕" not in text
               and any(word in text for word in terms)]
    return matches[0] if len(matches) == 1 else ""


def _materials(title: str, description: str) -> dict[str, str]:
    # Examine the main material first. A lace trim does not turn a chiffon blouse into lace.
    main = _TRIMS.sub("", _TRIM_POSITION.sub("", title))
    additional = _TRIMS.sub("", _TRIM_POSITION.sub("", description))
    fabric = _attribute(main, _FABRICS) or _attribute(additional, _FABRICS)
    if fabric in {"silk", "cotton", "wool", "linen"} and _attribute(additional, _FABRICS) == "knit":
        fabric = "knit"
    return {"fabric": fabric, "fabric_motif": _attribute(title, _MOTIFS) or _attribute(description, _MOTIFS)}


def _footwear(title: str, description: str) -> dict[str, Any]:
    evidence = title + "，" + description
    forms = (("xie_clog", ("谢公屐",)), ("wood_clog", ("木屐", "齿屐", "clogs")),
             ("flowerpot", ("花盆底",)), ("cloud_toe", ("云头", "如意云头")),
             ("upturned_toe", ("翘头", "翘尖", "鞋头上翘")), ("mary_jane", ("玛丽珍", "maryjane")))
    heel = _attribute(evidence, (("flat", ("平底", "无跟", "flatheel")), ("high", _HIGH_HEELS),
                                 ("mid", ("中跟",)), ("low", ("低跟", "矮跟"))))
    structural = re.sub(r"云头(?:纹样|图案|花纹|纹|刺绣|绣纹)|马蹄(?:形)?纹", "", evidence)
    form = _attribute(structural, forms) or "plain"
    teeth = (form == "xie_clog" or any(term in structural for term in ("有齿", "前后齿", "两齿", "双齿", "齿屐", "装有木齿")))
    if any(term in structural for term in ("无齿", "没有齿", "无木齿", "没有木齿", "去齿", "拆下两齿")):
        teeth = False
    return {"shoe_form": form, "clog_teeth": form in {"xie_clog", "wood_clog"} and teeth,
            "shoe_embroidery": "无绣饰" not in evidence and any(
                term in evidence for term in ("刺绣", "绣花", "绣鞋", "绣有", "绣着", "embroider")),
            "heel_height": heel or "unknown", "heel_shape": "high" if heel == "high" else "flat"}


def _sock_length(title: str, description: str, leaf: str) -> str:
    if leaf == "tights":
        return "waist"
    for text in (title, description):
        for key, _, terms in _STYLE_GROUPS["socks"]:
            if key in _SOCK_LENGTHS and any(term in text for term in terms):
                return _SOCK_LENGTHS[key]
    return "unknown"


def _skirt_length(group: str, style: str) -> str:
    if group not in {"skirt", "dress"}:
        return ""
    # 名称常含「长袖」「短袖」。仅用裙长表达，避免把袖长当裙长。
    return next((key for key, _, terms in _HEMS if any(t in style for t in terms)), "")


def _item_skirt_length(root: str, leaf: str, title: str, description: str, under: str = "") -> str:
    if under == "slip":
        # A private slip may have a descriptive name and carry its hem only in
        # detail. Exclude strap/sleeve/apron lengths, which can vary separately.
        for value in (title, description):
            for clause in re.split(r"[，；;。]", value):
                if re.search(r"肩带|吊带长|袖长|袖口|围裙|外套", clause) and not re.search(r"裙长|裙摆|裙身长", clause):
                    continue
                own = re.split(r"裙长|裙摆|裙身长", clause)[-1]
                for key, _, terms in _HEMS:
                    for term in terms:
                        if term in own and not re.search(r"(?:不是|并非|非|不|未到|未至)" + re.escape(term), own):
                            return key
        return ""
    if root in {"skirt", "dress"}:
        return _skirt_length(root, title) or _skirt_length(root, description)
    if leaf != "set_maid":
        return ""
    # Only a skirt or dress determines the outfit's hem. An apron, jacket or
    # sleeve can have its own explicit length even on a short or trouser outfit.
    for value in (title, description):
        parts = re.split(r"[，；;。]", value)
        for part in parts:
            own = re.sub(r"(?:超短|及膝|长款|短款|中长|长|短)?围裙(?:长至[^，；;。]+)?", "", part)
            if "裙" in own:
                length = _skirt_length("dress", own)
                if length:
                    return length
    return ""


def _under_style(slot: str, style: str) -> str:
    """已通过可见性检查后，给历史贴身槽里的不同实物选择画法。"""
    if slot == "bra":
        return "bra"
    if slot == "base":
        return "under_shirt" if any(t in style for t in ("长袖", "打底衫", "保暖上衣")) else "under_tank"
    if slot not in {"panties", "intimate"}:
        return ""
    if any(t in style for t in ("睡裙", "衬裙", "内搭裙", "吊带裙", "petticoat", "chemise")):
        return "slip"
    if slot == "intimate":
        if "袜" in style:
            return next(key for key, _, terms in _STYLE_GROUPS["socks"] if not terms or any(t in style for t in terms))
        if any(t in style for t in ("胸衣", "文胸", "胸罩", "乳贴", "抹胸", "胸贴", "束胸", "运动内衣")):
            return "bra"
        if any(t in style for t in ("连体衣", "塑身衣", "束身衣")):
            return "bodysuit"
        if any(t in style for t in ("长袖", "打底衫", "保暖上衣")):
            return "under_shirt"
        if any(t in style for t in ("背心", "吊带衫", "打底", "内衣", "汗衫", "保暖衣", "肚兜", "束腰")):
            return "under_tank"
    if any(t in style for t in ("四角", "平角", "安全裤", "塑身裤", "束裤", "boxer")):
        return "boxer"
    if slot == "panties" or any(t in style for t in ("内裤", "底裤", "丁字裤", "三角裤", "衬裤")):
        return "briefs"
    return ""

def _garment_group(slot: str, style: str) -> str:
    if slot == "top":
        return "tops"
    if slot in {"jewelry", "accessory"}:
        return "adorn"
    if slot == "bottom":
        if any(term in style for term in ("裙裤", "裤裙", "skort", "culottes")):
            return "pants"
        if "裙" in style and any(term in style for term in ("内置短裤", "内衬短裤", "带安全裤", "带内衬裤")):
            return "skirt"
        if "裤" in style or any(term in style for term in ("pants", "shorts", "trousers", "jeans", "skort", "culottes", "capri")):
            return "pants"
        return "skirt" if ("裙" in style or "skirt" in style) else "other_bottom"
    if slot == "onepiece":
        if any(term in style for term in ("裤", "泳衣", "泳装", "jumpsuit", "swimsuit")):
            return "other_one"
        return "dress" if any(term in style for term in ("裙", "旗袍", "婚纱", "礼服", "dress", "gown", "qipao", "cheongsam", "pinafore")) else "other_one"
    return slot if slot in SLOTS and (slot in _STYLE_GROUPS or slot in _LEAF_LABEL) else "extra"


def _classify(slot: str, name: str, detail: str = "") -> tuple[str, str, str]:
    """返回目录根、供旧版卡片使用的基础形制、精细分类。三者均不影响穿搭槽位。"""
    style = _evidence(name)
    description = _evidence(detail)
    group = _garment_group(slot, style)
    if group in {"other_bottom", "other_one"} and description:
        group = _garment_group(slot, description)
    if group == "tops":
        style = style.replace("衬衫领", "").replace("衬衣领", "")
    rules = _STYLE_GROUPS.get(group, ())
    def match(text):
        return next((key for key, _, terms in rules if any(t in text for t in terms)), "")
    leaf = match(style) or match(description) or (rules[-1][0] if rules else group)
    # Suspension and construction are independent of how high the cuff sits.
    if group == "socks":
        # Construction defines the drawer. A measured cuff height remains
        # available independently, e.g. a knee-high pair with a slouched shaft.
        combined = style + "，" + description
        if "〔非堆筒〕" in combined:
            for term in _LOOSE_SOCKS:
                combined = combined.replace(term, "")
            if leaf == "loose_socks":
                leaf = match(combined) or "other_socks"
        if leaf not in {"tights", "garter_socks", "loose_socks"}:
            construction = match(combined)
            if construction in {"tights", "garter_socks", "loose_socks"}:
                leaf = construction
    style += "，" + description
    if leaf == "set_other" and "游园" in style and any(t in style for t in ("半裙", "半身裙", "裙装", "长裙", "短裙")):
        leaf = "set_garden"
    if leaf == "boots":
        # 筒长和跟高各自独立，「长筒系带高跟靴」两个特征都应保留。
        if any(t in style for t in ("长筒", "高筒", "过膝", "及膝", "kneehigh", "thighhigh")):
            leaf = "tall_boots"
        elif any(t in style for t in ("短筒", "及踝", "ankle")):
            leaf = "ankle_boots"
    shape = leaf if group == "tops" else (slot if group == "adorn" else group)
    return _PARENT.get(leaf, leaf), shape, leaf


def _display_color(value: str) -> str:
    raw = value.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", raw):
        return "#" + "".join(character * 2 for character in raw[1:].lower())
    if re.fullmatch(r"#[0-9a-fA-F]{6}", raw):
        return raw.lower()
    return color_of(value)


def _cabinet_nav(counts: Counter[str], discreet_visible: bool) -> list[dict[str, Any]]:
    result = []
    for key, label, children in _CABINET:
        if key == "private" and not discreet_visible:
            continue
        if key in {"extra", "implant"} and not counts[key]:
            continue
        subcategories = [{"key": child, "label": name, "count": counts[child]} for child, name in children]
        count = sum(child["count"] for child in subcategories) if children else counts[key]
        if key == "socks":
            count = counts[key]  # A loose sock may also match a known cuff height.
        node = {"key": key, "label": label, "count": count, "children": subcategories}
        if key in {"skirt", "dress"}:
            node["lengths"] = [
                {"key": f"{key}_{hem}", "label": text, "count": counts[f"{key}_{hem}"]}
                for hem, text, _ in _HEMS
            ]
        result.append(node)
    return result


def _wear(item: Any) -> int:
    try:
        return max(0, int(getattr(item, "wear_count", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _row(item: Any) -> dict[str, Any]:
    """列表行：只放缩略所需的最小字段。

    ``hex`` 与 ``tex`` 直接给前端用来画色块与织物纹理，
    避免页面自己维护一份颜色表（两份表迟早会不一致）。
    """

    slot = str(getattr(item, "slot", ""))
    name = str(getattr(item, "name", ""))
    detail = str(getattr(item, "detail", "") or "")
    color = str(getattr(item, "color", "") or "")
    root, category, leaf = _classify(slot, name, detail)
    style, description = _evidence(name), _evidence(detail)
    under = _under_style(slot, style + "，" + description) if root == "private" else ""
    length = _item_skirt_length(root, leaf, style, description, under)
    length_label = _HEM_LABEL.get(length, "")
    label = _LEAF_LABEL[leaf]
    if length and leaf in {"other_skirt", "dress_other"}:
        label = length_label + ("半身裙" if root == "skirt" else "连衣裙")
    return {
        "id": str(getattr(item, "id", "")),
        "name": name,
        "slot": slot,
        "slot_label": SLOTS.get(slot, (slot,))[0],
        "category": category,
        "category_root": root,
        "category_label": label,
        "style_key": leaf,
        "style_label": label,
        **({"length_key": length, "length_label": length_label} if root in {"dress", "skirt"} or leaf == "set_maid" or under == "slip" else {}),
        **({"under_style": under} if root == "private" else {}),
        **({"sleeve_length": _attribute(style, _SLEEVES) or _attribute(description, _SLEEVES)}
           if slot in {"top", "outer", "onepiece", "set"} else {}),
        **({"garment_fit": _garment_fit(style, description)}
           if slot in {"top", "outer", "onepiece", "set"} else {}),
        **(_footwear(style, description) if slot == "shoes" else {}),
        **({"sock_length": _sock_length(style, description, under or leaf)}
           if slot == "socks" or under in _SOCK_KEYS else {}),
        **_materials(style, description),
        "color": color,
        "hex": _display_color(color),
        "tex": texture_of(name),
        "wear_count": _wear(item),
        "source": str(getattr(item, "source", "") or "worn"),
        "signature": bool(getattr(item, "signature", 0)),
        "archived": bool(getattr(item, "archived", 0)),
        "last_worn": str(getattr(item, "last_worn", "") or ""),
    }


def _detail(item: Any, usages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """详情：来源、收下日期、穿着次数、保护状态、被哪些搭配引用。"""

    base = _row(item)
    base.update({
        "detail": str(getattr(item, "detail", "") or ""),
        "first_worn": str(getattr(item, "first_worn", "") or ""),
        "collected_at": str(getattr(item, "collected_at", "") or ""),
        "is_discreet": bool(getattr(item, "is_discreet", 0)),
        "in_use": list(usages or []),
    })
    return base


def build_manage(
    items: list[Any],
    *,
    query: str = "",
    slot: str = "",
    color: str = "",
    only_favorite: bool = False,
    include_archived: bool = False,
    page: int = 1,
    page_size: int = 30,
    mode: str = "off",
    pending: list[dict[str, Any]] | None = None,
    overrides: list[dict[str, Any]] | None = None,
    usage_lookup: Any = None,
) -> dict[str, Any]:
    """衣柜管理列表。

    Args:
        usage_lookup: 可选，``callable(name) -> list[引用]``；
            只在返回单条详情时才调用，避免列表阶段 N 次查库。
    """

    text = str(query or "").strip().lower()
    slot_key = str(slot or "").strip()
    color_key = str(color or "").strip()

    # 含归档的旧调用会传入 list_items + list_archived；稳定 ID 相同的记录只计一次。
    discreet_visible = mode == "full"
    visible = {
        str(it.id): it for raw in items
        if (include_archived or not bool(getattr(raw, "archived", 0)))
        and (it := inventory_item(raw, mode)) is not None
    }
    counts: Counter[str] = Counter()
    is_cabinet = slot_key.startswith("cabinet:")
    selected = slot_key.removeprefix("cabinet:")
    pool: list[Any] = []
    for it in visible.values():
        detail = str(getattr(it, "detail", "") or "")
        root, category, leaf = _classify(it.slot, it.name, detail)
        counts[leaf] += 1
        additional_sock_filter = None
        if root == "socks":
            counts[root] += 1
            if leaf == "loose_socks":
                cuff = _sock_length(_evidence(it.name), _evidence(detail), leaf)
                additional_sock_filter = _SOCK_LENGTH_FILTER.get(cuff)
                if additional_sock_filter:
                    counts[additional_sock_filter] += 1
        length = _skirt_length(root, _evidence(it.name)) or _skirt_length(root, _evidence(detail))
        length_filter = f"{root}_{length}" if length else None
        if length_filter:
            counts[length_filter] += 1
        if is_cabinet and selected not in (leaf, category, root, length_filter, additional_sock_filter):
            continue
        if slot_key and not is_cabinet and it.slot != slot_key:
            continue
        if color_key and color_key not in str(getattr(it, "color", "") or ""):
            continue
        if only_favorite and not bool(getattr(it, "signature", 0)):
            continue
        if text and text not in str(getattr(it, "name", "") or "").lower():
            continue
        pool.append(it)

    # 排序：先按部位（保持 SLOT_ORDER），再按次数降序
    def sort_key(it: Any) -> tuple[int, int, str]:
        s = str(getattr(it, "slot", ""))
        idx = SLOT_ORDER.index(s) if s in SLOT_ORDER else len(SLOT_ORDER)
        return (idx, -_wear(it), str(getattr(it, "last_worn", "")))

    pool.sort(key=sort_key)

    total = len(pool)
    size = max(1, min(200, int(page_size or 30)))
    pages = max(1, (total + size - 1) // size)
    cur = max(1, min(int(page or 1), pages))
    start = (cur - 1) * size
    rows = [_row(it) for it in pool[start:start + size]]

    # ── 可用的筛选值（供前端渲染下拉）──
    slots_present: list[dict[str, str]] = []
    colors_present: list[str] = []
    seen_slot: set[str] = set()
    seen_color: set[str] = set()
    for it in visible.values():
        s = str(getattr(it, "slot", ""))
        if s and s not in seen_slot:
            seen_slot.add(s)
            slots_present.append({"slot": s, "label": SLOTS.get(s, (s,))[0]})
        c = str(getattr(it, "color", "") or "").strip()
        if c and c not in seen_color:
            seen_color.add(c)
            colors_present.append(c)
    slots_present.sort(key=lambda x: SLOT_ORDER.index(x["slot"])
                       if x["slot"] in SLOT_ORDER else 99)

    pend = [p for p in pending_items(items, pending or [], mode) if str(p.get("item_id", "")) in visible]
    # 干涉是无结构自由文本，无法按槽位投影；受限档不发送原文或条数。
    ovr = list(overrides or []) if discreet_visible else []
    fav_count = sum(bool(getattr(it, "signature", 0)) for it in visible.values())

    return {
        "total": total,
        "page": cur,
        "pages": pages,
        "page_size": size,
        "items": rows,
        "filters": {
            "cabinet": _cabinet_nav(counts, discreet_visible),
            "visible_total": len(visible),
            "slots": slots_present,
            "colors": colors_present,
            "favorites": fav_count,
        },
        "pending": [
            {
                "item_id": str(p.get("item_id", "")),
                "item_name": str(p.get("item_name", "")),
                "requested_by": str(p.get("requested_by", "")),
                "created_at": str(p.get("created_at", "")),
                "id": p.get("id"),
            }
            for p in pend
        ],
        "pending_count": len(pend),
        "overrides": ovr,
        "override_count": len(ovr),
        "discreet_visible": bool(discreet_visible),
    }


def build_item_detail(
    item: Any,
    *,
    usages: list[dict[str, Any]] | None = None,
    mode: str = "off",
) -> dict[str, Any]:
    """仅返回当前范围内的单品与历史摘要。"""
    shown = inventory_item(item, mode)
    if shown is None:
        return {}
    if mode != "full":
        usages = [
            {"date": row["date"], "slot": item.slot, "reason": "", "weather": row.get("weather", ""),
             "decided_by": row.get("decided_by", "")}
            for row in (usages or []) if row.get("slot") == item.slot
        ]
    return _detail(shown, usages)


def build_home(
    *,
    total: int,
    archived: int,
    favorites: int,
    pending_count: int,
    override_count: int,
    top: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """管理首页的一行提示：有待办就报待办，没有就报衣柜概况。"""

    bits: list[str] = []
    if override_count:
        bits.append(f"{override_count} 条有效穿衣要求")
    if pending_count:
        bits.append(f"{pending_count} 件待处理")
    headline = " · ".join(bits) if bits else "没有待办"

    return {
        "headline": headline,
        "has_todo": bool(override_count or pending_count),
        "total": int(total),
        "archived": int(archived),
        "favorites": int(favorites),
        "pending_count": int(pending_count),
        "override_count": int(override_count),
        "top": list(top or [])[:5],
    }
