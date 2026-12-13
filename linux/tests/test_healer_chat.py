import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from healer.chat import ChatModel, grounded, is_confirmation


class HealerChatTests(unittest.TestCase):
    def test_urgent_message_never_calls_the_model(self):
        model = ChatModel(None, None, None, [], {})
        reply = model.reply('I want to hurt myself', prior='I am worried about exams')
        self.assertTrue(reply.urgent)
        self.assertFalse(reply.generated)
        self.assertIn('local emergency services', reply.text)

    def test_unstated_detail_is_rejected(self):
        self.assertFalse(grounded('Say that you want the jokes to stop.', 'I had an argument over a message.'))
        self.assertFalse(grounded('An hour is gone.', 'I watched for hours.'))
        self.assertFalse(grounded('Those two weeks of effort still count.', 'I lost two hours to reels.'))
        self.assertTrue(grounded('Those two weeks of effort still count.', 'I have made progress for 2 weeks.'))
        self.assertTrue(grounded('Say which jokes bothered you.', 'I had a fight about their joke.'))

    def test_confirmation_does_not_accept_an_unrelated_new_message(self):
        self.assertTrue(is_confirmation('Yes, that’s right.'))
        self.assertFalse(is_confirmation('Yes but I am really asking about my parents.'))

    def test_explicit_listening_request_takes_priority_over_mode_control(self):
        from healer.chat import choose_mode
        message = "I'm upset about scrolling. Please don't give me screen-time tips."
        self.assertEqual(choose_mode(message, message, 'plan', 'frustration'), 'listen')
        changed = "I'm done venting. Can you help me plan one step?"
        self.assertEqual(choose_mode(changed, message, 'listen', 'frustration'), 'plan')

    def test_follow_up_uses_a_reference_and_a_topic_change_clears_the_prior(self):
        from healer.chat import correction, follow_up
        self.assertTrue(follow_up('It still feels embarrassing. Could I talk about that bit first?'))
        self.assertFalse(follow_up('How many grams are in a kilogram?'))
        self.assertTrue(correction("Actually, I meant my grade."))

    def test_listening_and_repetition_filters(self):
        from healer.chat import listening_reply, repetitive
        answer = 'That sounds like a lot to hold at once. What part has stayed with you?'
        self.assertTrue(listening_reply(answer))
        self.assertFalse(listening_reply('Try putting the phone away for twenty minutes. What next?'))
        self.assertTrue(repetitive(answer, answer))
        self.assertFalse(repetitive(answer, 'Tell me how your exam felt.'))
