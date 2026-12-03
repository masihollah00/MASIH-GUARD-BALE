import os
import tempfile
import unittest

import database
from enterprise_platform import (
    init_enterprise_db, tenant_upsert, member_role_set, has_permission,
    policy_set, policy_get, approval_request, approval_decide,
    incident_open, incident_update, list_incidents, record_event,
    queue_enqueue, queue_claim, queue_finish, usage_record, usage_snapshot,
    release_flag_set, release_flag_get, enterprise_snapshot, list_audit,
    feature_catalog,
)


class EnterprisePlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = os.path.join(self.temp.name, "enterprise.sqlite3")
        database.init_db()
        init_enterprise_db()

    def tearDown(self):
        database.DB_PATH = self.old_path
        self.temp.cleanup()

    def test_tenant_roles_and_policy_revisions_are_isolated(self):
        tenant_upsert("org-a", "سازمان الف")
        tenant_upsert("org-b", "سازمان ب")
        member_role_set("org-a", "admin-1", "admin", "owner")
        member_role_set("org-b", "viewer-1", "viewer", "owner")
        self.assertTrue(has_permission("org-a", "admin-1", "policy:write"))
        self.assertFalse(has_permission("org-b", "viewer-1", "policy:write"))
        self.assertEqual(policy_set("org-a", "moderation", {"links": "block"}, "admin-1"), 1)
        self.assertEqual(policy_set("org-a", "moderation", {"links": "review"}, "admin-1"), 2)
        self.assertEqual(policy_get("org-a", "moderation")["policy"]["links"], "review")
        self.assertIsNone(policy_get("org-b", "moderation"))

    def test_approval_requires_separate_authorized_approver(self):
        tenant_upsert("org-a", "سازمان الف")
        member_role_set("org-a", "requester", "operator", "owner")
        member_role_set("org-a", "approver", "admin", "owner")
        approval_id = approval_request("org-a", "requester", "release.enable", {"feature": "x"})
        with self.assertRaises(PermissionError):
            approval_decide(approval_id, "requester", "approved")
        self.assertTrue(approval_decide(approval_id, "approver", "approved", "تأیید شد"))
        with self.assertRaises(ValueError):
            approval_decide(approval_id, "approver", "rejected")

    def test_incident_lifecycle_and_audit(self):
        tenant_upsert("org-a", "سازمان الف")
        incident_id = incident_open("org-a", "high", "اختلال سرویس", "توضیح", "operator")
        incident_update(incident_id, "admin", "investigating", "operator")
        incident_update(incident_id, "admin", "resolved")
        self.assertEqual(list_incidents("org-a")[0]["status"], "resolved")
        self.assertGreaterEqual(len(list_audit("org-a")), 3)

    def test_queue_idempotency_claim_and_worker_ownership(self):
        tenant_upsert("org-a", "سازمان الف")
        first_id, created = queue_enqueue("org-a", "notifications", "send", {"text": "hello"}, "same-key", 10)
        second_id, created_again = queue_enqueue("org-a", "notifications", "send", {"text": "duplicate"}, "same-key", 10)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first_id, second_id)
        task_id = queue_claim("notifications", "worker-a")
        self.assertEqual(task_id, first_id)
        with self.assertRaises(PermissionError):
            queue_finish(task_id, "worker-b", True)
        queue_finish(task_id, "worker-a", True)
        self.assertIsNone(queue_claim("notifications", "worker-a"))

    def test_usage_release_flags_and_feature_catalog(self):
        tenant_upsert("org-a", "سازمان الف")
        usage_record("org-a", "messages", 12)
        usage_record("org-a", "messages", 8)
        self.assertEqual(usage_snapshot("org-a")["messages"]["total"], 20)
        release_flag_set("org-a", "new_panel", True, 25, "owner")
        self.assertEqual(release_flag_get("org-a", "new_panel"), {"enabled": True, "rollout_percent": 25})
        self.assertEqual(len(feature_catalog()), 50)
        snapshot = enterprise_snapshot("org-a")
        self.assertEqual(snapshot["tenants"], 1)
        self.assertEqual(snapshot["tenant_id"], "org-a")

    def test_event_record_is_persisted(self):
        tenant_upsert("org-a", "سازمان الف")
        event_id = record_event("org-a", "admin", "member.joined", {"member_id": "42"})
        self.assertGreater(event_id, 0)
        self.assertEqual(enterprise_snapshot("org-a")["events"], 1)


if __name__ == "__main__":
    unittest.main()
