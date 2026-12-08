"""用两座临时 SQLite 衣柜比较真实注册处理器在完全隐藏设置下的完整输出。"""
import logging
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_privacy_exits import AUDITED, components, load_plugin

plugin = load_plugin()
from wardrobe_privacy_checks import wardrobe, webui_data
from wardrobe_privacy_checks.weather import Weather


class ContractTests(unittest.IsolatedAsyncioTestCase):
    async def collect(self, folder, include_private):
        bot = plugin.create_plugin()
        bot.set_plugin_config({})
        bot.config.display.discreet_display = "never"
        bot.config.linkage.share_outfit = True   # 公开接口需显式开启
        bot.config.plugin.auto_daily = False
        bot._ledger = ledger = wardrobe.Ledger(folder / "wardrobe.db")
        self.addCleanup(ledger.close)
        today = date.today()
        bot._weather = SimpleNamespace(local_date=lambda: today, get=lambda: Weather())
        send = SimpleNamespace(forward=AsyncMock(return_value={"sent": True}),
                               text=AsyncMock(return_value={"sent": True}),
                               image=AsyncMock(return_value={"sent": True}))
        bot._set_context(SimpleNamespace(send=send, logger=logging.getLogger("wardrobe.contract"),
                                        render=SimpleNamespace(html2png=AsyncMock(return_value={}))))
        outfit = {"top": {"name": "开衫", "color": "白", "detail": "演示说明"}}
        ledger.upsert_item(item_id="top_demo", name="开衫", color="白", slot="top", detail="演示说明")
        if include_private:
            ledger.upsert_item(item_id="hidden", name="测试私有物", slot="bra", color="", is_discreet=True)
            ledger.add_pending_discard(item_id="hidden", item_name="测试私有物", requested_by="admin")
            outfit["bra"] = {"name": "测试私有物"}
        ledger.save_outfit(day=today.isoformat(), payload={
            "outfit": outfit, "reason": "测试私有物" if include_private else "",
            "styling": {"hair": "昨天那件"} if include_private else {},
        }, weather="")
        context = dict(stream_id="demo-stream", group_id="g", user_id="u", platform="demo")
        queries = {
            "衣橱": dict(**context, text="/衣橱 衣柜"),
            "wardrobe_list": context, "wardrobe_today": dict(**context, show_card=False),
            "wardrobe_wear": context, "wardrobe_discard": dict(**context, target="hidden"),
            "get_today_outfit": {}, "webui_overview": {}, "webui_history": {}, "webui_outfit": {},
            "webui_manage": {}, "webui_home": {}, "webui_rules": {},
            "webui_item": {"id": "hidden"},
            "webui_set_favorite": {"id": "hidden", "value": True},
            "webui_set_locked": {"id": "hidden", "value": True},
            "webui_toggle_archive": {"id": "hidden", "archived": True},
            "webui_save_rule": {"instruction": "日常", "strict": False},
            "webui_delete_rule": {"id": 1}, "webui_resolve_pending": {"request_id": 1, "action": "reject"},
        }
        self.assertEqual(set(queries), AUDITED, "新增入口需要实际调用用例")
        results = {}
        registry = components(type(bot))
        for name, args in queries.items():
            method = getattr(bot, registry[name][0])
            results[name] = await method(**args)
        await bot._flush_outbox()
        for method in vars(send):
            results["发送/" + method] = getattr(send, method).await_args_list
        for name in ("webui_manage", "webui_overview", "webui_outfit", "webui_rules", "webui_history",
                     "webui_home", "get_today_outfit", "wardrobe_list", "wardrobe_today"):
            self.assertTrue(results[name]["success"], (name, results[name]))
        self.assertTrue(results["get_today_outfit"]["result"]["items"])
        return results

    async def test_every_registered_response(self):
        with patch.object(plugin.generation, "generate", AsyncMock(return_value=plugin.generation.GenerationResult(ok=False))):
            folder = self.enterContext(tempfile.TemporaryDirectory())
            a, b = Path(folder) / "a", Path(folder) / "b"
            a.mkdir()
            b.mkdir()
            fixed = datetime.combine(date.today(), datetime.min.time())
            class FixedClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return fixed
            with patch.object(wardrobe, "_now", return_value=fixed.isoformat()), patch.object(webui_data, "datetime", FixedClock):
                baseline = await self.collect(a, False)
                private = await self.collect(b, True)
            for key in baseline:
                with self.subTest(output=key):
                    self.assertEqual(baseline[key], private[key])


if __name__ == "__main__":
    unittest.main()

