"""衣柜分类与隐私回归。可在插件根目录用 Bot Python 直接执行。"""

import json
import sys
import tempfile
import types
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from .generation import parse_response
    from .webui_manage import build_item_detail, build_manage
    from .wardrobe import Ledger
else:
    pkg = types.ModuleType("wardrobe_cabinet_tests")
    pkg.__path__ = [str(Path(__file__).resolve().parent)]
    sys.modules[pkg.__name__] = pkg
    from wardrobe_cabinet_tests.generation import parse_response
    from wardrobe_cabinet_tests.webui_manage import build_item_detail, build_manage
    from wardrobe_cabinet_tests.wardrobe import Ledger


# 款式、试衣和分类使用本机 full 档；隐私用例显式切换 off。
build_manage = partial(build_manage, mode="full")
build_item_detail = partial(build_item_detail, mode="full")


def item(key, slot, name, **fields):
    return SimpleNamespace(id=key, slot=slot, name=name, **fields)


class CabinetTests(unittest.TestCase):
    def test_slouch_socks_and_body_fit_from_item_descriptions(self):
        examples = [
            ("socks", "乳白泡泡袜", "", "loose_socks", "unknown", None),
            ("socks", "及膝堆堆袜", "", "loose_socks", "knee", None),
            ("socks", "雾团", "袜筒堆叠，套在连裤袜外面", "loose_socks", "unknown", None),
            ("socks", "泡泡袜", "叠穿在过膝长袜外面", "loose_socks", "unknown", None),
            ("socks", "ivory loose socks", "", "loose_socks", "unknown", None),
            ("socks", "罗纹小腿袜", "袜筒自然堆叠", "loose_socks", "crew", None),
            ("socks", "泡泡图案罗纹小腿袜", "", "crew_socks", "crew", None),
            ("socks", "素色连裤袜", "可搭配堆堆袜", "tights", "waist", None),
            ("socks", "旧款泡泡袜", "实际不是泡泡袜，是踝袜", "ankle_socks", "ankle", None),
            ("top", "泡泡袖衬衫", "衣身直筒，袖口宽松", "shirt", None, "straight"),
            ("top", "短袖宽松衬衫", "", "shirt", None, "loose"),
            ("onepiece", "春雨连衣裙", "略微收腰，泡泡袖", "dress_other", None, "fitted"),
            ("outer", "旧宽松风衣", "新版不宽松，衣身直筒", "trench", None, "straight"),
            ("top", "衬衫", "可搭配修身短裤", "shirt", None, ""),
            ("top", "上衣", "袖口宽松", "other_top", None, ""),
            ("top", "上衣", "宽松版型，又称修身版型", "other_top", None, ""),
        ]
        for slot, name, detail, style, length, fit in examples:
            with self.subTest(name=name):
                obj = item(name, slot, name, detail=detail)
                filtered = build_manage([obj], slot="cabinet:"+style)["items"]
                self.assertEqual(len(filtered), 1)
                for row in (filtered[0], build_item_detail(obj)):
                    self.assertEqual((row["style_key"], row.get("sock_length"), row.get("garment_fit")),
                                     (style, length, fit))
        mixed = [item("loose", "socks", "及膝泡泡袜"), item("regular", "socks", "及膝棉袜")]
        group = next(n for n in build_manage(mixed)["filters"]["cabinet"] if n["key"] == "socks")
        self.assertEqual(group["count"], 2)
        for leaf, count in [("knee_socks", 2), ("loose_socks", 1)]:
            self.assertEqual(next(x["count"] for x in group["children"] if x["key"] == leaf), count)
            self.assertEqual(build_manage(mixed, slot="cabinet:"+leaf)["total"], count)

    def test_generated_detail_survives_real_sqlite_and_remains_filterable(self):
        from importlib import import_module
        runtime = import_module((__package__ or "wardrobe_cabinet_tests") + ".plugin")
        payload = {"outfit": {
            "socks": {"name": "霁光白丝袜", "detail": "袜口至大腿根，有提花", "color": "白"},
            "shoes": {"name": "春水布鞋", "detail": "云头，平底，没有绣花", "color": "青"},
        }}
        normalized, message = parse_response({"success": True, "response": json.dumps(payload)})
        self.assertEqual(message, "ok")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "wardrobe.db"
            ledger = Ledger(path)
            try:
                runtime.WardrobePlugin._record_items(SimpleNamespace(_ledger=ledger), normalized["outfit"])
                second, message = parse_response({"success": True, "response": json.dumps({"outfit":{
                    "socks":{"name":"雾团袜","detail":"小腿中部收口的堆堆袜","color":"白"},
                    "top":{"name":"素净衬衫","detail":"衣身宽松，袖口收紧","color":"蓝"}
                }})})
                self.assertEqual(message, "ok")
                runtime.WardrobePlugin._record_items(SimpleNamespace(_ledger=ledger), second["outfit"])
            finally:
                ledger.close()
            ledger = Ledger(path)
            try:
                items = ledger.list_items()
                sock = build_manage(items, slot="cabinet:high_thigh")["items"][0]
                shoe = build_manage(items, slot="cabinet:cloth_shoes")["items"][0]
                self.assertEqual((sock["sock_length"], sock["fabric_motif"]), ("thigh", "jacquard"))
                self.assertEqual((shoe["shoe_form"], shoe["heel_height"], shoe["shoe_embroidery"]),
                                 ("cloud_toe", "flat", False))
                self.assertNotIn("detail", sock)
                detail = build_item_detail(ledger.get_item(sock["id"]))
                self.assertEqual(detail["detail"], payload["outfit"]["socks"]["detail"])
                slouched = build_manage(items, slot="cabinet:loose_socks")["items"][0]
                self.assertEqual((slouched["slot"], slouched["sock_length"]), ("socks", "crew"))
                self.assertEqual(build_item_detail(ledger.get_item(slouched["id"]))["style_key"], "loose_socks")
                shirt = build_manage(items, slot="cabinet:shirt")["items"][0]
                self.assertEqual(shirt["garment_fit"], "loose")
            finally:
                ledger.close()

    def test_silhouette_and_decoration_are_independent(self):
        cases = [
            ("素面千层底布鞋", "", "cloth_shoes", "plain", False),
            ("清式素面布鞋", "无刺绣，平底", "cloth_shoes", "plain", False),
            ("软底绣花履", "", "other_shoes", "plain", True),
            ("云履", "鞋面绣有云纹", "other_shoes", "plain", True),
            ("云纹靴", "", "boots", "plain", False),
            ("云头锦履", "", "other_shoes", "cloud_toe", False),
            ("素色布鞋", "云头纹样，非翘头", "cloth_shoes", "plain", False),
            ("谢公屐", "", "clogs", "xie_clog", False),
            ("木屐", "", "clogs", "wood_clog", False),
            ("花盆底旗鞋", "", "platforms", "flowerpot", False),
            ("清式旗鞋", "", "other_shoes", "plain", False),
            ("高跟玛丽珍", "", "heels", "mary_jane", False),
        ]
        for name, detail, style, form, embroidery in cases:
            with self.subTest(name=name):
                obj = item(name, "shoes", name, detail=detail)
                data = build_manage([obj], slot="cabinet:" + style)
                row = data["items"][0]
                self.assertEqual((row["style_key"], row["shoe_form"], row["shoe_embroidery"]),
                                 (style, form, embroidery))
                self.assertEqual(build_item_detail(obj)["shoe_form"], form)
        for name, detail, teeth in [("木屐", "", False), ("原木屐", "平木板底，前后有齿", True),
                                    ("谢公屐", "", True), ("木屐", "没有木齿", False)]:
            self.assertIs(build_item_detail(item("x", "shoes", name, detail=detail))["clog_teeth"], teeth)

    def test_existing_length_evidence_only_and_private_consistency(self):
        cases = [
            ("白丝袜", "", "other_socks", "unknown"),
            ("素白丝袜", "不是短袜，搭配过膝靴", "other_socks", "unknown"),
            ("绢丝罗纹小腿袜", "", "crew_socks", "crew"),
            ("霞光", "袜口到小腿中部", "crew_socks", "crew"),
            ("踝袜", "", "ankle_socks", "ankle"),
            ("及膝袜", "", "knee_socks", "knee"),
            ("过膝袜", "", "thigh_socks", "overknee"),
            ("大腿根丝袜", "", "high_thigh", "thigh"),
            ("连裤袜", "", "tights", "waist"),
            ("吊带长筒袜", "", "garter_socks", "unknown"),
            ("吊带长筒袜", "袜口至大腿根", "garter_socks", "thigh"),
        ]
        for name, detail, style, length in cases:
            with self.subTest(name=name, detail=detail):
                obj = item(name, "socks", name, detail=detail)
                rows = build_manage([obj], slot="cabinet:" + style)["items"]
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["sock_length"], length)
                self.assertEqual(build_item_detail(obj)["sock_length"], length)
                self.assertNotIn("detail", rows[0])
        secret = item("s", "intimate", "蕾丝吊带大腿袜", detail="袜口至大腿")
        self.assertEqual(build_manage([secret], mode="off"), build_manage([], mode="off"))
        self.assertEqual(build_item_detail(secret)["sock_length"], "thigh")

    def test_other_clothing_and_fabric_details(self):
        for slot, name, detail, leaf, texture in [
            ("onepiece", "素雪", "短款衬衫裙，真丝", "shirt_dress", "silk"),
            ("bottom", "内置短裤的百褶短裙", "缎面", "pleat_skirt", "satin"),
            ("top", "衬衫领针织上衣", "", "knit", "knit"),
            ("top", "雪纺衫", "可搭配皮革手套", "other_top", "sheer"),
            ("accessory", "半指手套", "", "gloves", ""),
            ("jewelry", "手套造型胸针", "", "brooch", ""),
            ("socks", "绢丝罗纹小腿袜", "", "crew_socks", "knit"),
            ("socks", "暗织樱瓣纹白丝袜", "", "other_socks", "hosiery"),
            ("bra", "薄纱蕾丝边胸衣", "", "bra", "sheer"),
            ("top", "雾衫", "不是蕾丝，采用纯棉", "other_top", "cotton"),
        ]:
            with self.subTest(name=name):
                obj = item(name, slot, name, detail=detail)
                row = build_item_detail(obj)
                self.assertEqual((row["style_key"], row["fabric"]), (leaf, texture))
                matched = build_manage([obj], slot="cabinet:" + leaf, mode="full")["items"][0]
                self.assertEqual((matched["fabric"], matched["style_key"]), (texture, leaf))

    def test_sleeves_and_outfit_skirt_lengths_in_query_payloads(self):
        cases = [
            ("set", "女仆套装", "短袖，百褶短裙", "short", "mini"),
            ("set", "长袖女仆裙套装", "裙摆及膝，配短款围裙", "long", "knee"),
            ("set", "女仆套装", "裙摆至小腿中部", "", "midi"),
            ("set", "女仆长裙套装", "短款围裙", "", "maxi"),
            ("set", "女仆套装", "长裤，配短款围裙", "", ""),
            ("set", "长袖西服套装", "", "long", None),
            ("top", "霁雪", "短袖棉衬衫", "short", None),
            ("onepiece", "无袖短裙", "可搭配长袖罩衫", "sleeveless", "mini"),
            ("outer", "风衣", "可搭配长袖上衣", "", None),
            ("onepiece", "短裙", "", "", "mini"),
        ]
        for slot, name, detail, sleeve, length in cases:
            with self.subTest(name=name, detail=detail):
                obj = item("X", slot, name, detail=detail)
                for row in [build_manage([obj])["items"][0], build_item_detail(obj)]:
                    self.assertEqual(row.get("length_key"), length)
                    self.assertEqual(row["sleeve_length"], sleeve)

    def test_independent_details_negation_and_trim(self):
        samples = [
            ("shoes", "旧绣花布鞋", "刺绣已经去除", {"shoe_embroidery": False}),
            ("shoes", "布鞋", "绣花：无，鞋头上翘", {"shoe_embroidery": False, "shoe_form":"upturned_toe"}),
            ("shoes", "素面布鞋", "没有任何刺绣", {"shoe_embroidery": False}),
            ("shoes", "谢公屐", "前后两齿已拆下", {"clog_teeth": False}),
            ("socks", "白丝袜", "袜口不过膝", {"sock_length":"unknown"}),
            ("socks", "白丝袜", "袜口到小腿中部，不是短袜", {"sock_length":"crew"}),
            ("top", "上衣", "主体纯棉，仅在袖口用蕾丝", {"fabric":"cotton"}),
            ("top", "上衣", "没有使用针织面料，采用缎面", {"fabric":"satin","style_key":"other_top"}),
            ("shoes", "云纹帆布鞋", "", {"fabric":"canvas","fabric_motif":"cloud","shoe_form":"plain","style_key":"cloth_shoes"}),
            ("shoes", "祥云纹帆布板鞋", "", {"fabric":"canvas","style_key":"sneakers","fabric_motif":"cloud"}),
            ("shoes", "云头锦履", "鞋面织锦", {"fabric":"brocade","fabric_motif":"","shoe_form":"cloud_toe"}),
            ("shoes", "云履", "", {"fabric":"","fabric_motif":"","shoe_form":"plain"}),
        ]
        for slot, name, detail, expected in samples:
            with self.subTest(detail=detail):
                obj = item("sample", slot, name, detail=detail)
                listed = build_manage([obj])["items"][0]
                for k, value in expected.items():
                    self.assertEqual(listed[k], value)
                    self.assertEqual(build_item_detail(obj)[k], value)

    def test_shape_and_hem_are_independent_filters(self):
        rows = [
            item("a", "bottom", "云纹百褶短裙"), item("b", "bottom", "迷你裙"),
            item("c", "onepiece", "短款背带裙"), item("d", "onepiece", "短袖衬衫中长裙"),
            item("e", "onepiece", "长袖连衣裙"), item("f", "bottom", "及膝包臀裙"),
            item("g", "bottom", "及踝鱼尾裙"), item("h", "bottom", "短款裙裤"),
            item("i", "panties", "短款蕾丝衬裙"),
        ]
        expected = {"skirt_mini": {"a", "b"}, "pleat_skirt": {"a"},
                    "dress_mini": {"c"}, "pinafore": {"c"}, "dress_midi": {"d"},
                    "skirt_knee": {"f"}, "skirt_maxi": {"g"}, "skort": {"h"}}
        for key, ids in expected.items():
            with self.subTest(key=key):
                data = build_manage(rows, slot="cabinet:" + key, mode="full")
                self.assertEqual({it["id"] for it in data["items"]}, ids)
        nav = build_manage(rows, mode="off")["filters"]["cabinet"]
        for root in nav:
            for facet in root.get("lengths", []):
                count = build_manage(rows, slot="cabinet:" + facet["key"], mode="off")["total"]
                self.assertEqual(facet["count"], count)
                self.assertLessEqual(len("cabinet:" + facet["key"]), 20)
        self.assertEqual(sum(node["count"] for node in nav), 8)
        self.assertEqual(build_item_detail(rows[4])["length_key"], "")
        self.assertEqual(build_item_detail(rows[1])["category_label"], "短款半身裙")
        self.assertEqual(build_item_detail(rows[-1])["category_root"], "private")

    def test_accessory_body_area_and_preserved_physical_slot(self):
        cases = [
            ("accessory", "绒面半指手套", "adorn", "gloves"),
            ("jewelry", "青铜步摇", "adorn", "hairpiece"),
            ("jewelry", "青玉禁步", "adorn", "belt"),
            ("accessory", "臂钏", "adorn", "armwear"),
            ("accessory", "灰绒袖套", "adorn", "armwear"),
            ("jewelry", "珍珠胸针", "adorn", "brooch"),
            ("jewelry", "翡翠扳指", "adorn", "ring"),
            ("accessory", "黑钢腕表", "adorn", "wrist"),
            ("prop", "银扣手包", "prop", "prop"),
            ("wig", "附发簪的假发", "vanity", "wig"),
            ("eyewear", "带金链的墨镜", "vanity", "eyewear"),
            ("shoes", "黑色袜靴", "shoes", "boots"),
            ("shoes", "软底绣花履", "shoes", "other_shoes"),
            ("socks", "短筒靴袜", "socks", "ankle_socks"),
            ("bottom", "百褶马面裙", "skirt", "horse_skirt"),
            ("onepiece", "短款缎面礼服", "dress", "occasion"),
        ]
        for slot, name, root, leaf in cases:
            with self.subTest(name=name):
                row = build_item_detail(item("1", slot, name))
                self.assertEqual((row["slot"], row["category_root"], row["style_key"]), (slot, root, leaf))

    def test_private_shapes_stay_private(self):
        cases = [("panties", "月白丝光绸衬裙", "slip"), ("intimate", "暗绯蕾丝胸衣", "bra"),
                 ("intimate", "银丝高位过膝袜", "high_thigh"), ("intimate", "睡眠眼罩", ""),
                 ("panties", "平角内裤", "boxer"), ("base", "长袖保暖上衣", "under_shirt")]
        for slot, name, shape in cases:
            value = item(name, slot, name)
            row = build_item_detail(value)
            self.assertEqual((row["style_key"], row["under_style"]), (slot, shape))
            self.assertEqual(build_manage([value], mode="off"), build_manage([], mode="off"))

    def test_suit_cut_uses_names_within_stored_slot(self):
        cases = [
            ("水墨氤氲纹改良女仆套装", "set_maid"), ("双排扣西服三件套", "set_suit"),
            ("炭灰羊毛西装", "set_suit"), ("交领汉服套装", "set_hanfu"),
            ("月白齐腰襦裙", "set_hanfu"), ("明制袄裙两件套", "set_hanfu"),
            ("校服运动套装", "set_sport"), ("银蓝水手服", "set_academy"),
            ("棉麻短衫半裙组合", "set_garden"), ("秋日游园两件套", "set_garden"),
            ("丝绸三件套", "set_other"), ("silk jumpsuit", "set_other"),
        ]
        inventory = [item(name, "set", name) for name, _ in cases]
        inventory.extend([item("outer", "outer", "炭灰西装外套"), item("skirt", "bottom", "汉服马面裙")])
        for entry, (_, style) in zip(inventory, cases):
            with self.subTest(name=entry.name):
                row = build_item_detail(entry)
                self.assertEqual((row["category_root"], row["category"], row["style_key"]), ("set", "set", style))
        for style in ("set_suit", "set_hanfu"):
            matching = build_manage(inventory, slot="cabinet:" + style)["items"]
            self.assertEqual({row["id"] for row in matching}, {name for name, key in cases if key == style})
        self.assertEqual(build_item_detail(inventory[-2])["style_key"], "blazer")
        self.assertEqual(build_item_detail(inventory[-1])["style_key"], "horse_skirt")

    def test_hosiery_lengths_and_boot_height_are_independent_of_heels(self):
        cases = {
            "socks": [
                ("隐形短袜", "ankle_socks"), ("运动小腿袜", "crew_socks"),
                ("法式及膝袜", "knee_socks"), ("罗纹过膝袜", "thigh_socks"),
                ("绒面大腿根高位过膝袜", "high_thigh"), ("绸质大腿袜", "high_thigh"),
                ("连裤袜", "tights"), ("吊带长筒袜", "garter_socks"),
                ("复古吊带花纹过膝袜", "garter_socks"), ("短筒靴袜", "ankle_socks"),
            ],
            "shoes": [
                ("绒面细跟高跟鞋", "heels"), ("烟灰高跟凉鞋", "sandals"),
                ("短靴", "ankle_boots"), ("皮革及踝系带靴", "ankle_boots"),
                ("长筒高跟靴", "tall_boots"), ("过膝长靴", "tall_boots"),
                ("轻巧袜靴", "boots"), ("帆布运动鞋", "sneakers"),
                ("编织细带凉鞋", "sandals"), ("居家拖鞋", "slippers"),
                ("乐福单鞋", "flats"), ("无名旧履", "other_shoes"),
            ],
        }
        rows = [item(f"{slot}-{i}", slot, name) for slot, entries in cases.items()
                for i, (name, _) in enumerate(entries)]
        for slot, entries in cases.items():
            for i, (name, key) in enumerate(entries):
                with self.subTest(slot=slot, name=name):
                    data = build_manage(rows, slot="cabinet:" + key, query=name)
                    row = next(r for r in data["items"] if r["id"] == f"{slot}-{i}")
                    self.assertEqual((row["style_key"], row["category_root"]), (key, slot))
                    if slot == "shoes":
                        self.assertEqual(row["heel_shape"], "high" if "高跟" in name else "flat")

    def test_layer_styles_follow_slot_and_garment_shape(self):
        # 故意用从未出现的前缀及复合名称，验证与实例库存、颜色和商品 ID 无关。
        cases = [
            ("top", "针织运动背心", "tops", "tank", "tank"),
            ("top", "细肩带针织背心", "tops", "cami", "cami"),
            ("top", "绞花连帽卫衣", "tops", "hoodie", "hoodie"),
            ("top", "Polo领T恤", "tops", "polo", "polo"),
            ("top", "针织衬衫", "tops", "shirt", "shirt"),
            ("outer", "松针开衫", "outer", "outer", "cardigan"),
            ("outer", "短夹克", "outer", "outer", "jacket"),
            ("outer", "及踝风衣", "outer", "outer", "trench"),
            ("onepiece", "细肩带长裙", "dress", "dress", "slip_dress"),
            ("onepiece", "丝质衬衫裙", "dress", "dress", "shirt_dress"),
            ("bottom", "A字百褶半身裙", "skirt", "skirt", "pleat_skirt"),
            ("bottom", "刺绣围裹裙", "skirt", "skirt", "wrap_skirt"),
            ("bottom", "褶裥裙裤", "pants", "pants", "skort"),
            ("bottom", "褶裥短裤", "pants", "pants", "shorts"),
            ("bottom", "九分裤", "pants", "pants", "cropped"),
            ("shoes", "镂空袜靴", "shoes", "shoes", "boots"),
            ("shoes", "高跟凉鞋", "shoes", "shoes", "sandals"),
            ("shoes", "高帮运动鞋", "shoes", "shoes", "sneakers"),
            ("socks", "靴里过膝袜", "socks", "socks", "thigh_socks"),
            ("socks", "中筒袜", "socks", "socks", "crew_socks"),
            ("jewelry", "雕花发簪", "adorn", "jewelry", "hairpiece"),
            ("accessory", "雕花发簪", "adorn", "accessory", "hairpiece"),
            ("prop", "《针织衬衫的历史》", "prop", "prop", "prop"),
            ("base", "针织运动背心", "private", "base", "base"),
            ("outer", "雾境飞羽", "outer", "outer", "other_outer"),
        ]
        for slot, name, root, shape, style in cases:
            with self.subTest(slot=slot, name=name):
                single = item("new", slot, "流光" + name)
                for key in {root, shape, style}:
                    data = build_manage([single], slot=f"cabinet:{key}", query="流光", mode="full")
                    self.assertEqual(data["total"], 1, key)
                detail = build_item_detail(single)
                self.assertEqual((detail["category_root"], detail["category"], detail["style_key"]),
                                 (root, shape, style))
                self.assertEqual(detail["style_label"], data["items"][0]["category_label"])
                self.assertEqual(detail["name"], "流光" + name)

    def test_color_accepts_only_complete_three_or_six_digit_hex(self):
        def tint(color):
            return build_item_detail(item("id", "top", "衬衫", color=color))["hex"]

        self.assertEqual(tint("#9Af"), "#99aaff")
        self.assertEqual(tint(" #B87CE0 "), "#b87ce0")
        for color in ("#12", "#ABCDEF22", "#123;display:none", "#12xz45"):
            self.assertEqual(tint(color), tint("未知颜色"))
        self.assertNotEqual(tint("竹青"), tint("未知颜色"))

    def test_garments_keep_slot_semantics(self):
        cases = [
            ("top", "月白衬衫", "shirt"), ("top", "白Ｔ－shirt", "tee"),
            ("top", "绞花针织短袖衫", "knit"), ("top", "云影", "other_top"),
            ("bottom", "松石绿半身裙", "skirt"), ("bottom", "褶边裙裤", "pants"),
            ("onepiece", "交领褶子长裙", "dress"), ("onepiece", "连体裤", "other_one"),
            ("onepiece", "游泳衣", "other_one"), ("bottom", "云锦", "other_bottom"),
            ("outer", "针织开衫", "outer"), ("set", "衬衫半裙套装", "set"),
            ("shoes", "袜靴", "shoes"), ("socks", "靴袜", "socks"),
            ("panties", "月白衬裙", "panties"), ("prop", "《诗经》", "prop"),
            ("prop", "《连衣裙的历史》", "prop"), ("dress", "旧槽位", "extra"),
        ]
        for slot, name, expected in cases:
            with self.subTest(slot=slot, name=name):
                single = item("i", slot, name)
                data = build_manage([single], slot=f"cabinet:{expected}", mode="full")
                self.assertEqual(data["total"], 1)
                row = data["items"][0]
                self.assertEqual(row["category"], expected)
                self.assertEqual(row["slot"], slot)
                self.assertEqual(build_item_detail(single)["category_label"], row["category_label"])

    def test_nav_matches_counts_and_argument_contract(self):
        items = [item("a", "top", "衬衫"), item("b", "top", "针织上衣"),
                 item("c", "bottom", "半身裙"), item("d", "bra", "贴身"),
                 item("e", "implant", "义肢"), item("f", "legacy", "旧物")]
        for visible in (False, True):
            result = build_manage(items, mode="full" if visible else "off")
            roots = result["filters"]["cabinet"]
            self.assertEqual(sum(node["count"] for node in roots), result["filters"]["visible_total"])
            self.assertEqual(("private" in [node["key"] for node in roots]), visible)
            keys = set()
            for root in roots:
                for node in [root, *root["children"]]:
                    key = node["key"]
                    self.assertNotIn(key, keys)
                    keys.add(key)
                    self.assertLessEqual(len("cabinet:" + key), 20)
                    filtered = build_manage(items, slot=f"cabinet:{key}", mode="full" if visible else "off")
                    self.assertEqual(filtered["total"], node["count"])
            self.assertTrue({"shirt", "knit", "tee", "skirt", "pants", "dress", "shoes", "socks"} <= keys)
        self.assertEqual(build_manage(items, slot="top")["total"], 2)
        self.assertEqual(build_manage(items, slot="cabinet:unknown")["total"], 0)

    def test_restricted_response_contains_no_private_names_or_counts(self):
        items = [item("a", "shoes", "软底鞋"),
                 item("private-id", "panties", "隐蔽长裙", color="独有色", signature=1)]
        pending = [{"id": 1, "item_id": "private-id", "item_name": "隐蔽长裙"},
                   {"id": 2, "item_id": "a", "item_name": "软底鞋"}]
        overrides = [{"instruction": "今天想穿隐蔽长裙", "strict": True}]
        args = {"pending": pending, "overrides": overrides}
        hidden = build_manage(items, mode="off", **args)
        baseline = build_manage(items[:1], pending=pending[1:], mode="off")
        self.assertEqual(hidden, baseline)
        self.assertNotIn("隐蔽", json.dumps(hidden, ensure_ascii=False))
        self.assertEqual(build_manage(items, **args, mode="full")["override_count"], 1)
        self.assertEqual(build_manage(items, slot="cabinet:private", mode="off")["total"], 0)

    def test_filter_before_paging_and_counts_ignore_search(self):
        items = [item(str(i), "bottom", f"青色半身裙{i}", color="青") for i in range(45)]
        items.extend(item(f"p{i}", "bottom", f"黑裤{i}", color="黑") for i in range(60))
        result = build_manage(items, slot="cabinet:skirt", query="青", color="青", page=2)
        self.assertEqual((result["pages"], result["total"], len(result["items"])), (2, 45, 15))
        self.assertEqual(result["filters"]["visible_total"], 105)
        self.assertTrue(all(row["category"] == "skirt" for row in result["items"]))

    def test_archived_record_from_live_query_appears_once(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger = Ledger(Path(folder) / "wardrobe.db")
            try:
                ledger.upsert_item(item_id="arch", name="成员衬衫", slot="top", color="蓝")
                ledger.set_archived("arch", True)
                rows = [*ledger.list_items(), *ledger.list_archived()]
                self.assertEqual(build_manage(rows)["filters"]["visible_total"], 0)
                result = build_manage(rows, include_archived=True, slot="cabinet:shirt")
                self.assertEqual([it["id"] for it in result["items"]], ["arch"])
                self.assertEqual(result["filters"]["visible_total"], 1)
            finally:
                ledger.close()


if __name__ == "__main__":
    unittest.main()
