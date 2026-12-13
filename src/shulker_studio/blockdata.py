"""BlockData-backed shulker authoring helpers.

All live bridge methods in this module must be called on Endstone's primary
thread.  The conversion helpers are deliberately runtime-independent so they
can be validated without starting BDS.
"""

from __future__ import annotations

from copy import deepcopy
import importlib
import json
from typing import Any, Iterable, Mapping


class BlockDataUnavailable(RuntimeError):
    """Raised when the exact native BlockData service cannot be used."""


class DeliveryPayloadError(ValueError):
    """Raised when a dashboard slot cannot be represented safely as item NBT."""


ENCHANTMENT_IDS = {
    "protection": 0,
    "fire_protection": 1,
    "feather_falling": 2,
    "blast_protection": 3,
    "projectile_protection": 4,
    "thorns": 5,
    "respiration": 6,
    "depth_strider": 7,
    "aqua_affinity": 8,
    "sharpness": 9,
    "smite": 10,
    "bane_of_arthropods": 11,
    "knockback": 12,
    "fire_aspect": 13,
    "looting": 14,
    "efficiency": 15,
    "silk_touch": 16,
    "unbreaking": 17,
    "fortune": 18,
    "power": 19,
    "punch": 20,
    "flame": 21,
    "infinity": 22,
    "luck_of_the_sea": 23,
    "lure": 24,
    "frost_walker": 25,
    "mending": 26,
    "binding": 27,
    "curse_of_binding": 27,
    "vanishing": 28,
    "curse_of_vanishing": 28,
    "impaling": 29,
    "riptide": 30,
    "loyalty": 31,
    "channeling": 32,
    "multishot": 33,
    "piercing": 34,
    "quick_charge": 35,
    "soul_speed": 36,
    "swift_sneak": 37,
    "wind_burst": 38,
    "density": 39,
    "breach": 40,
    "lunge": 41,
}


# Bedrock's potion item auxiliary values.  The aliases match the effect names
# commonly entered in the dashboard and legacy template aliases.
POTION_AUX_VALUES = {
    "water": 0,
    "mundane": 1,
    "long_mundane": 2,
    "thick": 3,
    "awkward": 4,
    "nightvision": 5,
    "night_vision": 5,
    "long_nightvision": 6,
    "long_night_vision": 6,
    "invisibility": 7,
    "long_invisibility": 8,
    "leaping": 9,
    "jump_boost": 9,
    "long_leaping": 10,
    "long_jump_boost": 10,
    "strong_leaping": 11,
    "strong_jump_boost": 11,
    "fire_resistance": 12,
    "long_fire_resistance": 13,
    "swiftness": 14,
    "speed": 14,
    "long_swiftness": 15,
    "long_speed": 15,
    "strong_swiftness": 16,
    "strong_speed": 16,
    "slowness": 17,
    "long_slowness": 18,
    "water_breathing": 19,
    "long_water_breathing": 20,
    "healing": 21,
    "instant_health": 21,
    "strong_healing": 22,
    "strong_instant_health": 22,
    "harming": 23,
    "instant_damage": 23,
    "strong_harming": 24,
    "strong_instant_damage": 24,
    "poison": 25,
    "long_poison": 26,
    "strong_poison": 27,
    "regeneration": 28,
    "long_regeneration": 29,
    "strong_regeneration": 30,
    "strength": 31,
    "long_strength": 32,
    "strong_strength": 33,
    "weakness": 34,
    "long_weakness": 35,
    "wither": 36,
    "turtle_master": 37,
    "long_turtle_master": 38,
    "strong_turtle_master": 39,
    "slow_falling": 40,
    "long_slow_falling": 41,
    "strong_slowness": 42,
    "wind_charged": 43,
    "weaving": 44,
    "oozing": 45,
    "infested": 46,
}

POTION_ITEMS = {
    "minecraft:potion",
    "minecraft:splash_potion",
    "minecraft:lingering_potion",
}


def _normalize_namespaced(value: Any, *, field: str) -> str:
    text = str(value or "").strip().lower()
    if not text:
        raise DeliveryPayloadError(f"{field} is required")
    if ":" not in text:
        text = f"minecraft:{text}"
    namespace, name = text.split(":", 1)
    if not namespace or not name or any(char.isspace() for char in text):
        raise DeliveryPayloadError(f"invalid {field}: {value!r}")
    return text


def _custom_tag(value: Any, *, slot: int) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    if isinstance(value, Mapping):
        parsed = dict(value)
    elif isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as error:
            raise DeliveryPayloadError(
                f"slot {slot} custom metadata is not valid JSON: {error.msg}"
            ) from error
    else:
        raise DeliveryPayloadError(f"slot {slot} custom metadata must be a JSON object")
    if not isinstance(parsed, dict):
        raise DeliveryPayloadError(f"slot {slot} custom metadata must be a JSON object")
    return deepcopy(parsed)


def build_item_payload(slot_data: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
    """Convert one dashboard slot into canonical BlockData item NBT."""
    try:
        slot = int(slot_data.get("slot"))
    except (TypeError, ValueError) as error:
        raise DeliveryPayloadError("slot index must be an integer") from error
    if not 0 <= slot < 27:
        raise DeliveryPayloadError(f"slot {slot} is outside a shulker's 0-26 range")

    item_id = _normalize_namespaced(slot_data.get("typeId"), field=f"slot {slot} item id")
    try:
        amount = int(slot_data.get("amount", 1))
    except (TypeError, ValueError) as error:
        raise DeliveryPayloadError(f"slot {slot} amount must be an integer") from error
    if not 1 <= amount <= 255:
        raise DeliveryPayloadError(f"slot {slot} amount must be between 1 and 255")

    tag = _custom_tag(slot_data.get("customMetadata"), slot=slot)
    name = slot_data.get("nameTag")
    lore = slot_data.get("lore") or []
    if not isinstance(lore, (list, tuple)) or not all(isinstance(line, str) for line in lore):
        raise DeliveryPayloadError(f"slot {slot} lore must be a list of strings")
    if name or lore:
        display = tag.setdefault("display", {})
        if not isinstance(display, dict):
            raise DeliveryPayloadError(f"slot {slot} metadata.display must be an object")
        if name:
            display["Name"] = str(name)
        if lore:
            display["Lore"] = list(lore)

    raw_enchantments = slot_data.get("enchantments") or {}
    if not isinstance(raw_enchantments, Mapping):
        raise DeliveryPayloadError(f"slot {slot} enchantments must be an object")
    enchantments = []
    for raw_name, raw_level in raw_enchantments.items():
        enchantment_name = str(raw_name).lower().removeprefix("minecraft:")
        enchantment_id = ENCHANTMENT_IDS.get(enchantment_name)
        if enchantment_id is None:
            raise DeliveryPayloadError(
                f"slot {slot} has unknown enchantment {raw_name!r}"
            )
        try:
            level = int(raw_level)
        except (TypeError, ValueError) as error:
            raise DeliveryPayloadError(
                f"slot {slot} enchantment {raw_name!r} has a non-integer level"
            ) from error
        if not 1 <= level <= 32767:
            raise DeliveryPayloadError(
                f"slot {slot} enchantment {raw_name!r} level is out of range"
            )
        enchantments.append({"id": enchantment_id, "lvl": level})
    if enchantments:
        tag["ench"] = enchantments

    if bool(slot_data.get("keepOnDeath", False)):
        raise DeliveryPayloadError(
            f"slot {slot} uses keep-on-death, which canonical BlockData item NBT cannot author safely"
        )
    lock_mode = str(slot_data.get("lockMode") or "none").lower()
    if lock_mode not in {"", "none"}:
        raise DeliveryPayloadError(
            f"slot {slot} uses {lock_mode!r}, which canonical BlockData item NBT cannot author safely"
        )

    payload: dict[str, Any] = {"Name": item_id, "Count": amount}
    potion_effect = slot_data.get("potionEffectType")
    if potion_effect:
        if item_id not in POTION_ITEMS:
            raise DeliveryPayloadError(
                f"slot {slot} specifies a potion effect for non-potion item {item_id}"
            )
        effect_name = str(potion_effect).lower().removeprefix("minecraft:potion_type:").removeprefix("minecraft:")
        potion_aux = POTION_AUX_VALUES.get(effect_name)
        if potion_aux is None:
            raise DeliveryPayloadError(
                f"slot {slot} has unknown potion effect {potion_effect!r}"
            )
        payload["Damage"] = potion_aux
    if tag:
        payload["tag"] = tag
    return slot, payload


def build_inventory_updates(slots: Iterable[Mapping[str, Any]]) -> dict[int, dict[str, Any]]:
    """Build one duplicate-free 27-slot BlockData update mapping."""
    updates: dict[int, dict[str, Any]] = {}
    for slot_data in slots:
        if not isinstance(slot_data, Mapping):
            raise DeliveryPayloadError("every shulker slot must be an object")
        slot, payload = build_item_payload(slot_data)
        if slot in updates:
            raise DeliveryPayloadError(f"shulker slot {slot} is specified more than once")
        updates[slot] = payload
    return updates


def _item_id(item: Mapping[str, Any] | None) -> str:
    if not item:
        return "minecraft:air"
    return str(item.get("Name", item.get("name", item.get("id", "minecraft:air")))).lower()


def _item_count(item: Mapping[str, Any] | None) -> int:
    if not item:
        return 0
    try:
        return int(item.get("Count", item.get("count", 1)))
    except (TypeError, ValueError):
        return 0


def _contains(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _contains(actual[key], value)
            for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and actual == expected
    return actual == expected


def verify_inventory(snapshot: Mapping[str, Any] | None, expected: Mapping[int, Mapping[str, Any]]) -> tuple[bool, str]:
    """Verify the requested slots in a fresh native BlockData capture."""
    if not isinstance(snapshot, Mapping):
        return False, "BlockData returned no verification snapshot"
    entity = snapshot.get("block_entity")
    if not isinstance(entity, Mapping):
        return False, "temporary shulker has no captured block actor"
    entries = entity.get("inventory")
    if not isinstance(entries, list):
        return False, "temporary shulker inventory was not captured"
    actual: dict[int, Mapping[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("item"), Mapping):
            continue
        try:
            actual[int(entry.get("slot"))] = entry["item"]
        except (TypeError, ValueError):
            continue
    unexpected_slots = sorted(set(actual) - {int(slot) for slot in expected})
    if unexpected_slots:
        return False, f"unexpected occupied slot after BlockData apply: {unexpected_slots[0]}"
    for slot, wanted in expected.items():
        found = actual.get(int(slot))
        if found is None:
            return False, f"slot {slot} was empty after BlockData apply"
        if _item_id(found) != _item_id(wanted) or _item_count(found) != _item_count(wanted):
            return False, f"slot {slot} item or count did not match after BlockData apply"
        wanted_tag = wanted.get("tag")
        if wanted_tag is not None and not _contains(found.get("tag"), wanted_tag):
            return False, f"slot {slot} item NBT did not match after BlockData apply"
        if "Damage" in wanted:
            found_damage = found.get("Damage", found.get("damage", found.get("Aux", found.get("aux"))))
            if found_damage != wanted["Damage"]:
                return False, f"slot {slot} potion data did not match after BlockData apply"
    return True, "verified"


class BlockDataClient:
    """Small compatibility wrapper over the bundled live Python bridge."""

    _BRIDGE_MODULES = (
        "endstone_blockdata_inspector._endstone_blockdata_live",
        "endstone_blockdata._endstone_blockdata_live",
        "_endstone_blockdata_live",
    )
    _REQUIRED_CAPABILITIES = (
        "block_entity_nbt",
        "item_user_nbt",
        "inventory",
    )

    def __init__(self) -> None:
        self.bridge: Any | None = None
        self.capabilities: dict[str, Any] = {}
        self.error = "BlockData bridge has not been connected"

    @staticmethod
    def _target_missing(error: ModuleNotFoundError, module_name: str) -> bool:
        missing = str(getattr(error, "name", "") or "")
        parts = module_name.split(".")
        return missing in {".".join(parts[:index]) for index in range(1, len(parts) + 1)}

    @property
    def available(self) -> bool:
        return self.bridge is not None

    def connect(self, server: Any) -> bool:
        last_error: Exception | None = None
        bridge = None
        for module_name in self._BRIDGE_MODULES:
            try:
                bridge = importlib.import_module(module_name)
                break
            except ModuleNotFoundError as error:
                last_error = error
                if self._target_missing(error, module_name):
                    continue
                break
            except Exception as error:  # pragma: no cover - platform loader errors vary
                last_error = error
                break
        if bridge is None:
            self.error = "matching BlockData Python bridge is not installed"
            if last_error:
                self.error += f": {last_error}"
            return False
        try:
            if not bridge.available(server):
                self.error = "endstone:blockdata:v2 service is not registered"
                return False
            capabilities = dict(bridge.capabilities(server))
        except Exception as error:
            self.error = f"could not connect to BlockData: {error}"
            return False
        missing = [name for name in self._REQUIRED_CAPABILITIES if not capabilities.get(name)]
        if missing:
            self.error = "BlockData adapter lacks required capabilities: " + ", ".join(missing)
            return False
        self.bridge = bridge
        self.capabilities = capabilities
        self.error = ""
        return True

    def capture(self, server: Any, dimension: str, position: tuple[int, int, int]) -> dict[str, Any] | None:
        if self.bridge is None:
            raise BlockDataUnavailable(self.error)
        raw = self.bridge.capture(server, str(dimension), *(int(value) for value in position))
        if raw is None:
            return None
        return deepcopy(dict(raw))

    def apply_inventory(
        self,
        server: Any,
        snapshot: Mapping[str, Any],
        updates: Mapping[int, Mapping[str, Any]],
        *,
        policy: str = "fail_if_changed",
    ) -> dict[str, Any]:
        if self.bridge is None:
            raise BlockDataUnavailable(self.error)
        location = snapshot.get("location")
        if not isinstance(location, Mapping):
            raise BlockDataUnavailable("BlockData snapshot has no location")
        patch = {
            "location": dict(location),
            "expected_revision": snapshot.get("revision"),
            "replacement_type": None,
            "state_updates": {},
            "state_removals": [],
            "nbt_updates": {},
            "nbt_removals": [],
            "inventory_updates": {int(slot): deepcopy(dict(item)) for slot, item in updates.items()},
            "inventory_removals": sorted(set(range(27)) - {int(slot) for slot in updates}),
        }
        return dict(self.bridge.apply(server, patch, policy))

    @staticmethod
    def is_shulker_container(snapshot: Mapping[str, Any] | None) -> bool:
        if not isinstance(snapshot, Mapping):
            return False
        block_type = str(snapshot.get("type") or "").lower()
        entity = snapshot.get("block_entity")
        if not isinstance(entity, Mapping):
            return False
        try:
            capacity = int(entity.get("container_size", 0))
        except (TypeError, ValueError):
            return False
        return "shulker_box" in block_type and bool(entity.get("is_container")) and capacity == 27
