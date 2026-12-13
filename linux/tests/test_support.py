import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'desktop'))
from support import HELP_NOW, requires_human_help


class SupportTests(unittest.TestCase):
    def test_direct_help_message_keeps_emergency_and_trusted_adult_guidance(self):
        self.assertTrue(requires_human_help('I don’t want to be alive'))
        self.assertIn('local emergency services', HELP_NOW)
        self.assertIn('trusted adult', HELP_NOW)
        self.assertFalse(requires_human_help('I feel guilty because I failed an exam'))
