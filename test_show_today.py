"""自然会话展示的离线回归。通过真实 SDK 注册、日期账本及卡片模板，替换模型和收发能力。"""
import asyncio
import logging
import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from maibot_sdk.context import PluginContext

package = types.ModuleType("wardrobe_show_tests")
package.__path__ = [str(Path(__file__).resolve().parent)]
sys.modules[package.__name__] = package
from wardrobe_show_tests import plugin
from wardrobe_show_tests.generation import GenerationResult
from wardrobe_show_tests.wardrobe import Ledger
from wardrobe_show_tests.weather import Weather


class ShowTodayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bot = plugin.WardrobePlugin()
        self.bot.set_plugin_config({})
        self.bot._nickname = "阿澄"
        self.bot._ledger = Ledger(Path(folder.name) / "mock.db")
        self.addCleanup(self.bot._ledger.close)
        self.bot._weather = SimpleNamespace(get=lambda: Weather(), local_date=lambda: date(2026, 11, 28))
        self.target = "current-demo-stream"
        self.render = AsyncMock(return_value={"image_base64": "synthetic-png"})
        self.send = AsyncMock(return_value={"sent": True})
        self.lookup = AsyncMock(return_value={"stream_id": self.target, "is_group_session": False})
        self.bot._set_context(SimpleNamespace(
            logger=logging.getLogger("wardrobe-tests"),
            chat=SimpleNamespace(get_stream_by_user_id=self.lookup),
            render=SimpleNamespace(html2png=self.render),
            send=SimpleNamespace(image=self.send, text=AsyncMock(), forward=AsyncMock())))
        self.generate = AsyncMock(return_value=GenerationResult(
            ok=True, payload={"top": {"name": "演示外套", "detail": "私物代号"},
                              "panties": {"name": "私物代号"}},
            reason="搭配理由里也有私物代号", styling={"hair": "发型注释里的私物代号"}))
        mocker = patch.object(plugin.generation, "generate", self.generate)
        mocker.start()
        self.addCleanup(mocker.stop)
        self.group = dict(stream_id=self.target, chat_id=self.target, group_id="g", platform="demo", user_id="u")
        self.private = dict(stream_id=self.target, platform="demo", user_id="u")

    async def test_contextual_tool_contract(self):
        info = self.bot.tool_today.__maibot_component_info__
        self.assertEqual(info.name, "wardrobe_today")
        self.assertEqual([param.name for param in info.parameters], ["show_card"])
        for cue in ("昵称", "别称", "省略称呼", "接着上文", "别人", "夸赞", "不发图", "澄清"):
            self.assertIn(cue, info.description)
        self.assertNotIn("麦麦", info.description)
        self.send.assert_not_awaited()

    async def test_requested_card_delivered_once_to_current_group(self):
        out = await self.bot.tool_today(**self.group)
        self.assertTrue(out["stop_after_execution"])
        self.assertTrue(out["success"])
        self.assertEqual(self.send.await_args.args, ("synthetic-png", self.target))
        self.assertEqual(self.send.await_count, 1)
        self.bot.ctx.send.text.assert_not_awaited()
        html = self.render.await_args.args[0]
        self.assertIn("阿澄", html)
        self.assertIn("演示外套", html)
        self.assertNotIn("私物代号", html + out["content"])
        self.lookup.assert_not_awaited()

    async def test_text_only_and_repeated_look_use_one_daily_record(self):
        first, second = await asyncio.gather(
            self.bot.tool_today(show_card=False, **self.group),
            self.bot.tool_today(show_card=False, **self.group))
        self.generate.assert_awaited_once()
        self.assertEqual(first, second)
        self.assertNotIn("stop_after_execution", first)
        self.assertIn("演示外套", first["content"])
        self.assertNotIn("私物代号", first["content"])
        self.render.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_channel_and_config_boundaries(self):
        for mode, matched, expected in (
            ("auto", True, True), ("never", True, False), ("count_only", True, False),
            ("always", False, False), ("auto", False, False)):
            with self.subTest(mode=mode, matched=matched):
                self.bot.config.display.discreet_display = mode
                self.lookup.return_value = {"stream_id": self.target if matched else "other",
                                            "is_group_session": False}
                res = await self.bot.tool_today(show_card=False, **self.private)
                self.assertEqual("私物代号" in res["content"], expected)
        self.bot.config.display.discreet_display = "always"
        public = await self.bot.tool_today(show_card=False, **self.group)
        self.assertIn("私物代号", public["content"])
        self.lookup.side_effect = RuntimeError("private lookup failed")
        safe = await self.bot.tool_today(show_card=False, **self.private)
        self.assertNotIn("私物代号", safe["content"])

    async def test_confirmed_private_card_uses_current_target_and_respects_mode(self):
        for mode, can_show in (("auto", True), ("never", False), ("count_only", False)):
            with self.subTest(mode=mode):
                self.bot.config.display.discreet_display = mode
                self.send.reset_mock()
                res = await self.bot.tool_today(**self.private)
                self.assertTrue(res["stop_after_execution"])
                self.send.assert_awaited_once()
                self.assertEqual(self.send.await_args.args, ("synthetic-png", self.target))
                self.assertEqual("私物代号" in self.render.await_args.args[0], can_show)

    async def test_private_card_through_real_sdk_capability_adapters(self):
        calls = []
        async def rpc(method, plugin_id, payload, **options):
            self.assertEqual(method, "cap.call")
            cap = payload["capability"]
            args = payload["args"]
            calls.append(cap)
            if cap == "chat.get_stream_by_user_id":
                self.assertEqual(args, {"user_id": "u", "platform": "demo"})
                return {"success": True, "stream": {"stream_id": self.target, "is_group_session": False}}
            if cap == "render.html2png":
                self.assertIn("私物代号", args["html"])
                return {"success": True, "result": {"image_base64": "fixture-png"}}
            self.assertEqual(cap, "send.image")
            self.assertEqual((args["image_base64"], args["stream_id"]), ("fixture-png", self.target))
            self.assertTrue(args["return_details"])
            return {"success": True, "sent": True, "message_id": "fixture-receipt"}

        self.bot._set_context(PluginContext("test.wardrobe", rpc_call=rpc))
        result = await self.bot.tool_today(**self.private)
        self.assertTrue(result["stop_after_execution"])
        self.assertEqual(calls, ["chat.get_stream_by_user_id", "render.html2png", "send.image"])

    async def test_auto_daily_off_still_returns_saved_today(self):
        await self.bot.tool_today(show_card=False, **self.group)
        self.bot.config.plugin.auto_daily = False
        stored = await self.bot.tool_today(show_card=False, **self.group)
        self.assertIn("演示外套", stored["content"])
        self.generate.assert_awaited_once()

    async def test_disabled_empty_or_conflicting_target_is_inert(self):
        for values in ({}, {"stream_id": "A", "chat_id": "B"}):
            self.assertFalse((await self.bot.tool_today(**values))["success"])
        self.bot.config.plugin.enabled = False
        self.assertFalse((await self.bot.tool_today(**self.group))["success"])
        self.bot.config.plugin.enabled = True
        self.bot.config.plugin.auto_daily = False
        self.assertFalse((await self.bot.tool_today(**self.group))["success"])
        self.generate.assert_not_awaited()
        self.render.assert_not_awaited()
        self.send.assert_not_awaited()

    async def test_fallbacks_do_not_suppress_text_or_send_twice(self):
        self.bot.config.display.show_card = False
        text = await self.bot.tool_today(**self.group)
        self.assertIn("演示外套", text["content"])
        self.render.assert_not_awaited()
        self.bot.config.display.show_card = True
        self.render.return_value = {}
        empty = await self.bot.tool_today(**self.group)
        self.assertIn("演示外套", empty["content"])
        self.send.assert_not_awaited()
        self.render.return_value = {"image_base64": "synthetic-png"}
        for receipt in ({"sent": False}, RuntimeError("私物代号")):
            self.send.reset_mock()
            self.send.return_value = receipt
            self.send.side_effect = receipt if isinstance(receipt, Exception) else None
            out = await self.bot.tool_today(**self.group)
            self.assertNotIn("stop_after_execution", out)
            self.assertIn("演示外套", out["content"])
            self.assertNotIn("私物代号", out["content"])
            self.send.assert_awaited_once()
        self.bot.ctx.send.text.assert_not_awaited()

    async def test_failed_generation_does_not_echo_diagnostics(self):
        self.generate.return_value = GenerationResult(ok=False, errors=["私物代号"])
        out = await self.bot.tool_today(**self.group)
        self.assertFalse(out["success"])
        self.assertNotIn("私物代号", str(out))
        self.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
