"""麦麦衣橱，换装大作战 —— 插件入口。

结构对齐本机 `mai-futures-sim`：
- 生命周期 on_load / on_unload / on_config_update
- 服务（ledger / weather / outbox）在 on_load 装配，on_unload 释放
- 命令与工具统一走同一个 `_execute` 主链路
- 多条输出用 outbox 攒起来，合并转发（失败回退普通文本）
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, ClassVar

from maibot_sdk import API, Command, Field, MaiBotPlugin, PluginConfigBase, Tool
from maibot_sdk.types import ToolParameterInfo, ToolParamType

from . import cards, generation, report, visibility, webui_data, webui_manage, linkage
from .config import WardrobeConfig
from .decision import DISCREET_SLOTS, SLOTS, check as check_outfit
from .wardrobe import Item, Ledger
from .weather import SenseProfile, Weather, WeatherSource, detect_sense

# 合并转发的批次延迟（秒）：短时间内的多条输出合成一条
OUTBOX_DELAY = 1.2


class WardrobePlugin(MaiBotPlugin):
    """衣橱插件主体。"""

    config_model: ClassVar[type[PluginConfigBase] | None] = WardrobeConfig

    def __init__(self) -> None:
        super().__init__()
        self._ledger: Ledger | None = None
        self._weather: WeatherSource | None = None
        self._outbox: dict[tuple[str, tuple[str, str, str]], list[dict[str, Any]]] = {}
        self._outbox_task: asyncio.Task[None] | None = None
        self._outbox_lock = asyncio.Lock()
        self._persona_cache: str = ""
        self._nickname: str = "麦麦"
        self._sense: SenseProfile = detect_sense("")
        self._lock = asyncio.Lock()

    # ────────── 生命周期 ──────────

    async def on_load(self) -> None:
        data_dir = Path(self.ctx.paths.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self._ledger = Ledger(data_dir / "wardrobe.db")

        # 时区 / 城市：先读本插件配置，联动开关打开时再尝试覆盖
        city = str(self.config.weather.city or "").strip()
        tz = str(getattr(self.config.weather, "timezone", "") or "").strip()

        # ── 插件联动（用户开关控制，默认全关）──
        self._life = None
        link_cfg = getattr(self.config, "linkage", None)
        if link_cfg is not None and bool(getattr(link_cfg, "follow_mai_life", False)):
            try:
                loc = await linkage.fetch_mai_life_location(self.ctx)
                if loc.usable:
                    city = loc.city or city
                    tz = loc.timezone or tz
                    self.ctx.logger.info("已读取麦生活的位置：%s / %s", city, tz)
                elif loc.note:
                    self.ctx.logger.debug("麦生活位置不可用：%s", loc.note)
            except Exception as exc:  # noqa: BLE001 - 联动失败绝不打断加载
                self.ctx.logger.debug("麦生活联动异常：%s", exc)

        if link_cfg is not None and bool(getattr(link_cfg, "follow_mai_weave", False)):
            try:
                self._life = await linkage.fetch_mai_weave_status(self.ctx)
                if self._life.usable:
                    city = self._life.city or city
                    tz = self._life.timezone or tz
                    self.ctx.logger.info("已联动麦织：%s", self._life.summary() or "(无活动)")
                elif self._life.note:
                    self.ctx.logger.debug("麦织状态不可用：%s", self._life.note)
            except Exception as exc:  # noqa: BLE001
                self.ctx.logger.debug("麦织联动异常：%s", exc)

        self._weather = WeatherSource(
            city=city,
            cache_hours=float(self.config.weather.cache_hours),
            timeout=float(self.config.weather.timeout_seconds),
            timezone_override=tz,
        )
        await self._refresh_persona()
        geo = self._weather.geo
        virtual = str(getattr(self.config.weather, "location_mode", "real")) == "virtual"
        place_desc = (f"虚构地点={self.config.weather.virtual_place or '(未填)'}"
                      if virtual else f"地区={geo.city or '未配置'}")
        src_note = ""
        self.ctx.logger.info(
            "衣橱已加载：主题=%s，贴身层=%s，丢弃=%s，天气敏感度=%s，"
            "%s(%s, 纬度%.1f, 当地时间%s%s)，数据=%s",
            self.config.display.theme, self.config.display.discreet_display,
            self.config.discard.mode, self._sense.label,
            place_desc, geo.timezone, geo.latitude,
            self._weather.local_now_text(), src_note, self._ledger.path,
        )
        if virtual:
            self.ctx.logger.info(
                "虚拟天气已启用：%s", self.config.weather.virtual_weather or "(未填描述)"
            )
        if self.config.generation.proactive_push:
            self.ctx.logger.info("主动播报已开启：每天 %s", self.config.generation.proactive_time)

    async def on_unload(self) -> None:
        if self._outbox_task is not None:
            self._outbox_task.cancel()
            self._outbox_task = None
        await self._flush_outbox()
        if self._ledger is not None:
            self._ledger.close()
            self._ledger = None
        self.ctx.logger.info("衣橱已卸载")

    async def on_config_update(self, scope: str, config_data: dict[str, object], version: str) -> None:
        del config_data
        if self._weather is not None:
            self._weather.set_city(
                self.config.weather.city,
                str(getattr(self.config.weather, "timezone", "") or ""),
            )
        await self._refresh_persona()
        self.ctx.logger.info("衣橱配置已更新：scope=%s version=%s", scope, version)

    # ────────── 人设 ──────────

    async def _read_config_value(self, key: str, default: str = "") -> str:
        """读宿主配置项；SDK 可能直接返回字符串，也可能返回 {success,value}。"""

        try:
            response = await self.ctx.call_capability("config.get", key=key, default=default)
        except Exception:  # noqa: BLE001 - 读不到不影响换装
            return default
        if isinstance(response, str):
            return response.strip()
        if isinstance(response, dict):
            if response.get("success") is False:
                return default
            return str(response.get("value") or "").strip()
        return default

    async def _refresh_persona(self) -> None:
        """读取麦麦人设原文与昵称，并据此判断天气敏感度。"""

        persona = await self._read_config_value("personality.personality", "")
        nickname = await self._read_config_value("bot.nickname", "") or "麦麦"
        if persona:
            self._persona_cache = persona
            self.ctx.logger.info("已读取人设（%d 字）", len(persona))
        self._nickname = nickname
        # 人设决定"在不在意天气"：拟人的会怕冷怕热，机器人/幽灵则不必
        self._sense = detect_sense(
            self._persona_cache,
            override=str(getattr(self.config.weather, "sense", "") or ""),
        )
        self.ctx.logger.info(
            "天气敏感度=%s（%s）", self._sense.label,
            "执行天气硬约束" if self._sense.enforce_constraints else "天气仅作参考",
        )

    # ────────── 输出：outbox + 合并转发 ──────────

    def _privacy_settings(self) -> tuple[str, str, str]:
        display = self.config.display
        return display.discreet_display, display.discreet_in_group, display.discreet_in_private

    def _chat_mode(self, channel: visibility.Channel) -> str:
        mode, group, private = self._privacy_settings()
        return visibility.resolve_mode_scoped(mode, channel, group_pref=group, private_pref=private)

    def _enqueue(self, target: str, *, text: str = "", image: str = "") -> None:
        """把一条输出排进 outbox；短延迟后统一 flush。"""

        if not target:
            return
        bucket = self._outbox.setdefault((target, self._privacy_settings()), [])
        if text:
            bucket.append({"type": "text", "content": text})
        if image:
            bucket.append({"type": "image", "content": image})
        if self._outbox_task is None or self._outbox_task.done():
            self._outbox_task = asyncio.create_task(self._flush_after(OUTBOX_DELAY))

    async def _flush_after(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            await self._flush_outbox()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self.ctx.logger.warning("合并输出任务异常：%s", type(exc).__name__)

    async def _flush_outbox(self) -> None:
        async with self._outbox_lock:
            if not self._outbox:
                return
            batches = self._outbox
            self._outbox = {}
            self._outbox_task = None
        for (target, settings), segments in batches.items():
            if segments and settings == self._privacy_settings():
                await self._deliver(target, segments, settings)

    async def _deliver(self, target: str, segments: list[dict[str, Any]],
                       settings: tuple[str, str, str]) -> None:
        """优先合并转发；不启用或失败则逐条普通发送。"""

        text_count = sum(1 for s in segments if s.get("type") == "text")
        image_count = sum(1 for s in segments if s.get("type") == "image")
        self.ctx.logger.info(
            "准备发送 target=%s 段数=%d（文本%d 图片%d）合并转发=%s",
            target, len(segments), text_count, image_count,
            self.config.display.use_forward,
        )

        if not self.config.display.use_forward:
            await self._send_plain(target, segments, settings)
            return

        nodes = [{"nickname": f"{self._nickname}的衣柜", "segments": [seg]} for seg in segments]
        sent = False
        try:
            result = await self.ctx.send.forward(
                nodes, target, return_details=True, storage_message=False,
                processed_plain_text="",
            )
            sent = bool(result.get("sent")) if isinstance(result, dict) else bool(result)
            self.ctx.logger.info("合并转发送达状态：%s", sent)
        except Exception as exc:  # noqa: BLE001 - 转发失败回退普通文本
            self.ctx.logger.warning("合并转发异常，回退普通发送：%s", type(exc).__name__)
            sent = False
        if sent:
            self.ctx.logger.info("合并转发已送达 target=%s", target)
            return
        self.ctx.logger.warning("合并转发未确认送达，回退普通发送 target=%s", target)
        await self._send_plain(target, segments, settings)

    async def _send_plain(self, target: str, segments: list[dict[str, Any]],
                          settings: tuple[str, str, str]) -> None:
        texts = [str(s.get("content", "")) for s in segments if s.get("type") == "text"]
        images = [str(s.get("content", "")) for s in segments if s.get("type") == "image"]
        if texts and settings == self._privacy_settings():
            try:
                await self.ctx.send.text("\n\n".join(texts), target, storage_message=False)
            except Exception as exc:  # noqa: BLE001
                self.ctx.logger.warning("发送文本失败：%s", type(exc).__name__)
        for image in images:
            if settings != self._privacy_settings():
                return
            try:
                await self.ctx.send.image(image, target, storage_message=False)
            except Exception as exc:  # noqa: BLE001
                self.ctx.logger.warning("发送图片失败：%s", type(exc).__name__)

    # ────────── 主链路 ──────────

    async def _today_outfit(self, *, channel: str, force_new: bool = False,
                            instruction: str = "", decided_by: str = "self",
                            allow_generate: bool = True) -> dict[str, Any]:
        """取今日穿搭：缓存优先，没有则生成。

        Returns:
            {"ok": bool, "view": ViewOutfit|None, "weather": Weather, "reason": str, "error": str}
        """

        assert self._ledger is not None
        # 关键：用**当地时间**的日期，不是运行机器的日期
        today = self._weather.local_date().isoformat() if self._weather is not None \
            else date.today().isoformat()
        weather = _build_weather(self.config, self._weather)
        if not self.config.weather.enabled:
            weather = Weather(season=weather.season, available=False, note="未启用天气",
                              timezone=weather.timezone, latitude=weather.latitude)

        if not force_new:
            cached = self._ledger.get_outfit(today)
            if cached is not None and cached.payload.get("outfit"):
                view = visibility.project(
                    cached.payload["outfit"],
                    reason=str(cached.payload.get("reason") or ""),
                    mode=self.config.display.discreet_display,   # type: ignore[arg-type]
                    channel=channel,                             # type: ignore[arg-type]
                    styling=_styling_of(cached.payload),
                    group_pref=str(self.config.display.discreet_in_group),
                    private_pref=str(self.config.display.discreet_in_private),
                )
                return {"ok": True, "view": view, "weather": weather,
                        "reason": "cached", "error": ""}

        async with self._lock:
            # 双检：并发下可能已被别的请求生成
            if not force_new:
                cached = self._ledger.get_outfit(today)
                if cached is not None and cached.payload.get("outfit"):
                    view = visibility.project(
                        cached.payload["outfit"],
                        reason=str(cached.payload.get("reason") or ""),
                        mode=self.config.display.discreet_display,   # type: ignore[arg-type]
                        channel=channel,                             # type: ignore[arg-type]
                        styling=_styling_of(cached.payload),
                        group_pref=str(self.config.display.discreet_in_group),
                        private_pref=str(self.config.display.discreet_in_private),
                    )
                    return {"ok": True, "view": view, "weather": weather,
                            "reason": "cached", "error": ""}

            if not allow_generate:
                return {"ok": False, "view": None, "weather": weather, "reason": "",
                        "error": "今日尚无穿搭记录"}

            overrides = self._ledger.active_overrides()
            if instruction:
                overrides = [instruction] + overrides

            # 联动读到的生活状态拼进提示词；读不到时返回空串，提示词不变
            life_block = linkage.world_block(getattr(self, "_life", None))

            result = await generation.generate(
                self.ctx, self.config,
                nickname=self._nickname,
                persona=self._persona_cache,
                weather=weather,
                world_block=life_block,
                recent_items=self._ledger.recent_names(30),
                overrides=overrides,
                sense=self._sense,
                strict_overrides=self._hard_overrides(),
                exposure_block=self._exposure_block(is_admin=(decided_by == "admin")),
            )

            if not result.ok:
                self.ctx.logger.warning("生成穿搭失败，尝试 %d 次", result.attempts)
                return {"ok": False, "view": None, "weather": weather, "reason": "",
                        "error": "生成失败"}

            outfit = result.payload or {}
            styling = dict(result.styling or {})
            saved = self._ledger.save_outfit(
                day=today,
                payload={"outfit": outfit, "reason": result.reason, "styling": styling},
                weather=weather.as_text(),
                decided_by=decided_by,
            )
            # 只有物理单品进 items 表；styling 是当日快照，绝不落 items。
            outfit = saved["outfit"]
            self._record_items(outfit)
            trimmed = self._ledger.trim_to(
                int(self.config.discard.trim_to),
                protect_given=bool(self.config.discard.protect_given),
            )
            if trimmed:
                self.ctx.logger.info("衣柜容量清理完成")

            view = visibility.project(
                outfit, reason=result.reason,
                mode=self.config.display.discreet_display,  # type: ignore[arg-type]
                channel=channel,                            # type: ignore[arg-type]
                styling=styling,
                group_pref=str(self.config.display.discreet_in_group),
                private_pref=str(self.config.display.discreet_in_private),
            )

            self.ctx.logger.info("已生成今日穿搭（尝试 %d 次）", result.attempts)
            return {"ok": True, "view": view, "weather": weather,
                    "reason": view.reason, "error": ""}

    def _hard_overrides(self) -> list[str]:
        """只有**管理员下达**的干涉才是硬约束，生成时必须满足。

        普通群友通过对话提出的要求只进提示词做软引导——
        这是用户明确的分工：管理员有硬约束，群友没有。
        """

        ledger = getattr(self, "_ledger", None)
        if ledger is None:
            return []
        try:
            return ledger.strict_overrides()
        except Exception:  # noqa: BLE001 - 老库无 strict 列时降级为无硬约束
            return []

    def _exposure_block(self, *, is_admin: bool = False) -> str:
        """告诉模型这次能露到什么程度。

        三档：
        - **管理员在场**：按主人要求来，不必自己加码遮掩；
        - **非人类存在**（能量体/小动物/机器人）：本来就没有衣物概念；
        - 其余：家里可以穿得随意，但没明确理由时不必主动裸露。

        这个区块**不影响 hard check**——check() 已允许完全真空，
        这里只影响模型的倾向，避免它在不该脱的场景莫名其妙全脱。
        """

        persona = str(self._persona_cache or "")

        if is_admin:
            return (
                "\n## 着装的边界\n"
                "每一个部位都可以穿，也都可以不穿，包括什么都不穿——"
                "这是主人明确允许的。按上面主人的要求来，不必自己加码遮掩。\n"
            )

        non_human = ("能量体", "灵体", "幽灵", "小动物", "机器人", "机械体",
                     "元素", "兽", "宠物", "数据体", "意识体", "没有身体",
                     "不需要穿", "不穿衣服")
        if any(k in persona for k in non_human):
            return (
                "\n## 着装的边界\n"
                "你本来就不是人类形态，没有「必须穿衣服」的规矩。"
                "穿不穿、穿几件，全看你此刻想不想——怎么自然怎么来。\n"
            )

        return (
            "\n## 着装的边界\n"
            "每个部位都可以穿也可以不穿。在家、在私密场合穿得随意是正常的；"
            "但没有明确理由时不必主动裸露，按情境自然决定就好。\n"
        )

    def _record_items(self, outfit: dict[str, Any]) -> None:
        """把这次穿的写进衣柜（记忆）。

        **同一次穿搭里同一个单品 ID 只计一次**：模型偶尔会把同一件首饰
        在同一个槽位的数组里列两遍，或者配饰与首饰里出现同名同槽的条目。
        按 ID 去重后，一次正式穿搭对单件衣物最多贡献 1 次穿着记录。
        """

        assert self._ledger is not None
        recorded: set[str] = set()

        for slot in SLOTS:
            value = outfit.get(slot)
            if not value:
                continue
            entries = value if isinstance(value, list) else [value]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("name") or "").strip()
                if not name:
                    continue
                item_id = _item_id(slot, name)
                if item_id in recorded:
                    continue
                recorded.add(item_id)
                self._ledger.upsert_item(
                    item_id=item_id, name=name, slot=slot,
                    color=str(entry.get("color") or "").strip(),
                    detail=str(entry.get("detail") or "").strip(),
                    is_discreet=visibility.is_sensitive_item(slot, entry),
                )

    async def _compose_today(self, *, target: str, channel: str,
                             force_new: bool = False, instruction: str = "",
                             decided_by: str = "self") -> bool:
        """生成/读取今日穿搭并输出（文本 + 可选卡片）。返回是否成功。"""

        data = await self._today_outfit(channel=channel, force_new=force_new,
                                        instruction=instruction, decided_by=decided_by)
        weather: Weather = data["weather"]
        if not data["ok"] or data["view"] is None or not (data["view"].slots or data["view"].discreet_count):
            text = report.format_degraded(weather.as_text())
            self._enqueue(target, text=text)
            return False

        view = data["view"]
        settings = self._privacy_settings()
        text = report.format_outfit(view, weather_text=weather.as_text())
        image = await self._today_card(view, weather) if self.config.display.show_card else ""
        if settings != self._privacy_settings():
            return False
        self._enqueue(target, text=text, image=image)
        return True

    async def _today_card(self, view: visibility.ViewOutfit, weather: Weather) -> str:
        html = cards.build_html(
            view,
            theme=self.config.display.theme,
            weather_text=f" · {weather.label}" if weather.available else "",
            day_text=f"{weather.city} · " if weather.city else "",
            footer_right=self._nickname,
            nickname=self._nickname,
        )
        return await cards.render_png(self.ctx, html)

    # ────────── 命令 ──────────

    def _command_allowed(self, *, group_id: str, platform: str, user_id: str,
                         is_local_operator: bool) -> bool:
        """管理员判定，三个来源任一命中即可：

        1. ``is_local_operator``：宿主认定的 bot_console 本地操作员；
        2. **本机平台**：WebUI 内置聊天室里 platform 是 ``internal``（不是 ``bot_console``），
           宿主的 ``is_local_operator`` 不认它。但在启动器里跟麦麦说话的人就是主人，
           所以这里按配置的「本机平台」集合再判一次，默认开启。
        3. 配置里的管理员 QQ 号（真实 QQ 群/私聊）。
        """

        if is_local_operator and self.config.notify.local_operator_is_admin:
            return True
        platform_key = str(platform or "").strip().lower()
        if platform_key and self.config.notify.local_operator_is_admin:
            if platform_key in self.config.notify.local_platforms():
                return True
        user_text = str(user_id or "").strip()
        if not user_text:
            return False
        return user_text in self.config.notify.admin_user_ids()

    @Command(
        "衣橱",
        description="麦麦的衣柜：查看今日穿搭 / 衣柜 / 换一身 / 干涉 / 丢弃 / 赠送",
        pattern=r"^/(?:衣橱|wardrobe)(?:\s+.*)?$",
        timeout_ms=180000,
    )
    async def handle_wardrobe(
        self,
        stream_id: str = "",
        text: str = "",
        group_id: str = "",
        platform: str = "",
        user_id: str = "",
        is_local_operator: bool = False,
        **kwargs: Any,
    ) -> tuple[bool, str, bool]:
        assert self._ledger is not None
        if not stream_id or (kwargs.get("chat_id") and kwargs["chat_id"] != stream_id):
            return False, "当前会话不可用", 2
        admin = self._command_allowed(
            group_id=group_id, platform=platform, user_id=user_id,
            is_local_operator=bool(is_local_operator),
        )
        channel = await self._show_channel(stream_id, {"group_id": group_id,
                                                        "platform": platform, "user_id": user_id})
        audience = self._chat_mode(channel)
        args = _split_args(text)

        # text 是整条消息（如 "/衣橱 衣柜"），第一个 token 是命令本身，要剥掉。
        # 兼容几种形态："/衣橱"、"衣橱"、"/wardrobe"、"！衣橱"
        if args and _strip_command_prefix(args[0]) in {"", "衣橱", "wardrobe"}:
            args = args[1:]

        # 兜底：某些适配器会把命令词单独拆出来，text 里只剩子命令
        if args and args[0].startswith(("/", "／", "!")):
            args = args[1:]

        # 无子命令 → 看今日穿搭（所有人）
        if not args:
            ok = await self._compose_today(target=stream_id, channel=channel)
            await self._flush_outbox()
            return ok, "今日穿搭" if ok else "生成失败", 2

        sub = args[0].lower()
        rest = args[1:]

        if sub in {"衣柜", "list", "ls"}:
            items = self._ledger.list_items()
            # 支持 /衣橱 衣柜 上衣  或  /衣橱 衣柜 上衣 2
            slot_key = ""
            page = 1
            if rest:
                slot_key = report.slot_by_name(rest[0])
                if not slot_key:
                    self._enqueue(
                        stream_id,
                        text="未知类目。可用："
                             + "、".join(report.slot_label(k) for k in SLOTS),
                    )
                    await self._flush_outbox()
                    return False, "未知类目", 2
                if len(rest) > 1:
                    try:
                        page = max(1, int(rest[1]))
                    except ValueError:
                        page = 1
            body = report.format_wardrobe(
                items, total_limit=int(self.config.discard.max_items),
                slot=slot_key, page=page,
                discreet=audience,
            )
            self._enqueue(stream_id, text=body)
            await self._flush_outbox()
            return True, "衣柜", 2

        if sub in {"换", "wear", "change"}:
            # 换装会改写当天穿搭并让全身单品 wear_count +1，属于写操作。
            # 配置里写明「真实 QQ 群里只有管理员能换装」，所以这里必须
            # 与后面的管理命令用同一套判定；普通群员只能 /衣橱 看当天。
            if not admin:
                self._enqueue(stream_id, text="🔒 换装需要管理员权限。想看今天穿什么，直接发 /衣橱 就好。")
                await self._flush_outbox()
                return False, "无权限", 2
            instruction = " ".join(rest).strip()
            ok = await self._compose_today(
                target=stream_id, channel=channel, force_new=True,
                instruction=instruction, decided_by="admin",
            )
            await self._flush_outbox()
            return ok, "换装", 2

        # 以下为管理员操作
        if not admin:
            self._enqueue(stream_id, text="🔒 这个操作需要管理员权限。")
            await self._flush_outbox()
            return False, "无权限", 2

        if sub in {"干涉", "override"}:
            instruction = " ".join(rest).strip()
            if not instruction:
                self._enqueue(stream_id, text="📝 用法：/衣橱 干涉 这周都穿深色")
                await self._flush_outbox()
                return False, "缺少要求", 2
            # 命令侧已经过管理员鉴权，所以这条干涉是**硬约束**：
            # 生成时会做强制校验，模型不能无视。
            self._ledger.add_override(instruction=instruction,
                                      created_by=str(user_id or "admin"),
                                      days=0, strict=True)
            # 当天已有穿搭时作废它，否则用户发 /衣橱 看到的还是旧衣服，
            # 会以为干涉没生效。
            cleared = self._ledger.clear_outfit()
            tail = ("今天那身已作废，发 /衣橱 会按新要求重搭。"
                    if cleared else "下次 /衣橱 会按新要求搭。")
            receipt = (f"📝 已记下：{instruction}。{tail}" if audience == "full"
                       else "📝 穿衣要求已保存，下次搭配时生效。")
            self._enqueue(stream_id, text=receipt)
            await self._flush_outbox()
            return True, "干涉已设置", 2

        if sub in {"解除干涉", "clear"}:
            n = self._ledger.clear_overrides()
            cleared = self._ledger.clear_outfit() if n else False
            tail = "今天那身已作废，下次 /衣橱 重新搭。" if cleared else ""
            self._enqueue(stream_id, text=f"🧹 已清除 {n} 条干涉。{tail}" if audience == "full"
                          else "🧹 已处理清除要求。")
            await self._flush_outbox()
            return True, "已清除", 2

        if sub in {"丢", "discard"}:
            key = " ".join(rest).strip()
            return await self._discard(stream_id=stream_id, key=key, admin=True, audience=audience)

        if sub in {"批准", "approve", "驳回", "reject"}:
            key = " ".join(rest).strip()
            approve = sub in {"批准", "approve"}
            names = []
            for row in self._visible_pending(audience):
                if key and row["item_id"] != key:
                    continue
                if self._ledger.pop_pending(row["item_id"]):
                    if not approve or self._ledger.delete_item(row["item_id"]):
                        names.append(row["item_name"])
            receipt = ("已批准" if approve else "已驳回") if names else "没有对应的待批准请求"
            self._enqueue(stream_id, text=receipt + ("：" + "、".join(names) if names else "。"))
            await self._flush_outbox()
            return bool(names), receipt, 2

        if sub in {"待批", "pending"}:
            self._enqueue(stream_id, text=report.format_pending(self._visible_pending(audience)))
            await self._flush_outbox()
            return True, "待批准列表", 2

        if sub in {"送", "gift"}:
            desc = " ".join(rest).strip()
            if not desc:
                self._enqueue(stream_id, text="🎁 用法：/衣橱 送 樱粉色针织开衫")
                await self._flush_outbox()
                return False, "缺少描述", 2
            # 礼物按内容推断槽位，而不是一律塞进「配饰」——
            # 「送一条裙子」应该是下装/全身装，不是配饰。
            gift_slot = _guess_gift_slot(desc)
            item_id = _item_id(gift_slot, desc)
            existed = self._ledger.get_item(item_id) is not None
            self._ledger.upsert_item(
                item_id=item_id, name=desc, slot=gift_slot,
                color="", source="given", is_discreet=visibility.is_sensitive_item(
                    gift_slot, {"name": desc, "source": "given"}),
                # 收下礼物本身**不算穿过**：新建时记 0 次
                initial_wear=0 if not existed else None,
            )
            label = SLOTS.get(gift_slot, (gift_slot,))[0]
            tail = "（之前就有这件，次数不变）" if existed else "（还没穿过，穿一次才会计数）"
            self._enqueue(stream_id, text=f"🎁 收下了：{desc}（{label}），已经挂进衣柜{tail}。"
                          if audience == "full" else "🎁 礼物已收下。")
            await self._flush_outbox()
            return True, "已赠送", 2

        self._enqueue(stream_id, text=(
            "可用子命令：\n"
            "/衣橱                看今日穿搭\n"
            "/衣橱 衣柜           看衣柜\n"
            "/衣橱 换 [要求]      换一身\n"
            "/衣橱 干涉 <要求>    管理员：设置持续要求\n"
            "/衣橱 解除干涉       管理员：清除要求\n"
            "/衣橱 丢 <名字>      丢弃单品\n"
            "/衣橱 待批 / 批准 / 驳回  管理员：处理待批准丢弃\n"
            "/衣橱 送 <描述>      管理员：送一件"
        ))
        await self._flush_outbox()
        return False, "未知子命令", 2

    def _visible_pending(self, audience: str) -> list[dict[str, str]]:
        assert self._ledger is not None
        rows = []
        for pending in self._ledger.list_pending():
            item = self._ledger.get_item(pending["item_id"])
            if item is None or (audience != "full" and visibility.is_sensitive_item(item.slot, item)):
                continue
            label = item.name if audience == "full" else visibility.safe_item_fields(item.slot, item)["name"]
            rows.append({"item_id": item.id, "item_name": label})
        return rows

    async def _discard(self, *, stream_id: str, key: str, admin: bool,
                       audience: str) -> tuple[bool, str, int]:
        """丢弃一件。按配置决定是直接丢还是等批准。"""

        assert self._ledger is not None
        if not key:
            self._enqueue(stream_id, text="🗑 用法：/衣橱 丢 <衣服名字或编号>")
            await self._flush_outbox()
            return False, "缺少目标", 2

        item = self._find_item(key, audience)
        if item is None:
            self._enqueue(stream_id, text="🔍 衣柜里找不到对应的可见单品。")
            await self._flush_outbox()
            return False, "未找到", 2

        mode = self.config.discard.mode
        label = item.name if audience == "full" else visibility.safe_item_fields(item.slot, item)["name"]
        if item.signature and self.config.discard.protect_signature:
            self._enqueue(stream_id, text=f"⭐ 「{label}」是标志性单品，不能丢。")
            await self._flush_outbox()
            return False, "受保护", 2
        if item.source == "given" and self.config.discard.protect_given and not admin:
            self._enqueue(stream_id, text=f"🎁 「{label}」是主人送的，要管理员同意才能丢。")
            await self._flush_outbox()
            return False, "受保护", 2

        if mode == "protected" and not admin:
            self._enqueue(stream_id, text="🔒 当前设置不允许丢弃衣服。")
            await self._flush_outbox()
            return False, "禁止丢弃", 2

        if mode == "admin" and not admin:
            self._ledger.add_pending_discard(item_id=item.id, item_name=item.name,
                                             requested_by="mai")
            self._enqueue(stream_id, text=(
                f"「{label}」好像很久没穿了，想丢掉。\n"
                f"等主人点头（/衣橱 批准 {item.id}）"
            ))
            await self._flush_outbox()
            return True, "待批准", 2

        self._ledger.delete_item(item.id)
        self._enqueue(stream_id, text=f"🗑 已丢掉「{label}」。")
        await self._flush_outbox()
        return True, "已丢弃", 2

    def _find_item(self, key: str, audience: str) -> Item | None:
        assert self._ledger is not None
        text = key.strip()
        choices = []
        for item in self._ledger.list_items():
            if audience != "full" and visibility.is_sensitive_item(item.slot, item):
                continue
            if text == item.id:
                return item
            label = item.name if audience == "full" else visibility.safe_item_fields(item.slot, item)["name"]
            choices.append((item, label))
        exact = [item for item, label in choices if text == label]
        matches = exact or [item for item, label in choices if text in label]
        return matches[0] if len(matches) == 1 else None

    # ────────── LLM 工具 ──────────

    async def _show_channel(self, stream_id: str, context: dict[str, Any]) -> visibility.Channel:
        if not stream_id or (context.get("chat_id") and context["chat_id"] != stream_id):
            return "unknown"
        if str(context.get("group_id") or "").strip():
            return "group"
        user_id = str(context.get("user_id") or "").strip()
        platform = str(context.get("platform") or "").strip()
        if user_id and platform:
            try:
                private = await self.ctx.chat.get_stream_by_user_id(user_id, platform)
            except Exception:
                private = None
            if (isinstance(private, dict) and private.get("stream_id") == stream_id
                    and private.get("is_group_session") is False):
                return "private"
        return "unknown"

    @Tool(
        "wardrobe_today",
        description=(
            "查看你这个角色自己今天已经穿着的搭配。结合你当前的人设昵称、别称、发言对象和对话上下文"
            "判断对方是否在问你本人：私聊可以省略称呼，群里接着上文说“那给我看看”也可能是在问你。"
            "对方希望看图或你判断适合晒图时选 show_card=true；只问文字、明确不发图时选 false。"
            "只谈别人或自己的衣服、单纯夸赞、转述或没有请你展示时无需调用；指向不明先澄清。"
            "只查看当前穿搭，不会换装。"
        ),
        parameters=[
            ToolParameterInfo(name="show_card", param_type=ToolParamType.BOOLEAN,
                              description="当前对话适合直接发穿搭图时为 true，只需文字时为 false。",
                              required=False, default=True),
        ],
    )
    async def tool_today(self, show_card: bool = True, **kwargs: Any) -> dict[str, Any]:
        target = str(kwargs.get("stream_id") or "").strip()
        chat_id = str(kwargs.get("chat_id") or "").strip()
        if not target or (chat_id and chat_id != target) or not self.config.plugin.enabled:
            return {"success": False, "error": "衣橱未启用或当前会话不可用。"}
        channel = await self._show_channel(target, kwargs)
        try:
            data = await self._today_outfit(channel=channel, allow_generate=self.config.plugin.auto_daily)
        except Exception as exc:
            self.ctx.logger.warning("读取今日穿搭失败：%s", type(exc).__name__)
            data = {}
        view = data.get("view")
        if view is None or not (view.slots or view.discreet_count):
            return {"success": False, "error": "今天暂时没有可展示的穿搭，请如实告知。"}
        weather = data["weather"]
        summary = report.format_outfit(view, weather_text=weather.as_text())
        if show_card is True and self.config.display.show_card:
            settings = self._privacy_settings()
            try:
                image = await self._today_card(view, weather)
                if settings != self._privacy_settings():
                    return {"success": False, "error": "展示设置已更新，请重新查看。"}
                if image:
                    receipt = await self.ctx.send.image(
                        image, target, return_details=True, storage_message=False,
                        processed_plain_text="",
                    )
                    if receipt is True or isinstance(receipt, dict) and receipt.get("sent") is True:
                        return {"success": True, "content": "穿搭图已发到当前会话。",
                                "stop_after_execution": True}
            except Exception as exc:
                self.ctx.logger.warning("穿搭图未确认送达：%s", type(exc).__name__)
            if settings != self._privacy_settings():
                return {"success": False, "error": "展示设置已更新，请重新查看。"}
            summary = "图片未确认送达，请用下面的穿搭文字回答。\n" + summary
        # 文字交给当前对话的模型回复；插件自己不再发一份。
        return {"success": True, "content": summary}

    @Tool(
        "wardrobe_wear",
        description=(
            "给自己换一身今天的穿搭并记录下来。当有人要求「换一身」「换件衣服」「重新搭配」，"
            "或你自己想换时调用。可选 instruction 写上对方的要求，例如「正式一点」「穿粉色」。"
        ),
        parameters=[
            ToolParameterInfo(
                name="instruction",
                param_type=ToolParamType.STRING,
                description="换装要求，例如「正式一点」「穿深色」；没有就留空",
                required=False,
                default="",
            ),
        ],
    )
    async def tool_wear(self, instruction: str = "", **kwargs: Any) -> dict[str, Any]:
        stream_id = str(kwargs.get("stream_id") or "").strip()
        group_id = str(kwargs.get("group_id") or "").strip()
        user_id = str(kwargs.get("user_id") or "").strip()
        if not stream_id or (kwargs.get("chat_id") and kwargs["chat_id"] != stream_id):
            return {"success": False, "content": "当前会话不可用。"}
        channel = await self._show_channel(stream_id, kwargs)
        # 写操作需要权限：群白名单或私聊白名单；本地操作员放行
        if not self._ai_write_allowed(group_id=group_id, user_id=user_id,
                                    platform=str(kwargs.get("platform") or ""),
                                    is_local_operator=bool(kwargs.get("is_local_operator"))):
            return {"success": False, "content": "换装需要管理员权限，当前用户不在白名单里。"}
        ok = await self._compose_today(
            target=stream_id, channel=channel, force_new=True,
            instruction=str(instruction or "").strip(), decided_by="ai",
        )
        if not ok:
            return {"success": False, "content": "这次没能换成功，请告诉对方稍后再试。"}
        await self._flush_outbox()
        return {"success": True, "content": "已经换好了，卡片已发出。", "stop_after_execution": True}

    @Tool(
        "wardrobe_list",
        description=(
            "列出麦麦衣柜里的衣服（按分类分组，带穿着次数）。"
            "当有人问「你有哪些衣服」「给我看看衣柜」时调用。"
        ),
        parameters=[],
    )
    async def tool_list(self, **kwargs: Any) -> dict[str, Any]:
        assert self._ledger is not None
        items = self._ledger.list_items()
        stream_id = str(kwargs.get("stream_id") or "").strip()
        channel = await self._show_channel(stream_id, kwargs)
        return {"success": True,
                "content": report.format_wardrobe(
                    items, total_limit=int(self.config.discard.max_items),
                    discreet=self._chat_mode(channel),
                )}

    @Tool(
        "wardrobe_discard",
        description=(
            "丢掉衣柜里的一件衣服。当有人要求「这件扔了吧」「把那条裙子丢掉」时调用；"
            "你也可以因为某件很久没穿而提出丢弃。是否需要管理员批准由插件配置决定。"
        ),
        parameters=[
            ToolParameterInfo(
                name="target",
                param_type=ToolParamType.STRING,
                description="要丢掉的衣服名字或编号",
                required=True,
            ),
        ],
    )
    async def tool_discard(self, target: str = "", **kwargs: Any) -> dict[str, Any]:
        stream_id = str(kwargs.get("stream_id") or "").strip()
        if not stream_id or (kwargs.get("chat_id") and kwargs["chat_id"] != stream_id):
            return {"success": False, "content": "当前会话不可用。"}
        channel = await self._show_channel(stream_id, kwargs)
        group_id = str(kwargs.get("group_id") or "").strip()
        user_id = str(kwargs.get("user_id") or "").strip()
        admin = self._ai_write_allowed(group_id=group_id, user_id=user_id,
                                     platform=str(kwargs.get("platform") or ""),
                                     is_local_operator=bool(kwargs.get("is_local_operator")))
        ok, reason, _priority = await self._discard(
            stream_id=stream_id, key=str(target or "").strip(), admin=admin, audience=self._chat_mode(channel),
        )
        return {"success": ok, "content": reason}

    # ────────── WebUI 页面数据接口（只读）──────────
    #
    # 这三个 API 只服务启动器里的自定义页面（webui.json 的 queries 绑定）。
    # public=False 表示不对外暴露给其它插件/模型；页面是本机渠道，
    # 但贴身层是否展示仍由配置的 discreet_display 决定，不新开出口。

    def _webui_mode(self) -> str:
        return webui_data.operator_mode(str(self.config.display.discreet_display))

    def _webui_pending(self, mode: str) -> list[dict[str, Any]]:
        assert self._ledger is not None
        rows = self._ledger.desk_pending(())
        if not rows or mode == "full":
            return rows
        return webui_data.pending_items(self._ledger.list_items(), rows, mode)

    def _webui_failure(self, exc: Exception) -> dict[str, Any]:
        feedback = {
            "要求须为 1 至 500 个字", "规则参数有误", "请输入有效的本地截止时间",
            "请使用本地截止时间", "请选择一条申请并指定批准或驳回",
            "要求已变更或已失效，请刷新后再操作", "请选择要删除的要求",
            "截止时间须晚于当前时间", "申请不可用或已处理", "这件单品已锁定，请先解锁",
        }
        if isinstance(exc, ValueError) and str(exc) in feedback:
            return {"success": False, "error": str(exc)}
        self.ctx.logger.warning("衣橱页面请求失败：%s", type(exc).__name__)
        return {"success": False, "error": "衣橱请求未完成，请刷新后重试"}

    @API(name="webui_overview", description="衣橱总览：分类统计、穿着排行与今日穿搭", version="1", public=False)
    async def webui_overview(self, limit: int = 20, **kwargs: Any) -> dict[str, Any]:
        """衣柜总览数据。异常一律返回 success=False，绝不把堆栈抛给页面。"""

        del kwargs
        assert self._ledger is not None
        try:
            mode = self._webui_mode()
            top_limit = webui_data.clamp_int(limit, default=20, low=5, high=60)
            today_raw = self._ledger.get_outfit()
            today_payload = dict(today_raw.payload) if today_raw is not None else None
            weather_text = str(today_raw.weather) if today_raw is not None else ""
            data = webui_data.build_overview(
                self._ledger.list_items(),
                top_limit=top_limit,
                max_items=int(self.config.discard.max_items),
                pending=self._ledger.desk_pending(()),
                overrides=self._ledger.active_overrides() if mode == "full" else [],
                today_payload=today_payload,
                today_weather=weather_text,
                mode=mode,
            )
            return {"success": True, "data": data}
        except Exception as exc:  # noqa: BLE001 - 页面数据失败不该影响插件运行
            return self._webui_failure(exc)

    @API(name="webui_outfit", description="单日穿搭快照", version="1", public=False)
    async def webui_outfit(self, day: str = "", **kwargs: Any) -> dict[str, Any]:
        """指定日期的穿搭；不传 day 就是今天。"""

        del kwargs
        assert self._ledger is not None
        try:
            target = webui_data.normalize_day(day)
            row = self._ledger.get_outfit(target)
            data = webui_data.build_outfit(
                target,
                dict(row.payload) if row is not None else None,
                weather=str(row.weather) if row is not None else "",
                decided_by=str(row.decided_by) if row is not None else "",
                mode=self._webui_mode(),
            )
            return {"success": True, "data": data}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    # ────────── 对外联动接口（其他插件可调用）──────────

    @API(name="get_today_outfit",
         description="只读今日公开穿搭，供其他插件（如生图）参考",
         version="1", public=True)
    async def get_today_outfit(self, **kwargs: Any) -> dict[str, Any]:
        """v1 只返回从公开衣物构造的视图，固定使用最严格的展示档位。

        受配置「插件联动 → 允许他插件读取今日穿搭」控制。
        用户关闭时返回 ``available: false``，与「今天没有穿搭」同样处理，
        调用方无需区分。
        """

        try:
            link_cfg = getattr(self.config, "linkage", None)
            if link_cfg is not None and not bool(getattr(link_cfg, "share_outfit", False)):
                # 用户没开这个开关：对外一律当作无数据
                return visibility.public_outfit_result()
            row = self._ledger.get_outfit() if self._ledger is not None else None
            return visibility.public_outfit_result(row)
        except Exception:  # 宿主或旧数据异常使用与无可见记录相同的结果
            return visibility.public_outfit_result()

    @API(name="webui_history", description="最近若干天的穿搭记录", version="1", public=False)
    async def webui_history(self, days: int = 14, **kwargs: Any) -> dict[str, Any]:
        """按天回看历史穿搭。"""

        del kwargs
        assert self._ledger is not None
        try:
            span = webui_data.clamp_int(days, default=14, low=3, high=90)
            dates = webui_data.day_range(span)
            data = webui_data.build_history(
                self._ledger.recent_outfits(limit=span, since=dates[-1], through=dates[0]),
                days=span,
                mode=self._webui_mode(),
            )
            return {"success": True, "data": data}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    # ────────── 衣橱管理页 ──────────

    @API(name="webui_manage", description="衣橱管理：搜索、筛选、分页", version="1", public=False)
    async def webui_manage(
        self,
        q: str = "",
        slot: str = "",
        color: str = "",
        favorite: bool = False,
        archived: bool = False,
        page: int = 1,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """管理页列表。写操作不在这里，见下面几个 action。"""

        del kwargs
        assert self._ledger is not None
        try:
            mode = self._webui_mode()
            items = (self._ledger.list_items() if not archived
                     else [*self._ledger.list_items(), *self._ledger.list_archived()])
            data = webui_manage.build_manage(
                items,
                query=str(q or ""),
                slot=str(slot or ""),
                color=str(color or ""),
                only_favorite=bool(favorite),
                include_archived=bool(archived),
                page=int(page or 1),
                mode=mode,
                pending=[],
                overrides=[],
            )
            return {"success": True, "data": data}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    def _webui_visible_item(self, item_id: str) -> Item | None:
        assert self._ledger is not None
        key = str(item_id or "")
        mode = self._webui_mode()
        item = self._ledger.get_item(key)
        if mode != "full" and item is None and key.startswith("web_"):
            for candidate in [*self._ledger.list_items(), *self._ledger.list_archived()]:
                if webui_data.visible_id(str(candidate.id), mode) == key:
                    item = candidate
                    break
        if mode != "full" and item and visibility.is_sensitive_item(item.slot, item):
            return None
        return item

    @API(name="webui_item", description="单品详情，含被哪些搭配使用", version="1", public=False)
    async def webui_item(self, id: str = "", **kwargs: Any) -> dict[str, Any]:
        """单件详情。``id`` 是稳定单品 ID。"""

        del kwargs
        assert self._ledger is not None
        try:
            item = self._webui_visible_item(id)
            if item is None:
                return {"success": False, "error": "没有这件单品"}
            mode = self._webui_mode()
            usages = self._ledger.outfits_using(
                str(item.name), slot=item.slot, item_id=item.id,
                allow_entry=None if mode == "full" else lambda slot, entry: not visibility.is_sensitive_item(slot, entry),
            )
            data = webui_manage.build_item_detail(item, usages=usages, mode=mode)
            return {"success": True, "data": data}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    @API(name="webui_home", description="管理首页的一行提示", version="1", public=False)
    async def webui_home(self, **kwargs: Any) -> dict[str, Any]:
        """首页提示：有待办报待办，没有报衣柜概况。"""

        del kwargs
        assert self._ledger is not None
        try:
            mode = self._webui_mode()
            items = self._ledger.list_items()
            shown = [it for it in items
                     if mode == "full" or not visibility.is_sensitive_item(it.slot, it)]
            favorites = sum(1 for it in shown if bool(getattr(it, "signature", 0)))
            top = webui_data.build_overview(
                items, top_limit=5,
                max_items=int(self.config.discard.max_items),
                mode=mode,
            )["top"]
            data = webui_manage.build_home(
                total=len(shown),
                archived=sum(1 for it in self._ledger.list_archived() if mode == "full" or not visibility.is_sensitive_item(it.slot, it)),
                favorites=favorites,
                pending_count=len(self._webui_pending(mode)),
                override_count=len(self._ledger.active_override_rows()) if mode == "full" else 0,
                top=top,
            )
            return {"success": True, "data": data}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    # ────────── 管理动作（写操作，必须管理员）──────────

    def _webui_admin(self) -> bool:
        """WebUI 里点按钮的人是不是管理员。

        宿主没把 is_local_operator 传进 API，但 WebUI 本身就是本机渠道：
        能打开这个页面的人已经过了宿主登录。所以这里返回 True，
        真正的写保护靠 ``webui.json`` 里 action 的声明 + 宿主会话。
        """

        return True

    @API(name="webui_set_favorite", description="收藏/取消收藏一件单品", version="1", public=False)
    async def webui_set_favorite(self, id: str = "", value: bool = True,
                                 **kwargs: Any) -> dict[str, Any]:
        """收藏 = 「喜欢，下次好找」。与锁定是两件事。"""

        del kwargs
        assert self._ledger is not None
        try:
            item = self._webui_visible_item(id)
            if item is None:
                return {"success": False, "error": "没有这件单品"}
            self._ledger.mark_signature(str(item.id), bool(value))
            return {"success": True, "data": {"id": webui_data.visible_id(str(item.id), self._webui_mode()), "favorite": bool(value),
                                              "message": ("已收藏" if value else "已取消收藏")}}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    @API(name="webui_set_locked", description="锁定/解锁一件单品", version="1", public=False)
    async def webui_set_locked(self, id: str = "", value: bool = True,
                               **kwargs: Any) -> dict[str, Any]:
        """锁定 = 「保留，别丢」。锁定品不能归档。"""

        del kwargs
        assert self._ledger is not None
        try:
            item = self._webui_visible_item(id)
            if item is None:
                return {"success": False, "error": "没有这件单品"}
            # 锁定沿用 signature 的另一层语义：这里用 meta 记一份锁定集合，
            # 避免和「收藏」抢同一个字段。
            locked = set(self._locked_ids())
            if value:
                locked.add(str(item.id))
            else:
                locked.discard(str(item.id))
            self._ledger.set_meta("locked_ids", ",".join(sorted(locked)))
            return {"success": True, "data": {"id": webui_data.visible_id(str(item.id), self._webui_mode()), "locked": bool(value),
                                              "message": "已锁定" if value else "已解锁"}}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    def _locked_ids(self) -> list[str]:
        """当前被锁定的单品 ID。存在 meta 表，不占 items 字段。"""

        if self._ledger is None:
            return []
        raw = self._ledger.get_meta("locked_ids") or ""
        return [x for x in str(raw).split(",") if x]

    @API(name="webui_toggle_archive", description="归档或恢复一件单品", version="1", public=False)
    async def webui_toggle_archive(self, id: str = "", archived: bool = True,
                                   **kwargs: Any) -> dict[str, Any]:
        """归档 = 移出日常衣柜但可恢复。锁定品不允许归档。"""

        del kwargs
        assert self._ledger is not None
        try:
            item = self._webui_visible_item(id)
            if item is None:
                return {"success": False, "error": "没有这件单品"}
            if archived and str(item.id) in self._locked_ids():
                return {"success": False, "error": "这件已锁定，先解锁才能归档"}
            ok = self._ledger.set_archived(str(item.id), bool(archived))
            if not ok:
                return {"success": False, "error": "操作未生效"}
            return {"success": True, "data": {
                "id": webui_data.visible_id(str(item.id), self._webui_mode()), "archived": bool(archived),
                "message": "已归档（可恢复）" if archived else "已恢复到衣柜",
            }}
        except Exception as exc:  # noqa: BLE001
            return self._webui_failure(exc)

    @API(name="webui_rules", description="查看穿衣要求和丢弃申请", version="1", public=False)
    async def webui_rules(self, **kwargs: Any) -> dict[str, Any]:
        if not self._webui_admin():
            return {"success": False, "error": "需要管理权限"}
        assert self._ledger is not None
        try:
            mode = self._webui_mode()
            return {"success": True, "data": {
                "rules_visible": mode == "full",
                "rules": self._ledger.desk_rules() if mode == "full" else [],
                "pending": self._webui_pending(mode),
            }}
        except Exception as exc:
            return self._webui_failure(exc)

    @API(name="webui_save_rule", description="新增或保存穿衣要求", version="1", public=False)
    async def webui_save_rule(self, instruction: str = "", strict: bool = True, id: int = 0,
                              expires_at: str = "", expected: str = "", **kwargs: Any) -> dict[str, Any]:
        assert self._ledger is not None
        try:
            async with self._lock:
                if not self._webui_admin() or self._webui_mode() != "full":
                    return {"success": False, "error": "当前无法管理穿衣要求"}
                text = str(instruction or "").strip()
                if not text or len(text) > 500:
                    raise ValueError("要求须为 1 至 500 个字")
                if not isinstance(id, int) or id < 0 or not isinstance(strict, bool):
                    raise ValueError("规则参数有误")
                until = str(expires_at or "").strip()
                if until:
                    try:
                        moment = datetime.fromisoformat(until)
                    except ValueError:
                        raise ValueError("请输入有效的本地截止时间") from None
                    if moment.tzinfo is not None:
                        raise ValueError("请使用本地截止时间")
                    until = moment.isoformat(timespec="seconds")
                self._ledger.change_rule(id, expected, (text, strict, until or None))
            return {"success": True, "data": {"message": "穿衣要求已保存"}}
        except Exception as exc:
            return self._webui_failure(exc)

    @API(name="webui_delete_rule", description="删除单条穿衣要求", version="1", public=False)
    async def webui_delete_rule(self, id: int = 0, expected: str = "", **kwargs: Any) -> dict[str, Any]:
        assert self._ledger is not None
        try:
            async with self._lock:
                if not self._webui_admin() or self._webui_mode() != "full":
                    return {"success": False, "error": "当前无法管理穿衣要求"}
                self._ledger.change_rule(id, expected, None)
            return {"success": True, "data": {"message": "要求已删除"}}
        except Exception as exc:
            return self._webui_failure(exc)
    @API(name="webui_resolve_pending", description="批准或驳回一条待处理申请", version="1", public=False)
    async def webui_resolve_pending(self, request_id: int = 0, action: str = "",
                                    **kwargs: Any) -> dict[str, Any]:
        """逐件处理待办。

        必须携带**单条申请 ID**：不接受「处理全部」这种省略目标的调用。
        ``action`` 只接受 ``approve`` / ``reject``。
        """

        del kwargs
        assert self._ledger is not None
        if not self._webui_admin():
            return {"success": False, "error": "需要管理权限"}
        try:
            rid = int(request_id or 0)
            if rid <= 0 or action not in {"approve", "reject"}:
                raise ValueError("请选择一条申请并指定批准或驳回")
            mode = self._webui_mode()
            item = self._ledger.decide_pending(
                rid, action == "approve", (),
                allow_item=None if mode == "full" else lambda slot, it: not visibility.is_sensitive_item(slot, it),
            )
            msg = "已批准，单品已归档，可在衣柜恢复" if action == "approve" else "已驳回，单品保留在衣柜"
            return {"success": True, "data": {"request_id": rid, "action": action, "message": msg, **(item if mode == "full" else {})}}
        except Exception as exc:
            return self._webui_failure(exc)


    # ────────── 工具权限 ──────────

    def _write_allowed(self, *, group_id: str, user_id: str,
                           platform: str = "", is_local_operator: bool = False) -> bool:
        """写操作权限（命令侧用）。与命令共用同一套判定。"""

        del group_id  # 群聊里也按发言人判断，不按群号
        return self._command_allowed(
            group_id="", platform=platform, user_id=user_id,
            is_local_operator=is_local_operator,
        )

    def _ai_write_allowed(self, *, group_id: str, user_id: str,
                                platform: str = "", is_local_operator: bool = False) -> bool:
        """**麦麦自己决定换装时**的权限。

        与命令侧的区别（这是用户明确要求的分工）：

        - **管理员说话 = 命令**。他说换就一定要换，不容许她自作主张拒绝。
        - **其他人说话 = 建议**。她可以采纳，也可以觉得没道理就不换。

        但工具调用是模型自己发起的，插件无法区分「模型因为管理员要求而调用」
        和「模型自己兴起调用」。所以这里的策略是：

        1. 本机平台 / 私聊 → 放行（命令侧已保证只有管理员能真正下命令）；
        2. 群聊 → 只有 ``ai_autonomy == "admin_only"`` 时才按 QQ 号拦。

        真正要保证「管理员说换就必须换」，靠的是**命令路径**
        （``/衣橱 换`` 走 ``_write_allowed``），那条路严格鉴权且无条件执行。
        工具路径只是她自发的行为，不该因为提问的人身份不够就被硬性禁掉——
        她本来就是有自己想法的人。
        """

        platform_key = str(platform or "").strip().lower()
        if is_local_operator or (platform_key and platform_key in self.config.notify.local_platforms()):
            return True

        # 私聊：对方就是正在和她说话的人，允许她自主决定
        if not str(group_id or "").strip():
            return True

        # 群聊：默认允许她自主判断；要严格管束时切 admin_only
        if str(getattr(self.config.generation, "ai_autonomy", "free")) == "free":
            return True

        user_text = str(user_id or "").strip()
        return bool(user_text) and user_text in self.config.notify.admin_user_ids()


# ────────── 辅助 ──────────

def _build_weather(config: Any, source: "WeatherSource") -> "Weather":
    """按配置构造当前天气。

    优先级：
    1. **虚构模式**：不联网，用手写的描述与季节；
    2. 否则走 WeatherSource 查 Open-Meteo。
    """

    weather_cfg = config.weather if config is not None else None
    mode = str(getattr(weather_cfg, "location_mode", "real") or "real")

    if mode == "virtual":
        place = str(getattr(weather_cfg, "virtual_place", "") or "").strip()
        desc = str(getattr(weather_cfg, "virtual_weather", "") or "").strip()
        season = str(getattr(weather_cfg, "virtual_season", "") or "").strip()
        if season in ("", "auto"):
            season = source.geo.season_of() if hasattr(source.geo, "season_of") else "四季"
        return Weather(
            city=place or "虚构地点",
            place=place,
            available=True,
            virtual=True,
            virtual_text=desc or "天候未定",
            season=season,
            timezone=source.geo.timezone,
            latitude=source.geo.latitude,
        )

    if weather_cfg is not None and not bool(getattr(weather_cfg, "enabled", True)):
        base = source.get() if source is not None else Weather()
        return Weather(season=base.season, available=False, note="未启用天气",
                       timezone=base.timezone, latitude=base.latitude)

    return source.get() if source is not None else Weather()


# 送礼时按名称推断槽位的关键词表（按顺序匹配，先命中先用）
_GIFT_SLOT_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("内裤", "底裤", "三角裤", "安全裤"), "panties"),
    (("文胸", "胸罩", "胸衣", "内衣", "乳贴"), "bra"),
    (("打底衫", "打底背心", "衬裙", "贴身打底"), "base"),
    (("私密穿戴", "贴身私物"), "intimate"),
    (("假发", "刘海", "发套"), "wig"),
    (("眼镜", "墨镜", "太阳镜", "镜框"), "eyewear"),
    (("连衣裙", "连身裙", "长裙", "汉服", "旗袍", "睡裙", "泳衣"), "onepiece"),
    (("套装", "西服套装", "运动服"), "set"),
    (("外套", "大衣", "风衣", "夹克", "开衫", "马甲", "羽绒", "披肩"), "outer"),
    (("上衣", "衬衫", "t恤", "卫衣", "毛衣", "针织衫", "背心", "罩衫"), "top"),
    (("下装", "裤", "半裙", "短裙", "百褶裙", "a字裙"), "bottom"),
    (("袜子", "丝袜", "长袜", "短袜"), "socks"),
    (("鞋", "靴", "单鞋", "凉鞋", "拖鞋"), "shoes"),
    (("香水",), "perfume"),
    (("口红", "唇釉", "眼影", "腮红", "粉底", "散粉"), "cosmetics"),
    (("项链", "耳环", "耳钉", "戒指", "手链", "手镯", "胸针", "项圈"), "jewelry"),
    (("帽", "围巾", "丝巾", "手套", "腰带", "领带", "领结", "发饰", "发夹"), "accessory"),
    (("包", "伞", "书", "玩偶", "杯"), "prop"),
)


def _guess_gift_slot(desc: str) -> str:
    """从礼物描述里推断它该归到哪个槽位。

    推不出来时落到 ``accessory``——那是最不容易出错的兜底
    （旧版本就是一律塞配饰，这里只改进、不退化）。
    """

    text = str(desc or "")
    for words, slot in _GIFT_SLOT_HINTS:
        if any(w in text for w in words):
            return slot
    return "accessory"


def _item_id(slot: str, name: str) -> str:
    """稳定的单品 ID：槽位 + 名称的短 hash。同名同槽位视为同一件。"""

    digest = hashlib.sha1(f"{slot}|{name}".encode("utf-8")).hexdigest()[:12]
    return f"{slot[:3]}_{digest}"


def _styling_of(payload: Any) -> dict[str, str]:
    """从 outfits.payload 里取出当日妆造快照。

    兼容历史数据：老记录没有 `styling` 字段时返回空字典，不报错。
    """

    if not isinstance(payload, dict):
        return {}
    raw = payload.get("styling")
    if not isinstance(raw, dict):
        return {}
    return {
        str(k): str(v).strip() for k, v in raw.items()
        if str(v or "").strip()
    }


def _strip_command_prefix(token: str) -> str:
    """剥掉命令前缀的斜杠与首尾空白，返回纯命令词。

    "/衣橱" → "衣橱"；"衣橱" → "衣橱"；"" → ""
    """

    return str(token or "").strip().lstrip("/／!！").strip().lower()


def _split_args(text: str) -> list[str]:
    """把命令文本按空白切分。"""

    return [part for part in str(text or "").replace("　", " ").split() if part]


def create_plugin() -> MaiBotPlugin:
    return WardrobePlugin()
