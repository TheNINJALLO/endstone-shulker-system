from __future__ import annotations

import datetime
import math
import threading
from pathlib import Path
from typing import Any, Dict

from endstone.actor import Item
from endstone.command import Command, CommandSender
from endstone.event import PlayerJoinEvent, event_handler
from endstone.plugin import Plugin

from shulker_studio.blockdata import (
    BlockDataClient,
    BlockDataUnavailable,
    DeliveryPayloadError,
    build_inventory_updates,
    verify_inventory,
)
from shulker_studio.db import DatabaseManager
from shulker_studio.scanner import ContentScanner
from shulker_studio.web import create_app


class ShulkerStudio(Plugin):
    api_version = "0.11"
    depend = ["blockdata_api"]

    commands = {
        "shulkertebex": {
            "description": "Handle Tebex donations and deliveries",
            "usages": ["/shulkertebex <player> <package_name>"],
            "permissions": ["shulker_studio.tebex"],
        }
    }
    permissions = {
        "shulker_studio.tebex": {
            "description": "Allow triggering Tebex packages",
            "default": "op",
        }
    }

    _AIR_TYPES = {"air", "minecraft:air", "cave_air", "minecraft:cave_air"}
    _VALID_METHODS = {"give", "feet", "join", "schedule", "queue"}
    _BLOCK_ACTOR_ATTEMPTS = 5
    _DROP_ATTEMPTS = 5

    def on_load(self) -> None:
        self.logger.info("ShulkerStudio loading with native BlockData delivery.")
        self.save_default_config()
        self.config_data = self._load_config()

        self.db = DatabaseManager(self.data_folder / "shulker_studio.db")
        recovered = self.db.requeue_processing_deliveries()
        if recovered:
            self.logger.warning(
                f"Recovered {recovered} interrupted BlockData "
                f"deliver{'y' if recovered == 1 else 'ies'}."
            )

        self.scanner = ContentScanner(self.db)
        self.blockdata = BlockDataClient()
        self._active_deliveries: set[int] = set()
        self._delivery_contexts: dict[int, dict[str, Any]] = {}
        self._blockdata_warning_logged = False
        self._shutting_down = False

    def on_enable(self) -> None:
        self.logger.info("ShulkerStudio enabling...")
        self.register_events(self)
        self._connect_blockdata()

        import shulker_studio

        package_dir = Path(shulker_studio.__file__).parent
        dashboard_dir = package_dir / "dashboard" / "dist"
        self.app = create_app(self.db, self, dashboard_dir)
        self._start_web_server()

        try:
            self.logger.info("Retrieving custom textures and scanning content packs...")
            self.scanner.retrieve_and_update_textures(self.server_root, self.data_folder)
            self.scanner.scan_packs(self.server_root, self.server)
        except Exception as error:
            self.logger.error(f"Failed to scan content packs and textures: {error}")

        self.server.scheduler.run_task(self, self._on_tick_timer, delay=20, period=100)

        from shulker_studio.tebex_poller import TebexPoller

        self.tebex_poller = TebexPoller(self)
        self.tebex_poller.start()
        self.logger.info("ShulkerStudio enabled; helper behavior pack is no longer required.")

    def on_disable(self) -> None:
        self.logger.info("ShulkerStudio disabling...")
        self._shutting_down = True
        if hasattr(self, "tebex_poller"):
            try:
                self.tebex_poller.stop()
            except Exception as error:
                self.logger.error(f"Error stopping Tebex API poller: {error}")
        for delivery_id in tuple(self._delivery_contexts):
            context = self._delivery_contexts.get(delivery_id, {})
            if context.get("block_destroyed"):
                self._finish_delivery(
                    delivery_id,
                    "DELIVERED",
                    "Server stopped after native item creation; the filled shulker remains in-world.",
                    player_name=context.get("player_name"),
                )
                continue
            self._abort_delivery(
                delivery_id,
                "Server stopped during BlockData delivery; queued for retry.",
                retry=True,
            )
        self.logger.info("ShulkerStudio disabled.")

    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        if command.name != "shulkertebex":
            return False
        if sender != self.server.command_sender:
            sender.send_error_message("This command can only be executed by the server console.")
            return True
        if len(args) < 2:
            sender.send_message("Usage: /shulkertebex <player> <package_name>")
            return True

        from shulker_studio.tebex_rewards import process_tebex_package

        player_name, package_name = args[0], args[1]
        self.server.scheduler.run_task(
            self,
            lambda: process_tebex_package(self, player_name, package_name),
        )
        return True

    @property
    def server_root(self) -> Path:
        return self.data_folder.parent.parent

    def _load_config(self) -> Dict[str, Any]:
        return {
            "port": self.config.get("port", 9020),
            "tebexSecretKey": self.config.get("tebexSecretKey", ""),
        }

    def _start_web_server(self) -> None:
        import uvicorn

        port = self.config_data.get("port", 9020)

        def run() -> None:
            try:
                self.logger.info(f"Starting web dashboard server on port {port}...")
                uvicorn.run(self.app, host="0.0.0.0", port=port, log_level="warning")
            except Exception as error:
                self.logger.error(f"Failed to start web dashboard: {error}")

        self.api_thread = threading.Thread(target=run, daemon=True)
        self.api_thread.start()

    def get_online_player_snapshot(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        """Copy public player fields on the primary thread for worker callers."""
        if self._shutting_down:
            return []
        completed = threading.Event()
        result: list[dict[str, Any]] = []
        failure: list[Exception] = []

        def collect() -> None:
            try:
                for player in self.server.online_players:
                    result.append(
                        {
                            "name": player.name,
                            "uuid": str(player.unique_id),
                            "xuid": str(player.xuid or ""),
                            "address": str(player.address) if hasattr(player, "address") else "",
                            "isOp": player.is_op,
                        }
                    )
            except Exception as error:
                failure.append(error)
            finally:
                completed.set()

        self.server.scheduler.run_task(self, collect)
        if not completed.wait(timeout):
            raise TimeoutError("server thread did not return the online player snapshot")
        if failure:
            raise failure[0]
        return result

    def _connect_blockdata(self) -> bool:
        if self.blockdata.available:
            return True
        if self.blockdata.connect(self.server):
            self._blockdata_warning_logged = False
            self.logger.info(
                "Connected to BlockData adapter "
                f"{self.blockdata.capabilities.get('adapter', 'unknown')}."
            )
            return True
        if not self._blockdata_warning_logged:
            self.logger.error(f"Shulker delivery unavailable: {self.blockdata.error}")
            self._blockdata_warning_logged = True
        return False

    def _on_tick_timer(self) -> None:
        if self._shutting_down or not self._connect_blockdata():
            return
        try:
            for delivery in self.db.get_scheduled_deliveries():
                self._dispatch_delivery(delivery)
            for delivery in self.db.get_pending_deliveries():
                if str(delivery.get("delivery_method", "")).lower() != "join":
                    self._dispatch_delivery(delivery)
        except Exception as error:
            self.logger.error(f"Error processing queued deliveries: {error}")

    @staticmethod
    def _dimension_name(dimension: Any) -> str:
        name = str(getattr(dimension, "name", dimension) or "").lower()
        if "nether" in name:
            return "nether"
        if "end" in name:
            return "the_end"
        return "overworld"

    @staticmethod
    def _normalize_block_type(block_type: Any) -> str:
        value = str(block_type or "").strip().lower()
        if value and ":" not in value:
            value = f"minecraft:{value}"
        return value

    def _find_temporary_position(self, player: Any) -> tuple[int, int, int] | None:
        location = player.location
        base_x = math.floor(location.x)
        base_y = math.floor(location.y)
        base_z = math.floor(location.z)
        for y_offset in (3, 4, 5, 2):
            for radius in range(0, 7):
                for dx in range(-radius, radius + 1):
                    for dz in range(-radius, radius + 1):
                        if radius and max(abs(dx), abs(dz)) != radius:
                            continue
                        position = (base_x + dx, base_y + y_offset, base_z + dz)
                        block = player.dimension.get_block_at(*position)
                        if str(block.type).lower() in self._AIR_TYPES:
                            return position
        return None

    def _dispatch_delivery(self, delivery: Dict[str, Any], *, from_join: bool = False) -> None:
        try:
            delivery_id = int(delivery["id"])
        except (KeyError, TypeError, ValueError):
            self.logger.error(f"Refused delivery without a valid numeric id: {delivery!r}")
            return
        if delivery_id in self._active_deliveries or self._shutting_down:
            return

        method = str(delivery.get("delivery_method") or "Give").lower()
        if method not in self._VALID_METHODS:
            self._finish_delivery(delivery_id, "FAILED", f"Unknown delivery method: {method}")
            return
        if method == "join" and not from_join:
            return

        player_name = str(delivery.get("player_name") or "")
        player = self.server.get_player(player_name)
        if player is None:
            self.db.update_delivery_status(
                delivery_id,
                "PENDING",
                "Player is offline; delivery remains queued.",
            )
            return
        if not self._connect_blockdata():
            self.db.update_delivery_status(delivery_id, "PENDING", self.blockdata.error)
            return

        try:
            updates = build_inventory_updates(delivery.get("slots_data") or [])
            shulker_type = self._normalize_block_type(delivery.get("shulker_type"))
            if "shulker_box" not in shulker_type:
                raise DeliveryPayloadError(
                    f"delivery block {shulker_type!r} is not a shulker box"
                )
            position = self._find_temporary_position(player)
            if position is None:
                raise DeliveryPayloadError("no safe air block was available near the player")
        except DeliveryPayloadError as error:
            self._finish_delivery(delivery_id, "FAILED", str(error), player_name=player_name)
            return

        if not self.db.claim_delivery(delivery_id):
            return

        context = {
            "id": delivery_id,
            "player_name": player.name,
            "method": method,
            "shulker_type": shulker_type,
            "dimension": player.dimension,
            "dimension_name": self._dimension_name(player.dimension),
            "position": position,
            "updates": updates,
            "actor_attempt": 0,
            "drop_attempt": 0,
        }
        self._active_deliveries.add(delivery_id)
        self._delivery_contexts[delivery_id] = context

        try:
            block = player.dimension.get_block_at(*position)
            if str(block.type).lower() not in self._AIR_TYPES:
                raise RuntimeError("temporary delivery position became occupied")
            block.set_type(shulker_type, apply_physics=False)
            self.server.scheduler.run_task(
                self,
                lambda job_id=delivery_id: self._populate_delivery(job_id),
                delay=1,
            )
        except Exception as error:
            self._abort_delivery(delivery_id, f"Could not place temporary shulker: {error}")

    def _populate_delivery(self, delivery_id: int) -> None:
        context = self._delivery_contexts.get(delivery_id)
        if context is None or self._shutting_down:
            return
        try:
            snapshot = self.blockdata.capture(
                self.server,
                context["dimension_name"],
                context["position"],
            )
            if not self.blockdata.is_shulker_container(snapshot):
                context["actor_attempt"] += 1
                if context["actor_attempt"] < self._BLOCK_ACTOR_ATTEMPTS:
                    self.server.scheduler.run_task(
                        self,
                        lambda job_id=delivery_id: self._populate_delivery(job_id),
                        delay=1,
                    )
                    return
                raise BlockDataUnavailable(
                    "BlockData did not expose a 27-slot shulker block actor"
                )

            result = self.blockdata.apply_inventory(
                self.server,
                snapshot,
                context["updates"],
            )
            if not result.get("ok"):
                raise BlockDataUnavailable(str(result.get("message") or result))

            verified_snapshot = self.blockdata.capture(
                self.server,
                context["dimension_name"],
                context["position"],
            )
            verified, message = verify_inventory(verified_snapshot, context["updates"])
            if not verified:
                raise BlockDataUnavailable(message)

            self.server.scheduler.run_task(
                self,
                lambda job_id=delivery_id: self._break_delivery(job_id),
                delay=1,
            )
        except Exception as error:
            self._abort_delivery(delivery_id, f"BlockData fill failed: {error}")

    def _break_delivery(self, delivery_id: int) -> None:
        context = self._delivery_contexts.get(delivery_id)
        if context is None or self._shutting_down:
            return
        try:
            snapshot = self.blockdata.capture(
                self.server,
                context["dimension_name"],
                context["position"],
            )
            verified, message = verify_inventory(snapshot, context["updates"])
            if not verified:
                raise BlockDataUnavailable(message)

            context["preexisting_actor_ids"] = self._item_actor_ids(context["dimension"])
            x, y, z = context["position"]
            command = (
                f"execute in {context['dimension_name']} run "
                f"setblock {x} {y} {z} air destroy"
            )
            if not self.server.dispatch_command(self.server.command_sender, command):
                raise RuntimeError("the server rejected the native setblock destroy command")
            context["block_destroyed"] = True
            self.server.scheduler.run_task(
                self,
                lambda job_id=delivery_id: self._collect_delivery(job_id),
                delay=1,
            )
        except Exception as error:
            self._abort_delivery(delivery_id, f"Could not create filled shulker item: {error}")

    @staticmethod
    def _actor_id(actor: Any) -> str:
        return str(getattr(actor, "runtime_id", getattr(actor, "id", id(actor))))

    def _item_actor_ids(self, dimension: Any) -> set[str]:
        return {
            self._actor_id(actor)
            for actor in dimension.actors
            if isinstance(actor, Item)
        }

    def _find_delivery_drop(self, context: dict[str, Any]) -> Any | None:
        old_ids = context.get("preexisting_actor_ids", set())
        x, y, z = context["position"]
        nearest: tuple[float, Any] | None = None
        for actor in context["dimension"].actors:
            if not isinstance(actor, Item) or self._actor_id(actor) in old_ids:
                continue
            stack = actor.item_stack
            if self._normalize_block_type(stack.type) != context["shulker_type"]:
                continue
            location = actor.location
            distance_squared = (
                (location.x - x) ** 2
                + (location.y - y) ** 2
                + (location.z - z) ** 2
            )
            if distance_squared <= 16 and (
                nearest is None or distance_squared < nearest[0]
            ):
                nearest = (distance_squared, actor)
        return nearest[1] if nearest else None

    def _collect_delivery(self, delivery_id: int) -> None:
        context = self._delivery_contexts.get(delivery_id)
        if context is None or self._shutting_down:
            return
        try:
            item_actor = self._find_delivery_drop(context)
            if item_actor is None:
                context["drop_attempt"] += 1
                if context["drop_attempt"] < self._DROP_ATTEMPTS:
                    self.server.scheduler.run_task(
                        self,
                        lambda job_id=delivery_id: self._collect_delivery(job_id),
                        delay=1,
                    )
                    return
                raise RuntimeError("filled shulker drop was not found after block destruction")

            player = self.server.get_player(context["player_name"])
            if player is None:
                self._finish_delivery(
                    delivery_id,
                    "DELIVERED",
                    "Player disconnected; filled shulker remains at the temporary location.",
                    player_name=context["player_name"],
                )
                return

            if context["method"] == "feet":
                item_actor.teleport(player.location)
                item_actor.pickup_delay = 0
                delivery_message = None
            else:
                try:
                    leftovers = player.inventory.add_item(item_actor.item_stack)
                except Exception as error:
                    item_actor.teleport(player.location)
                    item_actor.pickup_delay = 0
                    delivery_message = (
                        "Inventory insertion failed; filled shulker was moved to the "
                        f"player's feet instead: {error}"
                    )
                else:
                    if leftovers:
                        item_actor.teleport(player.location)
                        item_actor.pickup_delay = 0
                        delivery_message = (
                            "Player inventory was full; filled shulker was moved to their feet."
                        )
                    else:
                        item_actor.remove()
                        delivery_message = None

            self._finish_delivery(
                delivery_id,
                "DELIVERED",
                delivery_message,
                player_name=player.name,
            )
        except Exception as error:
            self._abort_delivery(
                delivery_id,
                f"Filled shulker was created but delivery failed: {error}",
            )

    def _cleanup_temporary_block(self, context: dict[str, Any]) -> None:
        try:
            block = context["dimension"].get_block_at(*context["position"])
            if self._normalize_block_type(block.type) == context["shulker_type"]:
                block.set_type("minecraft:air", apply_physics=False)
        except Exception as error:
            self.logger.warning(
                f"Could not clean temporary block for delivery "
                f"{context.get('id')}: {error}"
            )

    def _abort_delivery(self, delivery_id: int, message: str, *, retry: bool = False) -> None:
        context = self._delivery_contexts.get(delivery_id)
        if context is not None and context.get("block_destroyed"):
            self._finish_delivery(
                delivery_id,
                "DELIVERED",
                f"{message} The native filled shulker remains in-world.",
                player_name=context.get("player_name"),
            )
            return
        if context is not None:
            self._cleanup_temporary_block(context)
        status = "PENDING" if retry else "FAILED"
        player_name = context.get("player_name") if context else None
        self._finish_delivery(
            delivery_id,
            status,
            message,
            player_name=player_name,
        )

    def _finish_delivery(
        self,
        delivery_id: int,
        status: str,
        message: str | None,
        *,
        player_name: str | None = None,
    ) -> None:
        self.db.update_delivery_status(delivery_id, status, message)
        self.db.log_action(
            username="SYSTEM_BLOCKDATA_API",
            action="Complete Delivery" if status == "DELIVERED" else "Delivery Error",
            details=(
                f"Job {delivery_id} is {status}. Player: {player_name or 'unknown'}."
                + (f" Detail: {message}" if message else "")
            ),
        )
        self._delivery_contexts.pop(delivery_id, None)
        self._active_deliveries.discard(delivery_id)
        if status == "DELIVERED":
            self.logger.info(
                f"Delivered filled shulker for job {delivery_id} to {player_name}."
            )
        else:
            self.logger.warning(
                f"Delivery {delivery_id} changed to {status}: {message}"
            )

    @event_handler
    def on_player_join(self, event: PlayerJoinEvent) -> None:
        player_name = event.player.name

        def dispatch_join_deliveries() -> None:
            try:
                for delivery in self.db.get_pending_deliveries():
                    if (
                        str(delivery.get("player_name", "")).lower() == player_name.lower()
                        and str(delivery.get("delivery_method", "")).lower() == "join"
                    ):
                        self._dispatch_delivery(delivery, from_join=True)
            except Exception as error:
                self.logger.error(
                    f"Error checking join deliveries for {player_name}: {error}"
                )

        self.server.scheduler.run_task(self, dispatch_join_deliveries, delay=20)
