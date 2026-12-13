"""Train Healer's context classifier and word decoder from random weights."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import time

os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')
os.environ.setdefault('OMP_NUM_THREADS', '2')

import numpy as np

from .chat import SPECIAL, TOPIC_NAMES, conditioning, direct_statements, subject_text, tokens
from .context import fit
from .model import Model
from .train import Adam


def read_examples(paths):
    records = []
    for path in paths:
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if any(not isinstance(row.get(key), str) or not row[key].strip() for key in ('prompt', 'problem', 'emotion', 'reply')):
                raise ValueError(f'An example in {path.name} lacks a prompt, problem, emotion, or reply.')
            row.setdefault('mode', 'plan')
            if row['problem'] not in TOPIC_NAMES or row['mode'] not in {'listen', 'plan'} or len(row['prompt']) > 1200 or len(tokens(row['reply'])) > 114:
                raise ValueError(f'An example in {path.name} exceeds the vocabulary or length policy.')
            records.append(row)
    if len(records) < 60:
        raise ValueError('The specialist chat model requires at least 60 supervised examples.')
    return records


def build_examples(records):
    # One learned reply vocabulary, plus control tokens and prompt words.
    vocabulary = list(SPECIAL)
    lexicon = set()
    reply_words = set()
    for row in records:
        lexicon.update(conditioning(row['prompt'], row['problem'], row['emotion'], row['mode']))
        reply_words.update(tokens(row['reply']))
    vocabulary += sorted((lexicon | reply_words) - set(SPECIAL))
    ids = {word: i for i, word in enumerate(vocabulary)}
    examples = []
    largest = 0
    for row in records:
        prefix = [ids[word] for word in conditioning(row['prompt'], row['problem'], row['emotion'], row['mode'])]
        response = [ids[word] for word in tokens(row['reply'])] + [1]
        examples.append((prefix, response))
        largest = max(largest, len(prefix) + len(response) - 1)
    return vocabulary, sorted([1, *(ids[word] for word in reply_words)]), examples, largest


def batch_rows(examples, rng, batch_size):
    sequences = []
    for idx in rng.integers(0, len(examples), batch_size):
        prefix, answer = examples[idx]
        if rng.random() < .4:
            prefix = [prefix[0], *prefix[-4:]]
        sequences.append((prefix, answer))
    length = max(len(a) + len(b) for a, b in sequences)
    padded = np.full((length, batch_size), 1, dtype=np.int32)
    mask = np.zeros((length - 1, batch_size), dtype=np.float32)
    for col, (prefix, answer) in enumerate(sequences):
        end = len(prefix) + len(answer)
        padded[:end, col] = [*prefix, *answer]
        mask[len(prefix) - 1:end - 1, col] = 1
    return padded[:-1], padded[1:], mask


def save_controls(out, context, reply_check, records):
    context.save(out / 'context.npz')
    reply_check.save(out / 'reply-check.npz')
    spec_path = out / 'vocabulary.json'
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    ids = {word: i for i, word in enumerate(spec['vocabulary'])}
    modes = {}
    for row in records:
        topics = modes.setdefault(row['mode'], {})
        topics.setdefault(row['problem'], {1}).update(ids[word] for word in tokens(row['reply']))
    spec['reply_by_mode'] = {mode: {name: sorted(allowed) for name, allowed in topics.items()}
                             for mode, topics in modes.items()}
    spec_path.write_text(json.dumps(spec), encoding='utf-8')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--examples', nargs='+', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--context-only', nargs='*', type=Path, default=[])
    p.add_argument('--refit-context', action='store_true', help='Retrain the encoder and keep the trained decoder.')
    p.add_argument('--steps', type=int, default=2200)
    p.add_argument('--direct-replies', action='store_true',
                   help='Train on the statement portions of support replies.')
    p.add_argument('--batch-size', type=int, default=14)
    p.add_argument('--seed', type=int, default=73)
    args = p.parse_args()
    if not 1 <= args.steps <= 10000 or not 1 <= args.batch_size <= 96:
        p.error('Choose positive steps and batch size within the supported limits.')
    if args.refit_context:
        if not (args.out / 'train.json').is_file() or (args.out / 'review.json').exists():
            p.error('Refit requires an existing, unreviewed training directory.')
    elif args.out.exists():
        p.error('Output directory already exists. Train in a fresh directory.')
    start = time.monotonic()
    records = read_examples(args.examples)
    if args.direct_replies:
        for row in records:
            answer = direct_statements(row['reply'])
            if not answer:
                raise ValueError('A training reply has no usable statements.')
            row['reply'] = answer
    context_rows = list(records)
    for path in args.context_only:
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                if any(not isinstance(row.get(key), str) or not row[key].strip() for key in ('prompt', 'problem', 'emotion')):
                    raise ValueError(f'Invalid context record in {path.name}.')
                if row['problem'] not in {*TOPIC_NAMES, 'unknown'}:
                    raise ValueError(f'Invalid context label in {path.name}.')
                context_rows.append(row)
    print(f'Training on {len(records)} reply and {len(context_rows)} context examples from random weights', flush=True)
    filtered = [{**row, 'prompt': subject_text(row['prompt']).strip() or row['prompt']} for row in context_rows]
    context = fit(filtered, seed=args.seed)
    reply_check = fit([{**row, 'prompt': row['reply']} for row in records], seed=args.seed + 1)
    context_inputs = {a.name: hashlib.sha256(a.read_bytes()).hexdigest() for a in args.context_only}
    if args.refit_context:
        report_path = args.out / 'train.json'
        report = json.loads(report_path.read_text())
        save_controls(args.out, context, reply_check, records)
        report.update(context_only_files=context_inputs, context_examples=len(context_rows), context_seed=args.seed)
        report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        return
    vocabulary, reply_ids, examples, longest = build_examples(records)
    rng = np.random.default_rng(args.seed)
    model = Model.random(rng, embedding=64, hidden=128, vocabulary=len(vocabulary))
    opt = Adam(model.weights)
    for step in range(1, args.steps + 1):
        loss, gradients = model.loss(*batch_rows(examples, rng, args.batch_size), backward=True)
        opt.update(model.weights, gradients, .004 if step < args.steps * .7 else .002)
        if step % 250 == 0 or step == args.steps:
            print(f'Decoder step {step}/{args.steps}: reply token loss {loss:.3f}', flush=True)
    args.out.mkdir(parents=True)
    np.savez_compressed(args.out / 'decoder.npz', **{f'w{i}': arr for i, arr in enumerate(model.weights)})
    (args.out / 'vocabulary.json').write_text(json.dumps({'vocabulary': vocabulary, 'reply_ids': reply_ids}), encoding='utf-8')
    save_controls(args.out, context, reply_check, records)
    report = {
        'initialization': 'random weights', 'seed': args.seed, 'training_examples': len(records),
        'direct_replies': args.direct_replies,
        'problem_counts': dict(Counter(r['problem'] for r in records)),
        'emotion_counts': dict(Counter(r['emotion'] for r in records)),
        'mode_counts': dict(Counter(r['mode'] for r in records)),
        'decoder_parameters': model.parameter_count, 'vocabulary': len(vocabulary), 'longest_training_sequence': longest,
        'decoder_steps': args.steps, 'end_batch_loss': loss, 'elapsed_seconds': round(time.monotonic() - start, 2),
        'files': {a.name: hashlib.sha256(a.read_bytes()).hexdigest() for a in args.examples},
        'context_only_files': context_inputs, 'context_examples': len(context_rows), 'context_seed': args.seed,
    }
    (args.out / 'train.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'Saved Healer chat weights to {args.out}', flush=True)


if __name__ == '__main__':
    main()
