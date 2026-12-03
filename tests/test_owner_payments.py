import tempfile
import unittest
from pathlib import Path

from owner_payments import (
    PLANS, create_request, decide_request, get_request, init_owner_payments_db,
)


class OwnerPaymentRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "payments.sqlite3"
        init_owner_payments_db(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_three_cash_plans(self):
        self.assertEqual([PLANS[i]["amount_toman"] for i in (1, 2, 3)], [30000, 60000, 90000])
        self.assertEqual([PLANS[i]["days"] for i in (1, 2, 3)], [30, 60, 90])

    def test_request_is_created_pending_and_can_be_approved_once(self):
        request_id = create_request(self.path, "user-1", "group-1", 2)
        row = get_request(self.path, request_id)
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["amount_toman"], 60000)
        self.assertTrue(decide_request(self.path, request_id, "owner-1", "approved", "verified"))
        self.assertFalse(decide_request(self.path, request_id, "owner-1", "approved"))
        self.assertEqual(get_request(self.path, request_id)["status"], "approved")

    def test_invalid_plan_rejected(self):
        with self.assertRaises(ValueError):
            create_request(self.path, "user-1", "group-1", 4)


if __name__ == "__main__":
    unittest.main()
