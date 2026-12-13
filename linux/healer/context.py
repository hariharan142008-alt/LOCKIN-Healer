"""Healer's supervised, randomly initialized problem and emotion encoder."""
from collections import Counter
from dataclasses import dataclass
import re
import unicodedata
import zlib

import numpy as np


_FEATURES = 1536
_HIDDEN = 64
_LIMIT = 2048
_WORDS = re.compile(r"[^\W_]+(?:'[^\W_]+)*", re.UNICODE)
_COMMON = frozenset('''a am an and are as at be been but by can could did do does
for from had has have he her here him his how i if in is it its just me my
of on or our she so than that the their them then there these they this those
to up us very was we were what when where which who why will with would you your'''.split())


@dataclass(frozen=True)
class Prediction:
    problem: str
    emotion: str
    confidence: float
    margin: float
    coverage: float
    emotion_confidence: float


def _tokens(text):
    normalized = unicodedata.normalize('NFKC', text[:_LIMIT]).casefold().replace('’', "'")
    return _WORDS.findall(normalized)


def _char_features(word):
    marked = '^' + word + '$'
    return {marked[i:i + n] for n in (3, 4) for i in range(len(marked) - n + 1)}


def _features(tokens):
    counts = Counter()
    for word in tokens:
        important = word not in _COMMON and not word.isdigit()
        counts['w:' + word] += 2.2 if important else 0.45
        if important:
            for part in sorted(_char_features(word)):
                counts['c:' + part] += 0.55 if len(part) == 3 else 0.42
    for first, second in zip(tokens, tokens[1:]):
        counts['b:' + first + ':' + second] += 0.75 if first not in _COMMON or second not in _COMMON else 0.25
    return counts


def _vector(tokens, dimension=_FEATURES):
    result = np.zeros(dimension, dtype=np.float32)
    for feature, strength in _features(tokens).items():
        identity = zlib.crc32(feature.encode('utf-8'))
        sign = -1.0 if identity & 0x80000000 else 1.0
        result[(identity & 0x7fffffff) % dimension] += sign * strength
    norm = float(np.linalg.norm(result))
    if norm > 0:
        result /= norm
    return result


def _softmax(logits):
    peak = logits - np.max(logits, axis=-1, keepdims=True)
    scores = np.exp(peak)
    return scores / scores.sum(axis=-1, keepdims=True)


class ContextModel:
    """One shared feature projection and two separately supervised output heads."""

    def __init__(self, weights, problems, emotions, words, examples):
        self.weights = tuple(weights)
        self.problems = tuple(problems)
        self.emotions = tuple(emotions)
        self.words = frozenset(words)
        self.examples = examples
        self._parts = frozenset(part for word in self.words for part in _char_features(word))

    def predict(self, text):
        tokens = _tokens(text)
        shared, shared_bias, problem_head, problem_bias, emotion_head, emotion_bias = self.weights
        vector = _vector(tokens, shared.shape[0])
        representation = np.tanh(vector @ shared + shared_bias)
        # A soft temperature counteracts the sharp logits from this small training set.
        problem_p = _softmax((representation @ problem_head + problem_bias) / 1.4)
        emotion_p = _softmax((representation @ emotion_head + emotion_bias) / 1.4)
        problem = int(np.argmax(problem_p))
        second = float(np.partition(problem_p, -2)[-2]) if len(problem_p) > 1 else 0.0
        emotion = int(np.argmax(emotion_p))
        if float(emotion_p[emotion]) < 0.28 and 'neutral' in self.emotions:
            emotion = self.emotions.index('neutral')

        # Known words, related spelling fragments, and nearest feature overlap are
        # evidence for coverage, separate from the classifier's chosen label.
        content = {word for word in tokens if word not in _COMMON and not word.isdigit()}
        if content:
            similarities = []
            for word in sorted(content):
                parts = _char_features(word)
                if word in self.words:
                    similarities.append(1.0)
                elif parts:
                    fraction = len(parts & self._parts) / len(parts)
                    similarities.append(0.75 * fraction ** 2)
                else:
                    similarities.append(0.0)
            lexical = sum(similarities) / len(similarities)
            nearest = float(np.clip((self.examples @ vector).max(), 0.0, 1.0))
            coverage = float(np.clip(.55 * lexical + .45 * nearest, 0.0, 1.0))
        else:
            coverage = 0.0

        return Prediction(
            self.problems[problem], self.emotions[emotion], float(problem_p[problem]),
            max(0.0, float(problem_p[problem]) - second), coverage, float(emotion_p[emotion]),
        )

    def save(self, path):
        # An open handle prevents NumPy from silently changing the caller's filename.
        with open(path, 'wb') as file:
            np.savez_compressed(
                file, problems=np.asarray(self.problems, dtype=str), emotions=np.asarray(self.emotions, dtype=str),
                words=np.asarray(sorted(self.words), dtype=str), examples=self.examples,
                **{f'w{i}': weight for i, weight in enumerate(self.weights)},
            )

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as data:
            weights = tuple(np.asarray(data[f'w{i}'], dtype=np.float32) for i in range(6))
            labels = []
            for field in ('problems', 'emotions', 'words'):
                array = data[field]
                if array.ndim != 1 or array.dtype.kind != 'U':
                    raise ValueError(f'Invalid {field} in Healer context checkpoint.')
                labels.append(array.tolist())
            problems, emotions, words = labels
            examples = np.asarray(data['examples'], dtype=np.float32)
        if not problems or not emotions or not words:
            raise ValueError('Healer context checkpoint is missing labels.')
        expected = ((_FEATURES, _HIDDEN), (_HIDDEN,), (_HIDDEN, len(problems)),
                    (len(problems),), (_HIDDEN, len(emotions)), (len(emotions),))
        if tuple(weight.shape for weight in weights) != expected:
            raise ValueError('Healer context checkpoint has invalid weight shapes.')
        if examples.ndim != 2 or not len(examples) or examples.shape[1] != _FEATURES:
            raise ValueError('Healer context checkpoint has invalid feature references.')
        if not all(np.isfinite(value).all() for value in (*weights, examples)):
            raise ValueError('Healer context checkpoint contains nonfinite weights.')
        return cls(weights, problems, emotions, words, examples)


def _balanced(indices, classes):
    counts = np.bincount(indices, minlength=classes).astype(np.float32)
    importance = counts[indices] ** -0.45
    return importance / importance.mean()


def fit(records, seed=70):
    """Train both heads with class-balanced cross entropy and seeded Adam."""
    records = list(records)
    if not records:
        raise ValueError('Healer needs labeled prompts to learn context.')
    problems = sorted({row['problem'] for row in records})
    emotions = sorted({row['emotion'] for row in records})
    problem_index = {label: index for index, label in enumerate(problems)}
    emotion_index = {label: index for index, label in enumerate(emotions)}
    prompts = [_tokens(row['prompt']) for row in records]
    if any(not prompt for prompt in prompts):
        raise ValueError('Healer context training requires nonempty prompts.')
    vectors = np.stack([_vector(words) for words in prompts])
    words = {word for prompt in prompts for word in prompt if word not in _COMMON and not word.isdigit()}
    if not words:
        raise ValueError('Healer context training requires content words.')
    p_indices = np.asarray([problem_index[row['problem']] for row in records])
    e_indices = np.asarray([emotion_index[row['emotion']] for row in records])
    p_targets = np.eye(len(problems), dtype=np.float32)[p_indices]
    e_targets = np.eye(len(emotions), dtype=np.float32)[e_indices]
    p_weights = _balanced(p_indices, len(problems))
    e_weights = _balanced(e_indices, len(emotions))

    rng = np.random.default_rng(seed)

    def normal(shape, scale):
        return rng.standard_normal(shape, dtype=np.float32) * np.float32(scale)

    weights = (
        normal((_FEATURES, _HIDDEN), .10), np.zeros(_HIDDEN, dtype=np.float32),
        normal((_HIDDEN, len(problems)), _HIDDEN ** -.5), np.zeros(len(problems), dtype=np.float32),
        normal((_HIDDEN, len(emotions)), _HIDDEN ** -.5), np.zeros(len(emotions), dtype=np.float32),
    )
    shared, shared_bias, problem_head, problem_bias, emotion_head, emotion_bias = weights
    means = [np.zeros_like(weight) for weight in weights]
    squares = [np.zeros_like(weight) for weight in weights]
    step = 0
    for epoch in range(175):
        order = rng.permutation(len(records))
        rate = .011 / (1.0 + epoch / 115)
        for offset in range(0, len(records), 24):
            batch = order[offset:offset + 24]
            x = vectors[batch]
            keep = rng.random(x.shape, dtype=np.float32) > .12
            x = x * keep / .88
            h = np.tanh(x @ shared + shared_bias)
            p = _softmax(h @ problem_head + problem_bias)
            e = _softmax(h @ emotion_head + emotion_bias)
            dp = (p - (.97 * p_targets[batch] + .03 / len(problems))) * p_weights[batch, None] / len(batch)
            de = (e - (.95 * e_targets[batch] + .05 / len(emotions))) * e_weights[batch, None] * .55 / len(batch)
            dh = (dp @ problem_head.T + de @ emotion_head.T) * (1 - h ** 2)
            grads = (
                x.T @ dh + 8e-5 * shared, dh.sum(axis=0),
                h.T @ dp + 8e-5 * problem_head, dp.sum(axis=0),
                h.T @ de + 8e-5 * emotion_head, de.sum(axis=0),
            )
            step += 1
            adjusted = rate * (1 - .999 ** step) ** .5 / (1 - .9 ** step)
            for weight, mean, square, grad in zip(weights, means, squares, grads):
                mean *= .9
                mean += .1 * grad
                square *= .999
                square += .001 * grad * grad
                weight -= adjusted * mean / (np.sqrt(square) + 1e-8)
    return ContextModel(weights, problems, emotions, words, vectors)
