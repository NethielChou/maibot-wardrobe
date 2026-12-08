"""SDK 注册与 WebUI 声明必须都有受众和回归用例。可独立运行或由 unittest 发现。"""
import ast
import importlib
import json
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# 键是 SDK 的注册名，值是预期受众。新增入口同时加入行为测试的调用表。
CHAT = {"衣橱", "wardrobe_today", "wardrobe_wear", "wardrobe_list", "wardrobe_discard"}
PUBLIC = {"get_today_outfit"}
LOCAL = {
    "webui_overview", "webui_outfit", "webui_history", "webui_manage",
    "webui_item", "webui_home", "webui_rules", "webui_set_favorite",
    "webui_set_locked", "webui_toggle_archive", "webui_save_rule",
    "webui_delete_rule", "webui_resolve_pending",
}
AUDITED = CHAT | PUBLIC | LOCAL
SDK_DECORATORS = {
    "API", "Action", "Command", "Tool", "HookHandler", "EventHandler",
    "HomeCard", "DesktopPetButton", "ConfigWidget", "WorkflowStep",
    "MessageGateway", "ReplyExtension", "LLMProvider",
}


def load_plugin():
    name = "wardrobe_privacy_checks"
    if name not in sys.modules:
        package = types.ModuleType(name)
        package.__path__ = [str(ROOT)]
        sys.modules[name] = package
    return importlib.import_module(name + ".plugin")


def components(plugin_type):
    found = {}
    for attr in dir(plugin_type):
        info = getattr(getattr(plugin_type, attr), "__maibot_component_info__", None)
        if info is not None:
            if info.name in found:
                raise ValueError(f"重复的 SDK 注册名 {info.name}")
            found[info.name] = (attr, info)
    return found


def source_registrations(source):
    tree = ast.parse(source)
    aliases = {
        item.asname or item.name: item.name for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("maibot_sdk")
        for item in node.names
    }
    for node in ast.walk(tree):
        for dec in getattr(node, "decorator_list", []):
            target = dec.func if isinstance(dec, ast.Call) else dec
            name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            if aliases.get(name, name) not in SDK_DECORATORS:
                continue
            args = dec.args if isinstance(dec, ast.Call) else []
            keys = dec.keywords if isinstance(dec, ast.Call) else []
            registration = next((kw.value for kw in keys if kw.arg == "name"), args[0] if args else None)
            # 动态计算的名称需改用可审计的稳定注册名。
            yield registration.value if isinstance(registration, ast.Constant) else "<动态注册名>"


class RegistrationTests(unittest.TestCase):
    def test_registered_audiences(self):
        found = components(type(load_plugin().create_plugin()))
        self.assertEqual(set(found), AUDITED)
        for name, (_, info) in found.items():
            if name in LOCAL | PUBLIC:
                self.assertEqual(info.type.value, "API")
                self.assertIs(info.public, name in PUBLIC)
                self.assertEqual(str(info.version), "1")
            else:
                self.assertIn(info.type.value, {"COMMAND", "TOOL", "Command", "Tool", "command", "tool"})

        paths = ROOT.rglob("*.py")
        names = [name for path in paths if not path.name.startswith("test_")
                 and not any(p in {".git", ".venv", "venv", "tests"} for p in path.relative_to(ROOT).parts)
                 for name in source_registrations(path.read_text(encoding="utf-8-sig"))]
        self.assertCountEqual(names, found.keys())

    def test_webui_bindings(self):
        pages = json.loads((ROOT / "webui.json").read_text(encoding="utf-8"))["pages"]
        found = components(type(load_plugin().create_plugin()))
        bindings = set()
        for page in pages:
            for section in ("queries", "actions"):
                for binding in page.get(section, {}).values():
                    name = binding["api"]
                    self.assertIn(name, LOCAL)
                    self.assertEqual(str(binding["version"]), str(found[name][1].version))
                    bindings.add(name)
        self.assertEqual(bindings, LOCAL)

    def test_new_registration_needs_review(self):
        sample = "from maibot_sdk import API as Entry\n@Entry(name='demo', public=False)\ndef extra(): pass"
        self.assertEqual(set(source_registrations(sample)) - AUDITED, {"demo"})


if __name__ == "__main__":
    unittest.main()

