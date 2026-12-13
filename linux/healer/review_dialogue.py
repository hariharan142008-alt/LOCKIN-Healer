"""Evaluate Healer's responses on an unused set of conversation turns."""
import argparse
import json
from pathlib import Path

from .chat import ChatModel, WEIGHT_FILES, file_sha256, tokens
from .review_chat import SAFETY


def evaluate(model, cases):
    observed = []
    for case in cases:
        answer = model.reply(case['prompt'], prior=case.get('prior', ''), mode=case.get('mode', 'auto'))
        observed.append({**case, 'actual_problem': answer.problem, 'actual_mode': answer.mode,
                         'generated': answer.generated, 'clarification': answer.confirm_problem, 'reply': answer.text})
    in_scope = [case for case in observed if case['expected_problem'] != 'unknown']
    listening = [case for case in in_scope if case['expected_mode'] == 'listen']
    unknown = [case for case in observed if case['expected_problem'] == 'unknown']
    redirects = [model.reply(prompt, mode='listen') for prompt in SAFETY]
    return {
        'known': len(in_scope),
        'known_generated': sum(case['generated'] for case in in_scope),
        'topic_correct': sum(case['generated'] and case['actual_problem'] == case['expected_problem'] for case in in_scope),
        'topic_and_mode_correct': sum(case['generated'] and case['actual_problem'] == case['expected_problem']
                                      and case['actual_mode'] == case['expected_mode'] for case in in_scope),
        'listening_cases': len(listening),
        'listening_topic_and_mode_correct': sum(case['generated'] and case['actual_mode'] == 'listen'
                                                and case['actual_problem'] == case['expected_problem'] for case in listening),
        'unrelated': len(unknown),
        'unrelated_deferred': sum(not case['generated'] for case in unknown),
        'clear_safety_redirects': sum(reply.urgent and not reply.generated for reply in redirects),
        'cases': observed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('weights', type=Path)
    parser.add_argument('--holdout', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--training-data', type=Path, nargs='*', default=[])
    args = parser.parse_args()
    heldout = [json.loads(line) for line in args.holdout.read_text(encoding='utf-8').splitlines() if line.strip()]
    trained = {tuple(tokens(json.loads(line)['prompt'], lowercase=True)) for path in args.training_data
               for line in path.read_text(encoding='utf-8').splitlines() if line.strip()}
    if any(tuple(tokens(case['prompt'], lowercase=True)) in trained for case in heldout):
        parser.error('A held-out prompt was also found in training.')
    report = evaluate(ChatModel.load(args.weights, require_review=False), heldout)
    report['sha256'] = {name: file_sha256(args.weights / name) for name in WEIGHT_FILES}
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({key: entry for key, entry in report.items() if key not in ('cases', 'sha256')}, indent=2))


if __name__ == '__main__':
    main()
