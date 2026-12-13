from contextlib import contextmanager
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from healer.local_assistant import LocalAssistant, clean_reply, quiz_question, stream_reply


class LocalAssistantTests(unittest.TestCase):
    def test_discovery_uses_installed_local_models_only(self):
        with patch('healer.local_assistant.request_json', return_value={'models': [
            {'name': 'qwen3:8b', 'remote_host': 'https://example.test'},
            {'name': 'qwen2.5:3b'},
        ]}):
            self.assertEqual(LocalAssistant.discover().model, 'qwen2.5:3b')

    def test_stream_exposes_answer_text_without_reasoning_or_incomplete_reply(self):
        items = [
            {'message': {'thinking': 'internal'}, 'done': False},
            {'message': {'content': 'One '}, 'done': False},
            {'message': {'content': 'answer.'}, 'done': True},
        ]

        @contextmanager
        def local_response(*args, **kwargs):
            yield io.BytesIO(b''.join(json.dumps(item).encode() + b'\n' for item in items))

        progress = []
        with patch('healer.local_assistant.local_response', local_response):
            self.assertEqual(stream_reply({}, progress.append), 'One answer.')
            self.assertTrue(progress)
            self.assertNotIn('internal', ''.join(progress))
            items.pop()
            self.assertIsNone(stream_reply({}, None))

    def test_quiz_and_listening_constrain_generated_followups(self):
        self.assertEqual(quiz_question('Sure!\n1. What is diffusion?\n2. What is osmosis?'),
                         'What is diffusion?')
        self.assertEqual(clean_reply('Understood. The unanswered messages are weighing on you. Could you say more?',
                                     listen=True), 'The unanswered messages are weighing on you.')
        self.assertEqual(clean_reply('The metal conducts heat away faster.\n\nWould you like more examples?'),
                         'The metal conducts heat away faster.')


if __name__ == '__main__':
    unittest.main()
