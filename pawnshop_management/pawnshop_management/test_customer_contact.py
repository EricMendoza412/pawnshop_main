import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pawnshop_management import hooks
from pawnshop_management.pawnshop_management import customer_contact
from pawnshop_management.pawnshop_management.doc_events import sync_contact_mobile_to_customers
from pawnshop_management.pawnshop_management.patches.v1_0 import sync_customer_mobile_numbers as migration


class TestCustomerMobileSync(unittest.TestCase):
    """Exercise the update against real SQL tables without changing site records."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE `tabContact` (name TEXT PRIMARY KEY, mobile_no TEXT);
            CREATE TABLE `tabCustomer` (
                name TEXT PRIMARY KEY, customer_primary_contact TEXT,
                mobile_no TEXT, modified TEXT DEFAULT 'original'
            );
            INSERT INTO `tabContact` VALUES ('primary', '09123456789'), ('other', '09999999999');
            INSERT INTO `tabCustomer` (name, customer_primary_contact, mobile_no) VALUES
                ('first', 'primary', 'old'),
                ('shared', 'primary', 'older'),
                ('current', 'primary', '09123456789'),
                ('different-primary', 'other', 'stale'),
                ('no-primary', NULL, 'keep'),
                ('missing-contact', 'missing', 'keep');
        """)
        self.db.commit()
        api = patch.object(customer_contact, "frappe").start()
        self.addCleanup(patch.stopall)
        api.db.sql.side_effect = lambda query, values: self.db.execute(query.replace("%s", "?"), values)

    def numbers(self):
        return dict(self.db.execute("SELECT name, mobile_no FROM `tabCustomer`"))

    def test_contact_save_updates_only_customers_with_that_primary_contact(self):
        self.assertEqual(
            hooks.doc_events["Contact"]["on_update"],
            "pawnshop_management.pawnshop_management.doc_events.sync_contact_mobile_to_customers",
        )
        before = self.db.total_changes
        sync_contact_mobile_to_customers(SimpleNamespace(name="primary"), "on_update")
        self.assertEqual(self.db.total_changes - before, 2)
        self.assertEqual(self.numbers(), {
            "first": "09123456789", "shared": "09123456789", "current": "09123456789",
            "different-primary": "stale", "no-primary": "keep", "missing-contact": "keep",
        })
        self.assertEqual(self.db.execute("SELECT DISTINCT modified FROM `tabCustomer`").fetchall(), [("original",)])

    def test_clearing_primary_mobile_clears_customer_numbers(self):
        for empty in (None, ""):
            with self.subTest(empty=empty):
                self.db.execute("UPDATE `tabContact` SET mobile_no = ? WHERE name = 'primary'", (empty,))
                self.db.execute("UPDATE `tabCustomer` SET mobile_no = 'old' WHERE customer_primary_contact = 'primary'")
                sync_contact_mobile_to_customers(SimpleNamespace(name="primary"))
                for name in ("first", "shared", "current"):
                    self.assertEqual(self.numbers()[name], "")

    def test_patch_repairs_all_mismatches_and_is_idempotent(self):
        migration.execute()
        self.assertEqual(self.numbers()["different-primary"], "09999999999")
        self.assertEqual(self.numbers()["first"], "09123456789")
        self.assertEqual(self.numbers()["shared"], "09123456789")
        self.assertEqual(self.numbers()["no-primary"], "keep")
        self.assertEqual(self.numbers()["missing-contact"], "keep")
        before = self.db.total_changes
        migration.execute()
        self.assertEqual(self.db.total_changes, before)

    def test_sync_remains_in_callers_transaction(self):
        self.db.execute("UPDATE `tabContact` SET mobile_no = 'new' WHERE name = 'primary'")
        sync_contact_mobile_to_customers(SimpleNamespace(name="primary"))
        self.assertEqual(self.numbers()["first"], "new")
        self.db.rollback()
        self.assertEqual(self.numbers()["first"], "old")
        self.assertEqual(self.db.execute("SELECT mobile_no FROM `tabContact` WHERE name = 'primary'").fetchone()[0], "09123456789")

    def test_contact_name_is_parameterized(self):
        before = self.db.total_changes
        sync_contact_mobile_to_customers(SimpleNamespace(name="primary' OR 1=1 --"))
        self.assertEqual(self.db.total_changes, before)
