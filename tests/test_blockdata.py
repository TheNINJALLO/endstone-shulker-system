import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "shulker_studio"
    / "blockdata.py"
)
SPEC = importlib.util.spec_from_file_location("shulker_studio_blockdata_test", MODULE_PATH)
blockdata = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(blockdata)


class ItemPayloadTests(unittest.TestCase):
    def test_builds_canonical_item_nbt(self):
        slot, item = blockdata.build_item_payload(
            {
                "slot": 4,
                "typeId": "diamond_sword",
                "amount": 1,
                "nameTag": "§6Reward Blade",
                "lore": ["§7Native BlockData item"],
                "enchantments": {"sharpness": 5, "minecraft:unbreaking": 3},
                "customMetadata": '{"Unbreakable": 1}',
            }
        )

        self.assertEqual(slot, 4)
        self.assertEqual(item["Name"], "minecraft:diamond_sword")
        self.assertEqual(item["Count"], 1)
        self.assertEqual(item["tag"]["Unbreakable"], 1)
        self.assertEqual(item["tag"]["display"]["Name"], "§6Reward Blade")
        self.assertEqual(item["tag"]["ench"], [{"id": 9, "lvl": 5}, {"id": 17, "lvl": 3}])

    def test_maps_potion_type_to_bedrock_aux_value(self):
        _, item = blockdata.build_item_payload(
            {
                "slot": 0,
                "typeId": "minecraft:splash_potion",
                "amount": 2,
                "potionEffectType": "minecraft:strong_healing",
            }
        )
        self.assertEqual(item["Damage"], 22)

    def test_rejects_duplicate_and_addon_only_properties(self):
        with self.assertRaisesRegex(blockdata.DeliveryPayloadError, "more than once"):
            blockdata.build_inventory_updates(
                [
                    {"slot": 0, "typeId": "stone"},
                    {"slot": 0, "typeId": "diamond"},
                ]
            )
        with self.assertRaisesRegex(blockdata.DeliveryPayloadError, "keep-on-death"):
            blockdata.build_item_payload(
                {"slot": 0, "typeId": "stone", "keepOnDeath": True}
            )
        with self.assertRaisesRegex(blockdata.DeliveryPayloadError, "lock_in_slot"):
            blockdata.build_item_payload(
                {"slot": 0, "typeId": "stone", "lockMode": "lock_in_slot"}
            )

    def test_verifies_requested_inventory_data(self):
        expected = {
            2: {
                "Name": "minecraft:book",
                "Count": 3,
                "tag": {"display": {"Name": "Prize"}},
            }
        }
        snapshot = {
            "block_entity": {
                "inventory": [
                    {
                        "slot": 2,
                        "item": {
                            "Name": "minecraft:book",
                            "Count": 3,
                            "tag": {"display": {"Name": "Prize"}, "extra": 1},
                        },
                    }
                ]
            }
        }
        self.assertEqual(blockdata.verify_inventory(snapshot, expected), (True, "verified"))

        snapshot["block_entity"]["inventory"].append(
            {"slot": 8, "item": {"Name": "minecraft:dirt", "Count": 1}}
        )
        verified, message = blockdata.verify_inventory(snapshot, expected)
        self.assertFalse(verified)
        self.assertIn("unexpected occupied slot", message)


class BlockDataClientTests(unittest.TestCase):
    def test_apply_clears_unused_slots_and_uses_revision(self):
        class Bridge:
            patch = None
            policy = None

            @classmethod
            def apply(cls, server, patch, policy):
                cls.patch = patch
                cls.policy = policy
                return {"ok": True, "status": "applied", "message": "applied"}

        client = blockdata.BlockDataClient()
        client.bridge = Bridge
        result = client.apply_inventory(
            object(),
            {
                "location": {"dimension": "overworld", "x": 1, "y": 70, "z": 2},
                "revision": 123,
            },
            {5: {"Name": "minecraft:diamond", "Count": 64}},
        )

        self.assertTrue(result["ok"])
        self.assertEqual(Bridge.policy, "fail_if_changed")
        self.assertEqual(Bridge.patch["expected_revision"], 123)
        self.assertEqual(Bridge.patch["inventory_updates"][5]["Count"], 64)
        self.assertEqual(Bridge.patch["inventory_removals"], [slot for slot in range(27) if slot != 5])


if __name__ == "__main__":
    unittest.main()
