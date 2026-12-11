import unittest

from app import app
from transcribe_whisper import WHISPER_AVAILABLE


class EngineAvailabilityTest(unittest.TestCase):
    def test_health_reports_whether_whisper_can_be_used(self):
        response = app.test_client().get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertIs(response.get_json()['whisper_available'], WHISPER_AVAILABLE)
