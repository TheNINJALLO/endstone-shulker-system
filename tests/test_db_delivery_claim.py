import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


MODULE_PATH = Path(__file__).resolve().parents[1] / "src" / "shulker_studio" / "db.py"
SPEC = importlib.util.spec_from_file_location("shulker_studio_db_test", MODULE_PATH)
db_module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(db_module)


class DeliveryClaimTests(unittest.TestCase):
    def test_claim_is_atomic_and_interrupted_jobs_are_requeued(self):
        with TemporaryDirectory() as directory:
            db = db_module.DatabaseManager(Path(directory) / "studio.db")
            delivery_id = db.create_delivery(
                "TestPlayer",
                "Test Kit",
                "minecraft:purple_shulker_box",
                [{"slot": 0, "typeId": "minecraft:diamond", "amount": 1}],
                "Give",
            )

            self.assertTrue(db.claim_delivery(delivery_id))
            self.assertFalse(db.claim_delivery(delivery_id))
            self.assertEqual(db.requeue_processing_deliveries(), 1)
            pending = db.get_pending_deliveries()
            self.assertEqual([job["id"] for job in pending], [delivery_id])

    def test_dashboard_datetime_is_normalized_for_sql_comparison(self):
        with TemporaryDirectory() as directory:
            db = db_module.DatabaseManager(Path(directory) / "studio.db")
            delivery_id = db.create_delivery(
                "TestPlayer",
                None,
                "minecraft:shulker_box",
                [],
                "Schedule",
                "2026-08-17T20:15",
            )
            row = next(
                item for item in db.get_delivery_logs() if item["id"] == delivery_id
            )
            self.assertEqual(row["scheduled_time"], "2026-08-17 20:15:00")
            self.assertEqual(row["status"], "SCHEDULED")


if __name__ == "__main__":
    unittest.main()
