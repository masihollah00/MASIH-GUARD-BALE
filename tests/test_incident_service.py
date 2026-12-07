import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from incident_service import record_incident, recent_incidents


class IncidentServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch("database.DB_PATH", Path(self.temp.name) / "incidents.sqlite3")
        self.db_patch.start()
        database.init_db()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_incident_reference_is_persisted_and_searchable(self):
        try:
            raise RuntimeError("private diagnostic detail")
        except RuntimeError as exc:
            reference = record_incident("unit_test", exc, chat_id="-100", actor_id="7")
        report = recent_incidents()
        self.assertIn(reference, report)
        self.assertIn("unit_test", report)
        self.assertNotIn("private diagnostic detail", report)


if __name__ == "__main__":
    unittest.main()
