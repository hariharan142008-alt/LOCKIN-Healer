"""Measure held-out text loss and save conversational samples for manual review."""
import argparse
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import numpy as np

from model import Model
from train import text_batch, text_files


PROMPTS = (
    ('study', 'User: I lost an hour scrolling and my assignment is due tomorrow. What should I do first?\nHealer: '),
    ('test anxiety', 'User: I freeze when I read the first exam question. What can I try next time?\nHealer: '),
    ('screen habit', 'User: I keep opening Reels after I finish dinner. Suggest one small change.\nHealer: '),
    ('request for context', 'User: I feel guilty about something I keep doing.\nHealer: '),
    ('specific follow-up', 'User: My project is called Cedar Elk.\nHealer: Thanks for sharing the name.\nUser: What is my project called?\nHealer: '),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoint', type=Path)
    parser.add_argument('--test-text', nargs='+', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    model = Model.load(args.checkpoint)
    test, test_documents = text_files(args.test_text)
    trained = json.loads(args.checkpoint.with_suffix('.json').read_text(encoding='utf-8'))
    digest = hashlib.sha256(args.checkpoint.read_bytes()).hexdigest()
    if digest != trained['checkpoint_sha256']:
        parser.error('The checkpoint and training report do not match.')
    seen = {record['sha256'] for record in trained['training_documents'] + trained['evaluation_documents']}
    if any(record['sha256'] in seen for record in test_documents):
        parser.error('Test documents must be independent of both prior splits.')
    if len(test) <= 48:
        parser.error('Test text must be longer than 48 bytes.')
    rng = np.random.default_rng(917)
    test_loss = float(np.mean([model.loss(*text_batch(test, rng, 48, 16)) for _ in range(16)]))
    samples = [
        {'case': case, 'prompt': prompt, 'generated': model.complete(prompt, 180, rng=np.random.default_rng(42 + index))}
        for index, (case, prompt) in enumerate(PROMPTS)
    ]
    result = {
        'checkpoint_sha256': digest, 'stage': 'research-only', 'test_documents': test_documents,
        'test_cross_entropy_nats_per_token': test_loss, 'test_bits_per_token': test_loss / np.log(2),
        'follow_up_exact_phrase_found': 'cedar elk' in samples[-1]['generated'].casefold(),
        'samples_require_manual_review': samples,
    }
    args.out.write_text(json.dumps(result, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    print(f'Independent held-out cross entropy: {test_loss:.3f}. Report saved to {args.out}.')


if __name__ == '__main__':
    main()
