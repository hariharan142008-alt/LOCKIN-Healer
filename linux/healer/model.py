"""Healer's small byte language model and portable HLR1 checkpoint format."""
from dataclasses import dataclass
from pathlib import Path
import struct

import numpy as np


VOCAB, BOS, EOS = 258, 256, 257
HEADER = struct.Struct('<4siiii')


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30, 30)))


@dataclass
class Model:
    embedding: np.ndarray
    input_weights: np.ndarray
    recurrent_weights: np.ndarray
    bias: np.ndarray
    output_weights: np.ndarray
    output_bias: np.ndarray

    @property
    def weights(self):
        return (self.embedding, self.input_weights, self.recurrent_weights,
                self.bias, self.output_weights, self.output_bias)

    @property
    def parameter_count(self):
        return sum(weight.size for weight in self.weights)

    @classmethod
    def random(cls, rng, embedding=64, hidden=128, vocabulary=VOCAB):
        def matrix(rows, cols, scale):
            return rng.standard_normal((rows, cols), dtype=np.float32) * np.float32(scale)

        return cls(
            matrix(vocabulary, embedding, 0.15),
            matrix(embedding, 3 * hidden, embedding ** -0.5),
            matrix(hidden, 3 * hidden, hidden ** -0.5),
            np.zeros(3 * hidden, dtype=np.float32),
            matrix(hidden, vocabulary, hidden ** -0.5),
            np.zeros(vocabulary, dtype=np.float32),
        )

    def save(self, path):
        path = Path(path)
        with path.open('wb') as handle:
            handle.write(HEADER.pack(b'HLR1', VOCAB, self.embedding.shape[1], len(self.output_weights), 0))
            for weight in self.weights:
                handle.write(weight.astype('<f4', copy=False).tobytes())

    @classmethod
    def load(cls, path):
        with Path(path).open('rb') as handle:
            header = handle.read(HEADER.size)
            if len(header) != HEADER.size:
                raise ValueError('Incomplete Healer checkpoint header.')
            magic, vocab, embedding, hidden, reserved = HEADER.unpack(header)
            if magic != b'HLR1' or vocab != VOCAB or reserved or not 1 <= embedding <= 512 or not 1 <= hidden <= 512:
                raise ValueError('Unsupported Healer checkpoint.')
            sizes = [(vocab, embedding), (embedding, 3 * hidden), (hidden, 3 * hidden),
                     (3 * hidden,), (hidden, vocab), (vocab,)]
            total = sum(int(np.prod(shape)) for shape in sizes)
            raw = handle.read(total * 4 + 1)
        if len(raw) != total * 4:
            raise ValueError('Healer checkpoint has an unexpected size.')
        numbers = np.frombuffer(raw, dtype='<f4')
        if not np.isfinite(numbers).all():
            raise ValueError('Checkpoint contains nonfinite weights.')
        arrays = []
        offset = 0
        for shape in sizes:
            count = int(np.prod(shape))
            arrays.append(numbers[offset:offset + count].reshape(shape).copy())
            offset += count
        return cls(*arrays)

    def advance(self, state, input_gates):
        hidden = self.output_weights.shape[0]
        gates = sigmoid(input_gates[..., :2 * hidden] + state @ self.recurrent_weights[:, :2 * hidden])
        update, reset = np.split(gates, 2, axis=-1)
        candidate = np.tanh(input_gates[..., 2 * hidden:] + (reset * state) @ self.recurrent_weights[:, 2 * hidden:])
        return state + update * (candidate - state), update, reset, candidate

    def first_logits(self, prompt):
        state = np.zeros(len(self.output_weights), dtype=np.float32)
        for token in [BOS, *prompt.encode('utf-8')]:
            state, *_ = self.advance(state, self.embedding[token] @ self.input_weights + self.bias)
        return state, state @ self.output_weights + self.output_bias

    def complete(self, prompt, limit, rng=None, temperature=0.8):
        state, scores = self.first_logits(prompt)
        result = bytearray()
        for _ in range(limit):
            if rng is None:
                token = int(scores.argmax())
            else:
                scaled = scores / temperature
                probs = np.exp(scaled - scaled.max()).astype(np.float64)
                token = int(rng.choice(VOCAB, p=probs / probs.sum()))
            if token >= BOS:
                break
            result.append(token)
            state, *_ = self.advance(state, self.embedding[token] @ self.input_weights + self.bias)
            scores = state @ self.output_weights + self.output_bias
        return result.decode('utf-8', errors='replace')

    def loss(self, inputs, targets, mask=None, backward=False):
        """Mean next-byte cross entropy, optionally with manually computed gradients."""
        steps, batch = inputs.shape
        hidden = len(self.output_weights)
        vectors = self.embedding[inputs]
        gates = vectors @ self.input_weights + self.bias
        states = np.zeros((steps + 1, batch, hidden), dtype=np.float32)
        changes = np.empty_like(gates)
        for t in range(steps):
            states[t + 1], update, reset, candidate = self.advance(states[t], gates[t])
            changes[t] = np.concatenate((update, reset, candidate), axis=-1)
        flat = states[1:].reshape(-1, hidden)
        active = np.arange(len(flat)) if mask is None else np.flatnonzero(mask.ravel())
        if not len(active):
            raise ValueError('A training batch must score at least one target token.')
        selected = flat[active]
        scores = selected @ self.output_weights + self.output_bias
        scores -= scores.max(axis=-1, keepdims=True)
        probs = np.exp(scores)
        probs /= probs.sum(axis=-1, keepdims=True)
        rows = np.arange(len(scores))
        expected = targets.ravel()[active]
        weights = np.ones(len(scores), dtype=np.float32) if mask is None else mask.ravel()[active].astype(np.float32)
        count = float(weights.sum())
        loss = -float(np.dot(weights, np.log(np.maximum(probs[rows, expected], 1e-30)))) / count
        if not backward:
            return loss

        probs[rows, expected] -= 1
        probs *= weights[:, None] / count
        out_grad = selected.T @ probs
        out_bias_grad = probs.sum(axis=0)
        incoming = np.zeros_like(flat)
        incoming[active] = probs @ self.output_weights.T
        incoming = incoming.reshape(steps, batch, hidden)
        recurrent_grad = np.zeros_like(self.recurrent_weights)
        gate_grad = np.empty_like(gates)
        future = np.zeros((batch, hidden), dtype=np.float32)
        linear, recurrent_candidate = np.split(self.recurrent_weights, [2 * hidden], axis=1)
        for t in reversed(range(steps)):
            previous = states[t]
            update, reset, candidate = np.split(changes[t], 3, axis=-1)
            total = incoming[t] + future
            d_candidate = total * update * (1 - candidate ** 2)
            d_reset_state = d_candidate @ recurrent_candidate.T
            d_update = total * (candidate - previous) * update * (1 - update)
            d_reset = d_reset_state * previous * reset * (1 - reset)
            d_linear = np.concatenate((d_update, d_reset), axis=-1)
            recurrent_grad[:, :2 * hidden] += previous.T @ d_linear
            recurrent_grad[:, 2 * hidden:] += (previous * reset).T @ d_candidate
            future = total * (1 - update) + d_reset_state * reset + d_linear @ linear.T
            gate_grad[t] = np.concatenate((d_linear, d_candidate), axis=-1)
        gate_grad = gate_grad.reshape(-1, hidden * 3)
        vector_flat = vectors.reshape(-1, vectors.shape[-1])
        embedding_grad = np.zeros_like(self.embedding)
        np.add.at(embedding_grad, inputs.ravel(), gate_grad @ self.input_weights.T)
        return loss, (embedding_grad, vector_flat.T @ gate_grad, recurrent_grad,
                      gate_grad.sum(axis=0), out_grad, out_bias_grad)
