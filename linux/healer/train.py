"""Train Healer from random weights on explicit text and optional supervised records."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

# Avoid oversubscribing laptop CPUs with small recurrent matrix multiplies.
os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
os.environ.setdefault('OMP_NUM_THREADS', '2')

import numpy as np

if __package__:
    from .model import BOS, EOS, Model
else:
    from model import BOS, EOS, Model


class Adam:
    def __init__(self, weights):
        self.momentum = [np.zeros_like(weight) for weight in weights]
        self.variance = [np.zeros_like(weight) for weight in weights]
        self.step = 0

    def update(self, weights, gradients, rate):
        norm = np.sqrt(sum(float(np.sum(gradient * gradient)) for gradient in gradients))
        if not np.isfinite(norm):
            raise ValueError('The training gradient became nonfinite.')
        self.step += 1
        scale = min(1, 1 / max(norm, 1e-12))
        corrected = rate * (1 - 0.999 ** self.step) ** 0.5 / (1 - 0.9 ** self.step)
        for weight, grad, momentum, variance in zip(weights, gradients, self.momentum, self.variance):
            grad = grad * scale
            momentum *= 0.9
            momentum += 0.1 * grad
            variance *= 0.999
            variance += 0.001 * grad * grad
            weight -= corrected * momentum / (np.sqrt(variance) + 1e-8)


def text_files(paths):
    inputs = []
    metadata = []
    for path in paths:
        path = Path(path)
        files = sorted(path.rglob('*.txt')) if path.is_dir() else [path]
        for file in files:
            raw = file.read_bytes()
            raw.decode('utf-8')  # Fail clearly rather than learning broken source bytes.
            if raw.strip():
                inputs.append(np.frombuffer(raw, dtype=np.uint8).astype(np.int16))
                metadata.append({'name': file.name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
    if not inputs:
        raise ValueError('No nonempty UTF-8 text documents supplied.')
    return np.concatenate([np.concatenate(([BOS], data, [EOS])) for data in inputs]).astype(np.int16), metadata


def text_batch(data, rng, steps, batch):
    starts = rng.integers(0, len(data) - steps, size=batch)
    tokens = data[np.arange(steps + 1)[:, None] + starts]
    return tokens[:-1], tokens[1:], None


def read_dialogues(path, steps):
    records = []
    for number, line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        item = json.loads(line)
        prompt, reply = item['prompt'], item['reply']
        provenance = item['source']
        if any(not isinstance(field, str) or not field.strip() for field in (prompt, reply, provenance)):
            raise ValueError(f'Supply a prompt, reply, and human source on dialogue line {number}.')
        header = f'User: {prompt.strip()}\nHealer: '.encode('utf-8')
        ending = reply.strip().encode('utf-8')
        tokens = [BOS, *header, *ending, EOS]
        if len(tokens) - 1 > steps:
            raise ValueError(f'Dialogue line {number} is too long for --dialogue-length {steps}.')
        active = [0] * len(header) + [1] * (len(ending) + 1)
        records.append((tokens, active))
    if not records:
        raise ValueError('No supervised dialogue records supplied.')
    return records


def dialogue_batch(records, rng, steps, batch):
    tokens = np.full((steps + 1, batch), EOS, dtype=np.int16)
    mask = np.zeros((steps, batch), dtype=np.float32)
    for col, index in enumerate(rng.integers(0, len(records), size=batch)):
        sequence, active = records[index]
        tokens[:len(sequence), col] = sequence
        mask[:len(active), col] = active
    return tokens[:-1], tokens[1:], mask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--train-text', nargs='+', type=Path, required=True)
    parser.add_argument('--eval-text', nargs='+', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--steps', type=int, default=600)
    parser.add_argument('--length', type=int, default=48)
    parser.add_argument('--batch-size', type=int, default=16)
    parser.add_argument('--embedding', type=int, default=48)
    parser.add_argument('--hidden', type=int, default=96)
    parser.add_argument('--seed', type=int, default=70)
    parser.add_argument('--dialogues', type=Path, help='Optional human-authored UTF-8 JSONL pairs with a source field.')
    parser.add_argument('--dialogue-steps', type=int, default=0)
    parser.add_argument('--dialogue-length', type=int, default=512)
    args = parser.parse_args()
    if not (1 <= args.embedding <= 512 and 1 <= args.hidden <= 512 and args.steps > 0
            and args.length >= 8 and args.batch_size > 0 and args.dialogue_length >= 8):
        parser.error('Training sizes and steps must be positive and model widths at most 512.')
    if args.dialogue_steps < 0 or bool(args.dialogues) != bool(args.dialogue_steps):
        parser.error('Provide both --dialogues and a positive --dialogue-steps to train on replies.')
    train, train_docs = text_files(args.train_text)
    held, held_docs = text_files(args.eval_text)
    if {d['sha256'] for d in train_docs} & {d['sha256'] for d in held_docs}:
        parser.error('A training document also appears in the evaluation set.')
    if min(len(train), len(held)) <= args.length:
        parser.error('Both text splits must be longer than --length.')
    dialogues = read_dialogues(args.dialogues, args.dialogue_length) if args.dialogues else None
    rng = np.random.default_rng(args.seed)
    model = Model.random(rng, args.embedding, args.hidden)
    optimizer = Adam(model.weights)
    eval_rng = np.random.default_rng(611)
    holdout_batches = [text_batch(held, eval_rng, args.length, args.batch_size) for _ in range(16)]

    def evaluate():
        return float(np.mean([model.loss(*batch) for batch in holdout_batches]))

    start = time.monotonic()
    initial = evaluate()
    print(f'{model.parameter_count:,} randomly initialized parameters. Held-out cross entropy {initial:.3f}.', flush=True)
    best_loss = initial
    best_step = 0
    best_weights = tuple(weight.copy() for weight in model.weights)
    for step in range(1, args.steps + 1):
        loss, grads = model.loss(*text_batch(train, rng, args.length, args.batch_size), backward=True)
        optimizer.update(model.weights, grads, .003)
        if step % 100 == 0 or step == args.steps:
            validation = evaluate()
            print(f'Step {step}/{args.steps}: batch {loss:.3f}, held-out {validation:.3f}', flush=True)
            if validation < best_loss:
                best_loss = validation
                best_step = step
                best_weights = tuple(weight.copy() for weight in model.weights)
    for weight, best in zip(model.weights, best_weights):
        weight[...] = best
    pretraining_eval = evaluate()
    if dialogues:
        optimizer = Adam(model.weights)
        for _ in range(args.dialogue_steps):
            _, grads = model.loss(*dialogue_batch(dialogues, rng, args.dialogue_length, args.batch_size), backward=True)
            optimizer.update(model.weights, grads, .001)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    model.save(args.out)
    stats = {
        'model': 'Healer', 'format': 'HLR1', 'release': 'research-only', 'initialization': 'random Gaussian with zero biases',
        'parameters': model.parameter_count, 'seed': args.seed, 'steps': args.steps,
        'byte_tokens_sampled': args.steps * args.batch_size * args.length,
        'best_pretraining_step': best_step,
        'supervised_steps': args.dialogue_steps, 'initial_cross_entropy_nats_per_token': initial,
        'post_pretraining_cross_entropy_nats_per_token': pretraining_eval,
        'final_cross_entropy_nats_per_token': evaluate(), 'elapsed_seconds': round(time.monotonic() - start, 2),
        'training_documents': train_docs, 'evaluation_documents': held_docs,
        'checkpoint_sha256': hashlib.sha256(args.out.read_bytes()).hexdigest(),
    }
    report = args.out.with_suffix('.json')
    report.write_text(json.dumps(stats, indent=2) + '\n', encoding='utf-8')
    print(f'Saved {args.out} and {report}', flush=True)


if __name__ == '__main__':
    main()
