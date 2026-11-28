"""检查配置 schema 里有没有空字符串选项。

Radix Select 不允许 <Select.Item value="">，空串会导致整个配置页崩溃。
这个脚本把生成的 schema 全量扫一遍，任何 choices 里出现空值都报出来。
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import config  # noqa: E402
from maibot_sdk import MaiBotPlugin  # noqa: E402


class _Stub(MaiBotPlugin):
    config_model = config.WardrobeConfig

    async def on_load(self) -> None:  # pragma: no cover - 仅用于生成 schema
        return None

    async def on_unload(self) -> None:  # pragma: no cover
        return None

    async def on_config_update(self, scope, config_data, version) -> None:  # pragma: no cover
        return None


schema = _Stub().get_webui_config_schema()

bad: list[str] = []
choice_fields: list[tuple[str, list]] = []


def walk(node, path: str = "") -> None:
    if isinstance(node, dict):
        if "choices" in node and isinstance(node["choices"], list):
            values = []
            for choice in node["choices"]:
                value = choice.get("value") if isinstance(choice, dict) else choice
                values.append(value)
                if value == "" or value is None:
                    bad.append(f"{path} -> {choice!r}")
            choice_fields.append((path, values))
        for key, value in node.items():
            walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            walk(value, f"{path}[{index}]")


walk(schema)

print("=== 所有下拉字段 ===")
for path, values in choice_fields:
    print(f"  {path}: {values}")

print()
if bad:
    print(f"❌ 发现 {len(bad)} 个空选项（会导致配置页崩溃）：")
    for item in bad:
        print(f"  {item}")
    raise SystemExit(1)

print("✅ 没有空选项，配置页可以正常渲染")
print(f"（schema 大小 {len(json.dumps(schema, ensure_ascii=False))} 字符）")