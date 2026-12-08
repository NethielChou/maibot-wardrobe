"""静态约束只检查组件和数据使用边界，真实响应由行为测试核对。"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class BoundaryTests(unittest.TestCase):
    def test_visibility_calls_and_transports(self):
        calls = set()
        for path in ROOT.rglob("*.py"):
            if path.name.startswith("test_") or any(
                part in {".venv", "venv", ".git", "tests"} for part in path.relative_to(ROOT).parts
            ):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                here = node
                while here in parents and not isinstance(here, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    here = parents[here]
                caller = getattr(here, "name", "")
                name = ast.unparse(node.func)
                location = f"{path.name}:{node.lineno}"
                if path.name == "plugin.py" and name == "visibility.project":
                    calls.add(caller)
                    self.assertTrue({"group_pref", "private_pref"} <= {k.arg for k in node.keywords}, location)
                if name in {"resolve_mode", "visibility.resolve_mode"}:
                    self.assertEqual((path.name, caller), ("visibility.py", "resolve_mode_scoped"), location)
                if ".ctx.send." in name or name.startswith("ctx.send."):
                    self.assertEqual(path.name, "plugin.py", location)
                    self.assertIn(caller, {"_deliver", "_send_plain", "tool_today"}, location)
                if name.endswith(".call_capability"):
                    cap = node.args[0] if node.args else None
                    self.assertIsInstance(cap, ast.Constant, location)
                    self.assertIn((path.name, caller, cap.value), {
                        ("plugin.py", "_read_config_value", "config.get"),
                        ("generation.py", "generate", "llm.generate"),
                    }, location)
        self.assertTrue(calls, "未检测到穿搭投影")

if __name__ == "__main__":
    unittest.main()

