"""穿搭管理页接口回归，在临时衣柜中运行。"""
import asyncio
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest

if __package__:
    from .plugin import WardrobePlugin
    from .wardrobe import Ledger
else:
    pkg = types.ModuleType("rule_desk_test_package")
    pkg.__path__ = [str(Path(__file__).resolve().parent)]
    sys.modules[pkg.__name__] = pkg
    from rule_desk_test_package.plugin import WardrobePlugin
    from rule_desk_test_package.wardrobe import Ledger


class DeskTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.ledger = Ledger(Path(self.directory.name) / "wardrobe.db")
        self.addCleanup(self.ledger.close)
        self.plugin = WardrobePlugin()
        self.plugin._ledger = self.ledger
        self.plugin._webui_discreet_visible = lambda: True

    async def rules(self):
        return (await self.plugin.webui_rules())["data"]["rules"]

    async def test_edit_cache_conflict_expiry_and_single_delete(self):
        l = self.ledger
        l.add_override(instruction="旧要求", created_by="admin", strict=True)
        old = (await self.rules())[0]
        l.save_outfit(day=date.today().isoformat(), payload={"outfit": {}}, weather="")
        response = await self.plugin.webui_save_rule(id=old["id"], expected=old["version"],
            instruction="穿毛衣", strict=False, expires_at="2099-02-03T15:00")
        self.assertTrue(response["success"], response)
        self.assertIsNone(l.get_outfit())
        self.assertEqual(l.active_overrides(), ["穿毛衣"])
        self.assertEqual(l.strict_overrides(), [])
        current = (await self.rules())[0]
        self.assertEqual(current["expires_at"], "2099-02-03T15:00:00")
        self.assertFalse((await self.plugin.webui_delete_rule(id=old["id"], expected=old["version"]))["success"])
        l.add_override(instruction="留着", created_by="admin", strict=True)
        self.assertTrue((await self.plugin.webui_delete_rule(id=current["id"],expected=current["version"]))["success"])
        self.assertEqual(l.active_overrides(), ["留着"])

    async def test_duplicate_and_invalid_form(self):
        a,b = await asyncio.gather(*(self.plugin.webui_save_rule(instruction="下雨穿靴",strict=True) for _ in range(2)))
        self.assertTrue(a["success"] and b["success"])
        self.assertEqual(len(await self.rules()),1)
        for fields in [{"instruction":" "},{"instruction":"x"*501},{"instruction":"不能过期","expires_at":"2020-01-01T01:23"},{"instruction":"test","strict":"false"}]:
            self.assertFalse((await self.plugin.webui_save_rule(**fields))["success"])
        self.assertEqual(len(await self.rules()),1)
        self.assertFalse((await self.plugin.webui_delete_rule())["success"])

    def request(self, item, slot):
        self.ledger.upsert_item(item_id=item,name=item,slot=slot,color="白",source="given")
        return self.ledger.add_pending_discard(item_id=item,item_name=item,requested_by="mai")

    async def test_restricted_actions_and_visible_queue(self):
        public = self.request("衬衫", "top")
        private = self.request("私密明细", "bra")
        self.ledger.add_override(instruction="隐私原文",created_by="admin")
        r = (await self.rules())[0]
        self.plugin._webui_discreet_visible = lambda: False
        view = (await self.plugin.webui_rules())["data"]
        self.assertFalse(view["rules_visible"])
        self.assertEqual(view["rules"],[])
        self.assertEqual([p["id"] for p in view["pending"]],[public])
        self.assertFalse((await self.plugin.webui_save_rule(instruction="x"))["success"])
        self.assertFalse((await self.plugin.webui_delete_rule(id=r["id"],expected=r["version"]))["success"])
        for op in ("reject","approve"):
            err = await self.plugin.webui_resolve_pending(request_id=private,action=op)
            absent = await self.plugin.webui_resolve_pending(request_id=999,action=op)
            self.assertEqual(err,absent)
            self.assertNotIn("私密",json.dumps(err,ensure_ascii=False))
        self.assertEqual(len(self.ledger.list_pending()),2)
        self.assertFalse(self.ledger.get_item("私密明细").archived)
        for fn in (self.plugin.webui_item, self.plugin.webui_set_favorite,
                   self.plugin.webui_set_locked, self.plugin.webui_toggle_archive):
            self.assertEqual(await fn(id="私密明细"), await fn(id="不存在"))
        self.assertTrue((await self.plugin.webui_resolve_pending(request_id=public,action="reject"))["success"])
        self.assertFalse(self.ledger.get_item("衬衫").archived)

    async def test_locked_and_double_approval(self):
        rid=self.request("背心","top")
        self.ledger.set_meta("locked_ids","背心")
        self.assertFalse((await self.plugin.webui_resolve_pending(request_id=rid,action="approve"))["success"])
        self.assertEqual(len(self.ledger.list_pending()),1)
        self.ledger.set_meta("locked_ids","")
        a,b=await asyncio.gather(*(self.plugin.webui_resolve_pending(request_id=rid,action="approve") for _ in range(2)))
        self.assertEqual(sum(bool(r["success"]) for r in [a,b]),1)
        self.assertTrue(self.ledger.get_item("背心").archived)
        self.assertEqual(self.ledger.list_pending(),[])
        self.ledger.set_archived("背心", False)
        self.assertFalse(self.ledger.get_item("背心").archived)

if __name__ == "__main__":
    unittest.main()

