import os
import unittest
from unittest.mock import patch

from backend.agent.site_contacts import DEMO_INBOX_VARIABLE, find_site_contact


class DemoInboxTests(unittest.TestCase):
    def contact(self, inbox, site="Branch A"):
        with patch.dict(os.environ, {DEMO_INBOX_VARIABLE: inbox}):
            return find_site_contact(site)

    def test_default_is_test_address(self):
        self.assertEqual(self.contact(""), "branch-a@recallcraft.test")

    def test_inbox_receives_tagged_copy_per_site(self):
        self.assertEqual(self.contact("team@example.com"), "team+branch-a@example.com")
        self.assertEqual(self.contact("team@example.com", "Warehouse"), "team+warehouse@example.com")

    def test_unknown_site_stays_unknown(self):
        self.assertIsNone(self.contact("team@example.com", "Attacker Site"))

    def test_malformed_or_multiple_inboxes_are_ignored(self):
        for bad in ("not-an-address", "a@b.com,evil@x.com", "a@b.com evil@x.com",
                    "a@b.com\nBcc: evil@x.com", "a+b@c.com", "a..b@example.com",
                    ".team@example.com", "team.@example.com", "a@-bad.com", "a@bad-.com"):
            self.assertEqual(self.contact(bad), "branch-a@recallcraft.test", bad)


if __name__ == "__main__":
    unittest.main()
