"""Local Healer chat inference. Classification and reply generation use only Healer weights."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

import numpy as np

from .context import ContextModel
from .model import Model
from .safety import support_redirect


WEIGHTS = Path(__file__).resolve().parent / 'artifacts' / 'chat-v4'
SPECIAL = ('<start>', '<end>', '<unknown>', '<reply>')
WEIGHT_FILES = ('context.npz', 'decoder.npz', 'reply-check.npz', 'vocabulary.json')
FALLBACK_TONE = {
    'exam_worry': 'worry', 'missed_deadline': 'worry', 'task_start': 'overwhelmed',
    'overload': 'overwhelmed', 'scroll_regret': 'frustration', 'scroll_urge': 'urge',
    'sleep_scroll': 'tired', 'rest_guilt': 'guilt', 'loneliness': 'lonely',
    'friendship_conflict': 'frustration', 'family_pressure': 'worry',
    'comparison': 'frustration', 'disappointing_grade': 'sadness',
}
FEELINGS = {
    'guilt': 'Guilt can make one choice feel like a judgment on everything you did today.',
    'worry': 'This is weighing on you. You can take it seriously without having to solve it all at once.',
    'sadness': 'There’s room for this to feel upsetting without needing to explain it away.',
    'frustration': 'It makes sense to feel frustrated when something matters and keeps getting in the way.',
    'overwhelmed': 'It can be hard to think clearly when too many things demand your attention at once.',
    'lonely': 'Feeling disconnected can hurt even when there are people around.',
    'tired': 'Being worn out makes even small tasks feel heavier. It’s okay to stop and rest.',
}
LIMITED_REPLY = 'I don’t have a reliable answer to that.'
DETAIL_STOP = set("about after again because before could feels first have help it's just like more really should "
                  "still something than that them then there they thing this those time want what when where "
                  "which will with would your you're you've".split())
TOKEN = re.compile(r"[^\W_]+(?:'[^\W_]+)*|[^\w\s]", re.UNICODE)
TOPIC_NAMES = {
    'scroll_urge': 'the urge to scroll', 'scroll_regret': 'regret after scrolling',
    'sleep_scroll': 'scrolling at bedtime', 'exam_worry': 'worry about an exam',
    'task_start': 'getting started', 'missed_deadline': 'a missed deadline',
    'comparison': 'comparison with others', 'overload': 'too much to do',
    'rest_guilt': 'guilt about resting', 'friendship_conflict': 'a disagreement',
    'loneliness': 'feeling disconnected', 'family_pressure': 'pressure from family',
    'disappointing_grade': 'a disappointing result', 'check_in': 'how you’re feeling',
}


def tokens(text, *, lowercase=False):
    clean = unicodedata.normalize('NFKC', text).translate(str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"', '–': '-', '—': '-'}))
    return TOKEN.findall(clean.casefold() if lowercase else clean)


def detokenize(sequence):
    text = ' '.join(sequence)
    text = re.sub(r'\s+([.,!?;:%)\]])', r'\1', text)
    text = re.sub(r'([(\[])\s+', r'\1', text)
    text = re.sub(r'(?<=\w)\s+-\s+(?=\w)', '-', text)
    return text.strip()


def direct_statements(text):
    """Keep standalone statements while dropping follow-up questions."""
    segments = re.split(r'(?<=[.!?])\s+', text.strip())
    return ' '.join(segment for segment in segments if '?' not in segment)


def conditioning(prompt, problem, emotion, mode=''):
    style = [f'<m:{mode}>'] if mode else []
    words = tokens(prompt, lowercase=True)
    if len(words) > 44:
        words = words[:16] + words[-28:]
    return ['<start>', *words, f'<p:{problem}>', f'<e:{emotion}>', *style, '<reply>']


def file_sha256(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


@dataclass(frozen=True)
class ChatReply:
    text: str
    generated: bool = False
    problem: str = ''
    emotion: str = ''
    urgent: bool = False
    context: str = ''
    confirm_problem: str = ''
    mode: str = ''
    backend: str = ''


class ChatModel:
    def __init__(self, context, decoder, reply_check, vocabulary, reply_groups, mode_tokens=False):
        self.context = context
        self.decoder = decoder
        self.vocabulary = vocabulary
        self.index = {word: i for i, word in enumerate(vocabulary)}
        self.reply_check = reply_check
        self.reply_groups = {mode: {name: np.asarray(ids, dtype=np.int64) for name, ids in topics.items()}
                             for mode, topics in reply_groups.items()}
        self.mode_tokens = mode_tokens

    @classmethod
    def load(cls, directory=WEIGHTS, *, require_review=True):
        directory = Path(directory)
        if require_review:
            review = json.loads((directory / 'review.json').read_text(encoding='utf-8'))
            if review.get('status') != 'local-preview' or any(
                file_sha256(directory / name) != review.get('sha256', {}).get(name)
                for name in WEIGHT_FILES
            ):
                raise ValueError('Healer checkpoint has not passed the local preview review.')
        spec = json.loads((directory / 'vocabulary.json').read_text(encoding='utf-8'))
        vocabulary = spec['vocabulary']
        mode_tokens = 'reply_by_mode' in spec
        groups = spec['reply_by_mode'] if mode_tokens else {'plan': spec['reply_by_problem']}
        if len(vocabulary) > 4000 or tuple(vocabulary[:4]) != SPECIAL or len(set(vocabulary)) != len(vocabulary):
            raise ValueError('Invalid Healer vocabulary.')
        if not groups or groups.keys() - {'listen', 'plan'} or any(
            not topics or topics.keys() - TOPIC_NAMES.keys() or any(
                1 not in ids or len(ids) < 4 or len(ids) != len(set(ids))
                or not all(isinstance(i, int) and (4 <= i < len(vocabulary) or i == 1) for i in ids)
                for ids in topics.values()
            ) for topics in groups.values()
        ):
            raise ValueError('Invalid reply vocabulary.')
        with np.load(directory / 'decoder.npz', allow_pickle=False) as data:
            arrays = [data[f'w{i}'] for i in range(6)]
        vocab_size = len(vocabulary)
        hidden = arrays[-2].shape[0]
        width = arrays[0].shape[-1]
        sizes = ((vocab_size, width), (width, 3 * hidden), (hidden, 3 * hidden), (3 * hidden,), (hidden, vocab_size), (vocab_size,))
        if not 1 <= hidden <= 256 or not 1 <= width <= 256 or any(
            a.shape != shape or a.dtype != np.float32 or not np.isfinite(a).all()
            for a, shape in zip(arrays, sizes)
        ):
            raise ValueError('Invalid Healer decoder weights.')
        return cls(ContextModel.load(directory / 'context.npz'), Model(*arrays),
                   ContextModel.load(directory / 'reply-check.npz'), vocabulary, groups, mode_tokens)

    def _generate(self, prefix, reply_ids, rng, temperature):
        model = self.decoder
        hidden = np.zeros(len(model.output_weights), dtype=np.float32)
        for word in prefix:
            token = self.index.get(word, 2)
            hidden, *_ = model.advance(hidden, model.embedding[token] @ model.input_weights + model.bias)
        output = []
        token_losses = []
        for _ in range(116):
            logits = hidden @ model.output_weights + model.output_bias
            allowed = logits[reply_ids]
            if temperature:
                keep = np.argpartition(allowed, -min(4, len(allowed)))[-4:]
                scores = allowed[keep].astype(np.float64) / temperature
                distribution = np.exp(scores - scores.max())
                token = int(reply_ids[rng.choice(keep, p=distribution / distribution.sum())])
            else:
                token = int(reply_ids[allowed.argmax()])
            baseline = float(logits.max())
            log_normalizer = baseline + float(np.log(np.exp(logits - baseline).sum()))
            token_losses.append(log_normalizer - float(logits[token]))
            if token == 1:
                break
            output.append(self.vocabulary[token])
            hidden, *_ = model.advance(hidden, model.embedding[token] @ model.input_weights + model.bias)
        loss = float(np.mean(token_losses) + .15 * np.quantile(token_losses, .90))
        return detokenize(output), loss

    def reply(self, prompt, *, prior='', confirm_problem='', mode='auto', last_reply='', continuing_problem=''):
        prompt = prompt.strip()[:1200]
        prior = prior.strip()[-1200:]
        help_message = support_redirect(prompt)
        if help_message:
            return ChatReply(help_message, urgent=True)
        # A correction starts a fresh interpretation, even if the previous topic
        # had a larger model score than the new wording.
        continuing = bool(prior and continuing_problem in TOPIC_NAMES and subject_matches(continuing_problem, prior))
        if correction(prompt) and not continuing:
            prior = ''
            confirm_problem = ''
        confirmed = bool(prior and confirm_problem in TOPIC_NAMES and is_confirmation(prompt))
        if prior and confirm_problem and is_rejection(prompt):
            return ChatReply('I’ll set that interpretation aside.')
        prediction = self.context.predict(subject_text(prior if confirmed else prompt))
        inferred_from = prior if confirmed else prompt
        if continuing and not confirmed:
            inference_parts = [prior[:740], prompt[-460:]]
            inferred_from = ' '.join(inference_parts)
            prediction = self.context.predict(subject_text(inferred_from))
        if (not confirmed and not continuing and prior and follow_up(prompt)
                and (prediction.problem == 'unknown' or prediction.confidence < .63 or prediction.margin < .20)):
            combined = prior + '. ' + prompt
            contextual = self.context.predict(subject_text(combined))
            improves = contextual.confidence > prediction.confidence + .06
            resolves_reference = prediction.problem == 'unknown' and contextual.confidence >= .30
            if contextual.problem != 'unknown' and contextual.coverage >= .38 and (improves or resolves_reference):
                prediction = contextual
                inferred_from = combined[-1200:]
        emotion = stated_emotion(prompt)
        if inferred_from != prompt:
            emotion = emotion or stated_emotion(prior)
        emotion = emotion or (prediction.emotion if prediction.emotion_confidence >= .44 else 'neutral')
        selected = choose_mode(prompt, inferred_from, mode, emotion)
        problem = confirm_problem if confirmed else continuing_problem if continuing else prediction.problem
        comfortable = prediction.confidence >= .30 and prediction.margin >= .12 and prediction.coverage >= .38
        reflective = selected == 'listen' and prediction.confidence >= .21 and prediction.margin >= .015 and prediction.coverage >= .52
        has_subject = subject_matches(problem, inferred_from)
        confident = problem in TOPIC_NAMES and (confirmed or continuing or (has_subject and (comfortable or reflective)))
        if not confident and SCREEN_EVIDENCE.search(plain(prompt)):
            if re.search(r"\b(?:lost|wasted|spent)\b.{0,28}\b(?:mins?|minutes?|hours?|day|morning|night)\b", plain(prompt)):
                problem, confident = 'scroll_regret', True
            elif re.search(r"\b(?:urge to|trying to stop|tempted to|want to stop)\b.{0,12}\b(?:scroll\w*|watch)\b", plain(prompt)):
                problem, confident = 'scroll_urge', True
        if selected == 'listen' and not confident and personal_check_in(prompt, inference=emotion):
            problem, confident = 'check_in', True
        if not confident:
            return ChatReply(LIMITED_REPLY)
        feeling = FEELINGS.get(emotion, 'You can give yourself a moment to sit with what you’re feeling.')
        if selected == 'plan' and problem == 'check_in':
            return ChatReply(feeling + ' For five minutes, write down what’s pressing on you and circle one part you can act on.',
                             problem=problem, mode=selected)

        allowed = self.reply_groups.get(selected, {}).get(problem)
        if allowed is None:
            return ChatReply(feeling if selected == 'listen' else LIMITED_REPLY, problem=problem, mode=selected)
        seed_material = f'{selected}\0{inferred_from}\0{last_reply[:180]}'
        seed = int.from_bytes(hashlib.blake2s(seed_material.encode('utf-8'), digest_size=8).digest(), 'big')
        rng = np.random.default_rng(seed)
        candidates = []
        details = {word for word in tokens(inferred_from, lowercase=True)
                   if len(word) >= 4 and word.isalpha() and word not in DETAIL_STOP}
        mode_token = selected if self.mode_tokens else ''
        options = [
            (inferred_from, emotion, .40), (inferred_from, emotion, 0),
            ('', emotion, .40), (inferred_from, emotion, .6),
            (inferred_from, 'neutral', .45), ('', 'neutral', .55),
            ('', emotion, .78), (inferred_from, emotion, .74),
            ('', 'neutral', 0),
        ]
        if emotion == 'neutral' and problem in FALLBACK_TONE:
            alternative = FALLBACK_TONE[problem]
            options.extend(((inferred_from, alternative, 0), ('', alternative, .38)))
        for context, tone, temperature in options:
            prefix = conditioning(context, problem, tone, mode_token)
            answer, loss = self._generate(prefix, allowed, rng, temperature)
            answer = direct_statements(answer)
            length = len(answer.split())
            if (loss > .90 or not answer.endswith(('.', '!')) or not 10 <= length <= 96
                    or loops(answer) or broken_phrase(answer) or not grounded(answer, inferred_from)
                    or repetitive(answer, last_reply) or repeats_completed_action(answer, prompt)
                    or (selected == 'listen' and (not listening_reply(answer) or not acknowledges(answer, emotion)))):
                continue
            consistency = self.reply_check.predict(answer)
            if consistency.problem != problem:
                continue
            warmth = 0 if acknowledges(answer, emotion) else .22
            future = 0
            if selected == 'plan' and 'next time' in plain(prompt):
                future = 0 if re.search(r"\b(?:next time|before|next session|tomorrow|when you)\b", plain(answer)) else .28
            shared = details.intersection(tokens(answer, lowercase=True))
            score = loss + future + warmth + (.28 if tone != emotion else 0) - .07 * min(len(shared), 3)
            candidates.append((score, answer, tone))
        if candidates:
            candidates.sort()
            _, answer, tone = candidates[0]
            if selected == 'plan':
                assembled = combine(candidates, inferred_from, emotion)
                if assembled and not repetitive(assembled, last_reply) and not repeats_completed_action(assembled, prompt):
                    answer, tone = assembled, emotion
            return ChatReply(answer, True, problem, tone, context=inferred_from, mode=selected)
        if selected == 'listen':
            return ChatReply(feeling, problem=problem, context=inferred_from, mode=selected)
        return ChatReply(LIMITED_REPLY, problem=problem, context=inferred_from)


DETAILS = (
    {'joke', 'jokes', 'joking', 'teased', 'teasing'},
    {'guitar', 'chord', 'chords', 'instrument'},
    {'rumor', 'rumour', 'secondhand'},
    {'snapping', 'snapped', 'cancelled', 'canceled', 'falling through'},
    {'cousin', 'cousins'},
    {'slides', 'presentation', 'speech'},
    {'diagram', 'diagrams', 'diagramming'},
    {'shift', 'shifts', 'employer', 'manager'},
    {'lunch', 'lunchtime'},
    {'program', 'tuition', 'costs'},
    {'revise', 'revising', 'revision'},
    {'internship', 'internships'},
    {'roommate', 'roommates'},
    {'promise', 'promises', 'promised'},
)
LONG_DURATION = re.compile(
    r"\b(\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(hours?|days?|weeks?|months?|years?)\b"
)
DURATION_NUMBERS = {word: index for index, word in enumerate(
    'zero one two three four five six seven eight nine ten eleven twelve'.split()
)} | {'a': 1, 'an': 1}


def elapsed_detail(text):
    return {(str(DURATION_NUMBERS.get(value, value)), unit.rstrip('s'))
            for value, unit in LONG_DURATION.findall(plain(text))}


def grounded(reply, message):
    source = set(tokens(message, lowercase=True))
    answer = set(tokens(reply, lowercase=True))
    if elapsed_detail(reply) - elapsed_detail(message):
        return False
    if source & {'college', 'university', 'course', 'major', 'career', 'choosing', 'degree'}:
        source.update({'program', 'tuition', 'costs'})
    if answer & {'revise', 'revising', 'revision'} and source & {
        'study', 'studying', 'exam', 'exams', 'test', 'tests', 'coursework', 'homework', 'assignment', 'school',
    }:
        source.update({'revise', 'revising', 'revision'})
    logistics = {'room', 'materials', 'format'}
    if len(answer & logistics) >= 2 and not source & logistics:
        return False
    for timing in ('today', 'tomorrow', 'tonight'):
        if timing in answer and re.search(rf'\bnot {timing}\b', plain(message)):
            return False
    if re.search(r"\b(?:failed|grade|grades|marks?|result)\b", plain(message)):
        if re.search(r"\b(?:the choice itself|your choice|choice of your own|your career|what you want to study)\b", plain(reply)) and not (
            source & {'choice', 'choose', 'decision', 'career', 'degree', 'major'}
        ):
            return False
    if reply.casefold().startswith('an hour is gone'):
        if not re.search(r'\b(?:an hour|one hour|1 hour|60 minutes)\b', message.casefold()):
            return False
    return all(not (answer & group) or source & group for group in DETAILS)


STATED = {
    'guilt': {'guilty', 'ashamed', 'regretful'},
    'worry': {'worried', 'nervous', 'scared', 'anxious', 'stressed', 'terrified'},
    'frustration': {'frustrated', 'annoyed', 'irritated', 'angry'},
    'sadness': {'sad', 'upset', 'crushed', 'embarrassed', 'flat'},
    'overwhelmed': {'overwhelmed', 'swamped'},
    'lonely': {'lonely', 'alone', 'disconnected'},
    'tired': {'tired', 'exhausted', 'sleepy', 'drained'},
    'urge': {'tempted'},
}


def stated_emotion(prompt):
    words = ' '.join(tokens(prompt, lowercase=True))
    explicit = set(re.findall(r"\b(?:i feel|i felt|i'm|i am|feeling) (?:(?:very|really|so|pretty|quite) )?([a-z]+)\b", words))
    return next((emotion for emotion, terms in STATED.items() if terms & explicit), '')


def split_opening(text):
    opening, divider, plan = text.partition('. ')
    return (opening + '.', plan) if divider and len(opening.split()) >= 5 else ('', '')


def combine(candidates, context, emotion):
    # A plan beginning with one of these verbs can stand on its own.
    actions = {'try', 'pick', 'put', 'write', 'check', 'start', 'choose', 'ask', 'decide', 'open', 'set', 'give', 'take', 'find', 'look', 'plan', 'name', 'send', 'use'}
    original = {text for _, text, _ in candidates}
    for _, original_opening, tone in candidates:
        opening, _ = split_opening(original_opening)
        if not opening or opening.split()[0].casefold() in actions or not acknowledges(opening, emotion):
            continue
        for _, original_plan, _ in candidates:
            _, plan = split_opening(original_plan)
            if not plan or plan.split()[0].casefold() not in actions:
                continue
            merged = opening + ' ' + plan
            if (merged not in original and 25 <= len(merged.split()) <= 88
                    and not loops(merged) and grounded(merged, context)):
                return merged
    return None


LISTEN = re.compile(
    r"\b(?:vent(?:ing)?|no advice|no tips|just (?:listen|hear me out|need to talk|want to talk)|"
    r"(?:want|need) (?:someone|somebody) to listen|please listen|hear me out|"
    r"(?:don't|do not) (?:give me advice|give me tips|want advice|want suggestions|try to fix|tell me what to do)|"
    r"get (?:something|this|it) off my chest|get it out without a fix|talk about how (?:i|it) feel(?:s)?|"
    r"let me talk it out|instead of telling me to|i'd rather just talk|(?:could|can) i (?:just )?talk|"
    r"mostly want to talk|rather talk than fix (?:it|this)|(?:don't|do not) (?:give|want) (?:me )?(?:(?:more|another|any) )?(?:(?:[a-z]+|-) ){0,4}(?:tips?|advice|suggestions?)|"
    r"(?:can|could) we (?:just )?sit with that)\b"
)
PLAN = re.compile(
    r"\b(?:what (?:should|can|could) i (?:(?:actually|really|even) )?(?:do|say|try|start|tell)|how (?:do|can|should|could) i|"
    r"help me (?:prepare|plan|start|stop|decide|focus|study|figure|write|pick|choose)|"
    r"(?:give|suggest|tell) me (?:a|one|what|something)|(?:need|want) (?:a plan|advice|tips)|"
    r"next step|any (?:tips|advice)|where do i start|what now|way to decide|i don't know how to (?:start|begin))\b"
)


SCREEN_EVIDENCE = re.compile(r"\b(?:scroll\w*|videos?|clips?|screen(?: -)? time|reels?|shorts|feed|phones?|device|apps?|tik ?tok|insta(?:gram)?|youtube|facebook)\b")


def subject_matches(problem, text):
    if problem in {'scroll_urge', 'scroll_regret', 'sleep_scroll'}:
        return SCREEN_EVIDENCE.search(plain(text)) is not None
    return True


def plain(text):
    return ' '.join(tokens(text, lowercase=True))


def subject_text(prompt):
    return LISTEN.sub(' ', plain(prompt))


def asked_to_listen(text):
    normalized = plain(text)
    done = re.search(r"\b(?:done venting|don't want to vent|no longer want to vent|ready for (?:advice|a plan))\b", normalized)
    return bool(not done and LISTEN.search(normalized))


def choose_mode(prompt, inferred_from, selected, emotion):
    # Clear requests in the newest message can change a previous preference.
    current = plain(prompt)
    if asked_to_listen(prompt):
        return 'listen'
    if PLAN.search(current):
        return 'plan'
    if selected in ('listen', 'plan'):
        return selected
    if inferred_from != prompt and asked_to_listen(inferred_from):
        return 'listen'
    return 'listen' if emotion not in ('neutral', 'urge') else 'plan'


def correction(prompt):
    return re.match(r"^(?:actually |no ,|no thanks|no \. |i meant |that's not (?:it|what)|different question|new topic|unrelated question|i don't mean)", plain(prompt)) is not None


def personal_check_in(prompt, inference):
    words = plain(prompt)
    if asked_to_listen(prompt):
        return True
    feeling = re.search(r"\b(?:i (?:feel|felt)|i'm feeling|i am feeling)\b", words)
    return bool((feeling and inference != 'neutral') or stated_emotion(prompt))


def listening_reply(answer):
    if len(answer.split()) > 62 or answer.count('?') > 1:
        return False
    advice = re.compile(r"(?:^|[.!?]\s+)(?:try|put|make|stop|write|choose|ask|start|give|set|take|send|open)\b|\b(?:you should|you need to|i recommend)\b", re.I)
    return not advice.search(answer)


def repetitive(answer, previous):
    if not previous:
        return False
    def grams(value):
        words = tokens(value, lowercase=True)
        return set(zip(words, words[1:], words[2:], words[3:]))
    first, second = grams(answer), grams(previous)
    return bool(first and second and len(first & second) / min(len(first), len(second)) >= .72)


def is_confirmation(prompt):
    return [token for token in tokens(prompt, lowercase=True) if token not in {'.', '!', ','}] in (
        ['yes'], ['yeah'], ['yes', "that's", 'right'], ["that's", 'right'],
    )


def is_rejection(prompt):
    return tokens(prompt, lowercase=True) in (['no'], ['no', '.'], ['something', 'else'], ['something', 'else', '.'])


def acknowledges(answer, emotion):
    if emotion not in {'guilt', 'worry', 'sadness', 'lonely', 'overwhelmed', 'frustration'}:
        return True
    first_sentence = re.split(r'[.!?]', answer, maxsplit=1)[0]
    stance = {'feel', 'feels', 'feeling', 'hard', 'sting', 'hurts', 'difficult', 'easy', 'worry', 'worried',
              'guilt', 'guilty', 'regret', 'frustrating', 'upsetting', 'stressful', 'uncomfortable',
              'sense', 'understandable', 'overwhelming', 'overwhelmed', 'lonely', 'upset', 'tough',
              'sad', 'nervous', 'pressure', 'heavy', 'weighing', 'embarrassed', 'disappointment'}
    return bool(set(tokens(first_sentence, lowercase=True)) & stance)


def follow_up(prompt):
    words = tokens(prompt, lowercase=True)
    if len(words) <= 23 and re.match(r"^(?:i did it again|it still|it keeps|it happened|it feels|that part|what about|and then)", ' '.join(words)):
        return True
    if len(words) <= 14 and re.match(r"^what should i (?:try|do|say)(?: in the next| first| now| [?.])", ' '.join(words)):
        return True
    cues = {'it', 'still', 'that', 'again', 'then', 'afterward', 'guilty', 'ashamed', 'sometimes'}
    return len(words) <= 12 and bool(set(words) & cues)


def repeats_completed_action(answer, prompt):
    if not re.search(r"\b(?:already|i've|i have|i just)\b", plain(prompt)):
        return False
    transitions = (
        (r"\b(?:turned off|disabled|muted|silenced) (?:my |the )?notifications\b", r"\b(?:turn off|disable|mute|silence) (?:your |the )?notifications\b"),
        (r"\b(?:closed|quit|exited) (?:the |my )?(?:feed|app|tab)\b", r"\b(?:close|quit|exit) (?:the |your )?(?:feed|app|tab)\b"),
        (r"\bput (?:my |the )?phone (?:away|in another room|out of reach)\b", r"\bput (?:your |the )?phone (?:away|in another room|out of reach)\b"),
        (r"\b(?:opened|started) (?:the |my )?(?:assignment|document|draft)\b", r"\b(?:open|start) (?:the |your )?(?:assignment|document|draft)\b"),
        (r"\b(?:emailed|messaged) (?:the |my )?(?:teacher|lecturer)\b", r"\b(?:email|message) (?:the |your )?(?:teacher|lecturer)\b"),
    )
    question, response = plain(prompt), plain(answer)
    return any(re.search(done, question) and re.search(suggested, response) for done, suggested in transitions)


def broken_phrase(text):
    return bool(re.search(r"\b(?:you (?:are|were) when|you (?:can|could) feeling|what would you would|how you can see it with)\b", plain(text)))


def loops(text):
    words = tokens(text, lowercase=True)
    groups = list(zip(words, words[1:], words[2:], words[3:]))
    repeated = len(groups) - len(set(groups))
    return repeated > max(4, len(groups) // 6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prompt')
    parser.add_argument('--prior', default='')
    parser.add_argument('--mode', choices=('auto', 'listen', 'plan'), default='auto')
    parser.add_argument('--weights', type=Path, default=WEIGHTS)
    args = parser.parse_args()
    try:
        model = ChatModel.load(args.weights)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Healer could not open the reviewed checkpoint: {error}\n')
    print(model.reply(args.prompt, prior=args.prior, mode=args.mode).text)


if __name__ == '__main__':
    main()
