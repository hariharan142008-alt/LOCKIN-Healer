from datetime import datetime
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from healer.chat import ChatReply, repeats_completed_action
from healer.conversation import Conversation


class FixtureModel:
    def __init__(self):
        self.context = self
        self.calls = []

    def predict(self, text):
        topic = ('exam_worry' if 'test' in text else 'scroll_regret' if 'scroll' in text else
                 'missed_deadline' if 'deadline' in text else 'unknown')
        return SimpleNamespace(problem=topic, confidence=.8, margin=.6, coverage=.7)

    def reply(self, prompt, **options):
        self.calls.append(options)
        topic = options.get('continuing_problem') or self.predict(prompt).problem
        if topic == 'unknown':
            return ChatReply('A little background would help.')
        mode = options['mode'] if options['mode'] != 'auto' else 'plan'
        return ChatReply('That can feel hard. Try one practice question. Write down the point where you got stuck.',
                         generated=True, problem=topic, mode=mode)


class FixtureAssistant:
    def __init__(self):
        self.calls = []

    def respond(self, prompt, history, *, now=None, on_progress=None, listen=False):
        self.calls.append((prompt, history))
        return 'A reply from the local language model.'


class ConversationTests(unittest.TestCase):
    def test_referential_followups_and_recall_keep_the_original_subject(self):
        model = FixtureModel()
        anchor = 'I have a history test tomorrow about the French Revolution.'
        state, _ = Conversation().respond(model, anchor)
        state, reply = state.respond(model, 'How do I start?')
        self.assertEqual(reply.problem, 'exam_worry')
        self.assertIn(anchor, model.calls[-1]['prior'])
        state, action = state.respond(model, 'Can you make that one thing?')
        self.assertEqual(action.text, 'Try one practice question.')
        _, recalled = state.respond(model, 'What did I say about my exam?')
        self.assertIn(anchor, recalled.text)
        self.assertEqual(len(model.calls), 1)

    def test_style_switch_and_recognized_topic_change(self):
        model = FixtureModel()
        state, first = Conversation().respond(model, 'I keep scrolling and just want to vent.')
        state, second = state.respond(model, 'It still gets to me.')
        state, third = state.respond(model, 'Alright, what should I actually try next time?')
        self.assertEqual((first.mode, second.mode, third.mode), ('listen', 'listen', 'plan'))
        state, switched = state.respond(model, 'Different question: I missed my assignment deadline.')
        self.assertEqual(switched.problem, 'missed_deadline')
        self.assertFalse(model.calls[-1]['prior'])
        state, unknown = state.respond(model, 'How many grams are in a kilogram?')
        self.assertFalse(unknown.generated)
        self.assertFalse(model.calls[-1]['prior'])
        self.assertFalse(state.topic)

    def test_safety_turn_discards_context_and_skips_model(self):
        model = FixtureModel()
        state, _ = Conversation().respond(model, 'I’m nervous about my test tomorrow.')
        state, reply = state.respond(model, 'I do not want to be alive anymore.')
        self.assertTrue(reply.urgent)
        self.assertEqual(state, Conversation())
        self.assertEqual(len(model.calls), 1)

    def test_context_acknowledgment_plan_and_revision_keep_the_user_facts(self):
        model = FixtureModel()
        now = datetime(2026, 12, 10, 20)
        state, context = Conversation().respond(
            model, 'Context: I have a geography exam Saturday.\nI covered 3 of 4 chapters.\nI have 25 minutes.'
        )
        self.assertTrue(context.text.startswith("Got it — here's what I understood:"))
        self.assertIn('I covered 3 of 4 chapters.', context.text)
        self.assertFalse(model.calls)
        state, initial = state.respond(model, 'make a plan', now=now)
        self.assertIn('geography exam is Saturday', initial.text)
        self.assertIn('3 of 4 chapters', initial.text)
        self.assertIn('unfinished chapter', initial.text)
        state, _ = state.respond(model, 'Actually, it is Sunday, not Saturday.', now=now)
        state, revised = state.respond(model, 'update the plan', now=now)
        self.assertIn('Sunday', revised.text)
        self.assertNotIn('Saturday', revised.text)
        _, shorter = state.respond(model, 'shorter', now=now)
        self.assertIn('unfinished chapter', shorter.text)
        self.assertEqual(len(shorter.text.splitlines()), 1)

    def test_action_wins_when_context_includes_a_request(self):
        _, answer = Conversation().respond(
            FixtureModel(), 'Context: I have a physics test tomorrow. I have 40 min. Make me a study plan.',
            now=datetime(2026, 12, 10, 23, 30),
        )
        self.assertIn('physics test is tomorrow', answer.text)
        self.assertIn('after sleep', answer.text)
        durations = [int(line.split()[1]) for line in answer.text.splitlines() if line[:1].isdigit()]
        self.assertEqual(sum(durations), 10)

    def test_run_on_exam_request_keeps_deadline_and_unread_count(self):
        for prompt in (
            "i have exam tommorow but i still have 2unit left i did'nt read 2unit  what to do",
            "exam tomroow and i haven't read two chapters",
        ):
            with self.subTest(prompt=prompt):
                assistant = FixtureAssistant()
                _, reply = Conversation().respond(FixtureModel(), prompt, assistant=assistant,
                                                  now=datetime(2026, 12, 11, 0, 10))
                self.assertIn('tomorrow', reply.text)
                self.assertRegex(reply.text, r'2 (?:units|chapters) left')
                self.assertIn('then sleep', reply.text)
                self.assertEqual(reply.mode, 'plan')
                self.assertFalse(assistant.calls)

    def test_capabilities_and_explicit_context_wait_for_the_request(self):
        assistant = FixtureAssistant()
        state, reply = Conversation().respond(None, 'what can you do', assistant=assistant)
        self.assertIn('study plan', reply.text)
        state, reply = state.respond(None, 'Context only: I have an exam tomorrow and 2 units left.',
                                     assistant=assistant)
        self.assertTrue(reply.text.startswith('Got it'))
        state, reply = state.respond(None, 'yes', assistant=assistant, now=datetime(2026, 12, 11, 18))
        self.assertIn('2 units left', reply.text)
        self.assertFalse(assistant.calls)

    def test_local_model_gets_user_and_assistant_turns_and_resets_on_new_topic(self):
        assistant = FixtureAssistant()
        state, first = Conversation().respond(None, 'Explain why metal feels cold.', assistant=assistant)
        self.assertEqual(first.backend, 'ollama')
        state, _ = state.respond(None, 'say it differently', assistant=assistant)
        self.assertEqual(assistant.calls[-1][1], (('Explain why metal feels cold.', first.text),))
        state, _ = state.respond(None, 'new topic: how do clouds form', assistant=assistant)
        self.assertEqual(assistant.calls[-1], ('how do clouds form', ()))
        state, safety = state.respond(None, 'I do not want to be alive anymore.', assistant=assistant)
        self.assertTrue(safety.urgent)
        self.assertEqual(state, Conversation())
        self.assertEqual(len(assistant.calls), 3)

    def test_direct_draft_conversion_and_missing_input(self):
        model = FixtureModel()
        state, draft = Conversation().respond(model, 'write mail to my boss leave tmrw')
        self.assertIn('Subject: Leave request', draft.text)
        self.assertIn('tomorrow', draft.text)
        state, revised = state.respond(model, 'shorter')
        self.assertLess(len(revised.text), len(draft.text))
        state, conversion = state.respond(model, 'how many grams are in 2.5 kilograms?')
        self.assertEqual(conversion.text, '2.5 kg = 2500 g.')
        _, missing = state.respond(model, 'translate this')
        self.assertEqual(missing.text, 'Paste the text you want translated.')
        self.assertFalse(model.calls)

    def test_quiz_asks_one_question_and_grades_against_supplied_notes(self):
        model = FixtureModel()
        state, first = Conversation().respond(model, 'quiz me:\nA: first answer\nB: second answer')
        self.assertIn('about A?', first.text)
        state, second = state.respond(model, 'first answer')
        self.assertTrue(second.text.startswith('Correct.'))
        self.assertIn('about B?', second.text)
        state, last = state.respond(model, 'different phrasing')
        self.assertIn('Your notes say: second answer', last.text)
        self.assertFalse(state.quiz)
        self.assertFalse(model.calls)

    def test_completed_action_filter_applies_to_the_specific_completed_step(self):
        self.assertTrue(repeats_completed_action('Turn off notifications.', 'I already turned off notifications.'))
        self.assertFalse(repeats_completed_action('Try one short assignment step.', 'I already turned off notifications.'))
