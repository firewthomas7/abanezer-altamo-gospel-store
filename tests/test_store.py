
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN")
os.environ.setdefault("ADMIN_ID", "123456789")

from bot.database import db
from bot.services import store
from bot.utils.limits import allow_action, _last_action
from config import ADMIN_ID
from bot.handlers.customer import CUSTOMER_KEYBOARD
from bot.handlers.admin import ADMIN_KEYBOARD, is_admin


class StoreWorkflowTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        db.DATABASE_PATH = Path(cls.tempdir.name) / "test_music_store.db"
        db.initialize_database()

    @classmethod
    def tearDownClass(cls):
        cls.tempdir.cleanup()

    def setUp(self):
        with db.connection(write=True) as con:
            for table in (
                "purchases",
                "payments",
                "orders",
                "tracks",
                "volumes",
                "payment_methods",
                "albums",
                "users",
                "store_settings",
            ):
                con.execute(f"DELETE FROM {table}")

    def create_album_and_volume(self, album_title="Test Album",
                                volume_title="Volume 1"):
        album = store.add_album(album_title, "Test Singer", 100)
        volume = store.add_volume(album, volume_title)
        return album, volume

    def create_tracks(self, volume, titles):
        return [
            store.add_track(volume, title, f"file-{title}")
            for title in titles
        ]

    def test_complete_approval_workflow_and_access(self):
        customer = SimpleNamespace(
            id=101, username="buyer", first_name="Buyer"
        )
        admin = SimpleNamespace(
            id=999, username="admin", first_name="Admin"
        )

        store.register_user(customer)
        store.register_user(admin)

        album = store.add_album(
            "Yesuusi", "Abanezer Altamo", 120, "Gospel", "መዝሙር"
        )
        self.assertTrue(store.set_album_active(album, True))

        volume = store.add_volume(album, "Volume 1")
        track = store.add_track(volume, "Track One", "telegram-file-id")

        self.assertGreater(track, 0)
        self.assertFalse(store.owns_album(101, album))

        order = store.create_order(101, album)
        self.assertEqual(order, store.create_order(101, album))

        method = store.add_payment_method(
            "Telebirr", "Store", "0911", "Pay", "ይክፈሉ"
        )

        self.assertTrue(
            store.save_payment(order, method, "screenshot-file-id", 101)
        )
        self.assertFalse(store.save_payment(order, method, "duplicate", 101))
        self.assertEqual(len(store.pending_payments()), 1)

        result = store.review_payment(
            store.pending_payments()[0]["payment_id"], 999, True
        )

        self.assertEqual(result["status"], "approved")
        self.assertTrue(store.owns_album(101, album))
        self.assertEqual(store.volume_album_id(volume), album)
        self.assertEqual(
            store.volume_tracks(volume)[0]["telegram_file_id"],
            "telegram-file-id",
        )
        self.assertIsNone(store.review_payment(result["order_id"], 999, True))

        report = store.reports()
        self.assertEqual(report["orders"], 1)
        self.assertEqual(report["revenue"], 120)

    def test_rejection_does_not_unlock_or_count_revenue(self):
        store.register_user(
            SimpleNamespace(id=102, username=None, first_name="Reject")
        )
        store.register_user(
            SimpleNamespace(id=999, username="admin", first_name="Admin")
        )

        album = store.add_album("Test", "Singer", 50)
        store.set_album_active(album, True)
        order = store.create_order(102, album)

        method = store.add_payment_method(
            "Bank", "Holder", "123", "Pay", "ክፈሉ"
        )

        self.assertTrue(store.save_payment(order, method, "receipt", 102))

        payment_id = store.pending_payments()[0]["payment_id"]
        decision = store.review_payment(payment_id, 999, False)

        self.assertEqual(decision["status"], "rejected")
        self.assertFalse(store.owns_album(102, album))
        self.assertEqual(store.reports()["revenue"], 0)
        self.assertIsNone(store.review_payment(payment_id, 999, True))

    def test_archive_retains_purchase_history(self):
        store.register_user(
            SimpleNamespace(id=103, username=None, first_name="A")
        )
        store.register_user(
            SimpleNamespace(id=999, username="admin", first_name="Admin")
        )

        album = store.add_album("Archive", "Singer", 1)
        store.set_album_active(album, True)

        order = store.create_order(103, album)
        method = store.add_payment_method(
            "Cash", "Holder", "1", "Pay", "ክፈሉ"
        )

        store.save_payment(order, method, "receipt", 103)
        store.review_payment(
            store.pending_payments()[0]["payment_id"], 999, True
        )

        self.assertTrue(store.archive_album(album))
        self.assertTrue(store.owns_album(103, album))
        self.assertIsNone(store.get_album(album))

    def test_settings_and_customer_orders(self):
        store.register_user(
            SimpleNamespace(id=104, username=None, first_name="B")
        )

        album = store.add_album("A", "B", 4)
        store.set_album_active(album, True)
        order = store.create_order(104, album)

        self.assertEqual(store.user_orders(104)[0]["id"], order)

        store.set_setting("admin_contact", "@store")
        self.assertEqual(store.get_setting("admin_contact"), "@store")

    def test_payment_order_is_bound_to_customer_and_method(self):
        store.register_user(
            SimpleNamespace(id=105, username=None, first_name="Owner")
        )
        store.register_user(
            SimpleNamespace(id=106, username=None, first_name="Other")
        )

        album = store.add_album("Bound", "Singer", 10)
        store.set_album_active(album, True)
        order = store.create_order(105, album)

        method = store.add_payment_method(
            "CBE", "Holder", "100", "Send", "ይላኩ"
        )

        self.assertTrue(
            store.select_order_payment_method(order, method, 105)
        )

        recovered = store.pending_screenshot_order(105)
        self.assertEqual(recovered["order_id"], order)
        self.assertEqual(recovered["method_id"], method)

        self.assertFalse(
            store.save_payment(order, method, "other-user-receipt", 106)
        )
        self.assertFalse(
            store.save_payment(order, method + 1000, "bad-method", 105)
        )
        self.assertTrue(
            store.save_payment(order, method, "valid-receipt", 105)
        )
        self.assertIsNone(store.pending_screenshot_order(105))
    def test_cannot_change_payment_method_after_submitting_screenshot(self):
        store.register_user(
            SimpleNamespace(id=107, username=None, first_name="Customer")
        )

        album = store.add_album("Payment Test", "Singer", 10)
        store.set_album_active(album, True)
        order = store.create_order(107, album)

        first_method = store.add_payment_method(
            "CBE", "Holder One", "111", "Send", "ይላኩ"
        )
        second_method = store.add_payment_method(
            "Telebirr", "Holder Two", "222", "Send", "ይላኩ"
        )

        # The customer can select the first method.
        self.assertTrue(
            store.select_order_payment_method(order, first_method, 107)
        )

        # The customer submits a payment screenshot.
        self.assertTrue(
            store.save_payment(
                order, first_method, "payment-receipt", 107
            )
        )

        # The customer must not change the method afterward.
        self.assertFalse(
            store.select_order_payment_method(order, second_method, 107)
        )

                # Verify the submitted payment still uses the original method.
        with db.connection() as con:
            payment = con.execute(
                """SELECT payment_method_id, screenshot_file_id, status
                FROM payments WHERE order_id=?""",
                (order,),
            ).fetchone()

        self.assertIsNotNone(payment)
        self.assertEqual(payment["payment_method_id"], first_method)
        self.assertEqual(payment["screenshot_file_id"], "payment-receipt")
        self.assertEqual(payment["status"], "pending")

    def test_database_pragmas(self):
        with db.connection() as con:
            self.assertEqual(con.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(
                con.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                "wal",
            )

    def test_transaction_rolls_back(self):
        with self.assertRaises(RuntimeError):
            with db.connection(write=True) as con:
                con.execute(
                    "INSERT INTO users(telegram_id,first_name) VALUES(777,'rollback')"
                )
                raise RuntimeError("force rollback")

        self.assertIsNone(store.user_id(777))

    def test_keyboard_separation_and_admin_auth(self):
        self.assertTrue(CUSTOMER_KEYBOARD.is_persistent)
        self.assertTrue(ADMIN_KEYBOARD.is_persistent)
        self.assertNotEqual(
            CUSTOMER_KEYBOARD.keyboard,
            ADMIN_KEYBOARD.keyboard,
        )

        self.assertTrue(
            is_admin(
                SimpleNamespace(
                    effective_user=SimpleNamespace(id=ADMIN_ID)
                )
            )
        )

        self.assertFalse(
            is_admin(
                SimpleNamespace(
                    effective_user=SimpleNamespace(id=ADMIN_ID + 1)
                )
            )
        )

        self.assertFalse(
            is_admin(SimpleNamespace(effective_user=None))
        )

    def test_rate_limit(self):
        _last_action.clear()

        self.assertTrue(allow_action(555, 10))
        self.assertFalse(allow_action(555, 10))
        self.assertTrue(allow_action(556, 10))

    # --------------------------------------------------
    # TRACK MANAGEMENT TESTS
    # --------------------------------------------------

    def test_rename_track(self):
        _, volume = self.create_album_and_volume()
        track = store.add_track(volume, "Old Title", "audio-1")

        self.assertTrue(store.rename_track(track, "New Title"))
        self.assertEqual(store.get_track(track)["title"], "New Title")

        self.assertFalse(store.rename_track(track, "   "))
        self.assertFalse(store.rename_track(99999, "Missing"))

    def test_delete_track_renumbers_remaining_tracks(self):
        _, volume = self.create_album_and_volume()
        track_ids = self.create_tracks(
            volume,
            ["Track One", "Track Two", "Track Three"],
        )

        self.assertTrue(store.delete_track(track_ids[0]))

        remaining = store.volume_tracks(volume)

        self.assertEqual(
            [track["title"] for track in remaining],
            ["Track Two", "Track Three"],
        )
        self.assertEqual(
            [track["track_number"] for track in remaining],
            [1, 2],
        )

    def test_delete_missing_track_returns_false(self):
        self.assertFalse(store.delete_track(99999))

    def test_move_track_up_and_down(self):
        _, volume = self.create_album_and_volume()
        self.create_tracks(
            volume,
            ["Track One", "Track Two", "Track Three"],
        )

        tracks = store.volume_tracks(volume)
        second_track_id = tracks[1]["id"]

        self.assertTrue(store.move_track(second_track_id, 1))

        tracks = store.volume_tracks(volume)
        self.assertEqual(
            [track["title"] for track in tracks],
            ["Track Two", "Track One", "Track Three"],
        )

        first_track_id = tracks[0]["id"]
        self.assertTrue(store.move_track(first_track_id, 3))

        tracks = store.volume_tracks(volume)
        self.assertEqual(
            [track["title"] for track in tracks],
            ["Track One", "Track Three", "Track Two"],
        )
        self.assertEqual(
            [track["track_number"] for track in tracks],
            [1, 2, 3],
        )

    def test_move_track_rejects_invalid_positions(self):
        _, volume = self.create_album_and_volume()
        track = store.add_track(volume, "Only Track", "audio-1")

        self.assertFalse(store.move_track(track, 0))
        self.assertFalse(store.move_track(track, 2))
        self.assertFalse(store.move_track(99999, 1))

    # --------------------------------------------------
    # VOLUME MANAGEMENT TESTS
    # --------------------------------------------------

    def test_rename_volume(self):
        album, volume = self.create_album_and_volume()

        self.assertTrue(store.rename_volume(volume, "New Volume Name"))

        volumes = store.album_volumes(album)
        self.assertEqual(volumes[0]["title"], "New Volume Name")

        self.assertFalse(store.rename_volume(volume, "   "))
        self.assertFalse(store.rename_volume(99999, "Missing"))

    def test_cannot_delete_volume_containing_tracks(self):
        album, volume = self.create_album_and_volume()
        store.add_track(volume, "Track One", "audio-1")

        self.assertFalse(store.delete_volume(volume))
        self.assertEqual(len(store.album_volumes(album)), 1)

    def test_delete_empty_volume_renumbers_remaining_volumes(self):
        album = store.add_album("Volume Test", "Singer", 100)

        volume_ids = [
            store.add_volume(album, "Volume 1"),
            store.add_volume(album, "Volume 2"),
            store.add_volume(album, "Volume 3"),
        ]

        self.assertTrue(store.delete_volume(volume_ids[0]))

        remaining = store.album_volumes(album)

        self.assertEqual(
            [volume["title"] for volume in remaining],
            ["Volume 2", "Volume 3"],
        )
        self.assertEqual(
            [volume["volume_number"] for volume in remaining],
            [1, 2],
        )

    def test_delete_missing_volume_returns_false(self):
        self.assertFalse(store.delete_volume(99999))

    # --------------------------------------------------
    # PAYMENT METHOD MANAGEMENT TESTS
    # --------------------------------------------------

    def test_update_payment_method(self):
        method = store.add_payment_method(
            "Old Name", "Old Holder", "111", "Old instructions", "አሮጌ"
        )

        self.assertTrue(
            store.update_payment_method(
                method,
                name="New Name",
                account_name="New Holder",
                account_number="222",
                instructions_en="New instructions",
                instructions_am="አዲስ",
            )
        )

        updated = next(
            item for item in store.payment_methods_admin()
            if item["id"] == method
        )

        self.assertEqual(updated["name"], "New Name")
        self.assertEqual(updated["account_name"], "New Holder")
        self.assertEqual(updated["account_number"], "222")
        self.assertEqual(updated["instructions_en"], "New instructions")
        self.assertEqual(updated["instructions_am"], "አዲስ")

        self.assertFalse(
            store.update_payment_method(method, name="   ")
        )
        self.assertFalse(
            store.update_payment_method(method, unsupported_field="value")
        )

    def test_delete_unused_payment_method(self):
        method = store.add_payment_method(
            "Unused", "Holder", "123"
        )

        self.assertTrue(store.delete_payment_method(method))
        self.assertFalse(store.delete_payment_method(method))

    def test_cannot_delete_payment_method_used_by_order(self):
        store.register_user(
            SimpleNamespace(id=107, username=None, first_name="Buyer")
        )

        album = store.add_album("Order Test", "Singer", 50)
        store.set_album_active(album, True)
        order = store.create_order(107, album)

        method = store.add_payment_method(
            "Used Method", "Holder", "123"
        )

        self.assertTrue(
            store.select_order_payment_method(order, method, 107)
        )
        self.assertFalse(store.delete_payment_method(method))

    def test_cannot_delete_payment_method_with_payment_history(self):
        store.register_user(
            SimpleNamespace(id=108, username=None, first_name="Buyer")
        )

        album = store.add_album("Payment Test", "Singer", 50)
        store.set_album_active(album, True)
        order = store.create_order(108, album)

        method = store.add_payment_method(
            "History Method", "Holder", "123"
        )

        self.assertTrue(
            store.save_payment(order, method, "receipt-file", 108)
        )
        self.assertFalse(store.delete_payment_method(method))

    def test_toggle_payment_method_active_status(self):
        method = store.add_payment_method(
            "Test Method", "Holder", "123"
        )

        self.assertTrue(store.set_payment_method_active(method, False))

        inactive = next(
            item for item in store.payment_methods_admin()
            if item["id"] == method
        )
        self.assertEqual(inactive["is_active"], 0)

        self.assertTrue(store.set_payment_method_active(method, True))

        active = next(
            item for item in store.payment_methods_admin()
            if item["id"] == method
        )
        self.assertEqual(active["is_active"], 1)


if __name__ == "__main__":
    unittest.main()
