# Healer research model

**Status: Under active development.** Formerly LOCKIN. Features and platform coverage are evolving.

Healer is a small, custom neural language model for exploring study and focus support. Its weights start from a seeded random distribution. The tokenizer is raw UTF-8 bytes and the implementation uses NumPy for mathematics. Training does not call another model or copy a pretrained checkpoint. No journal, browsing history, or private chat data enters the pipeline.

The current architecture has an embedding table, one gated recurrent layer, and a next-byte decoder. It generates text byte by byte. The first run tests whether the model learns patterns in licensed educational writing. Learning those patterns does not establish that it can follow instructions, hold a conversation, give accurate advice, or handle distress.

## Reproduce training and examine the result

Use Python 3 with NumPy installed. Provide distinct, licensed UTF-8 training, validation, and test documents. Record the origin and licensing of the text you use. Preserve document boundaries as separate files when practical. The [model card](MODEL_CARD.md) records the first run and its corpus. The pinned corpus preparation command below needs internet access once. The training and evaluation commands run offline.

```sh
python3 prepare_corpus.py --download --output local-corpus
OPENBLAS_NUM_THREADS=2 python3 train.py \
  --train-text local-corpus/train.txt \
  --eval-text local-corpus/validation.txt \
  --out artifacts/healer-v0.hlr \
  --embedding 64 --hidden 128 --length 64 --batch-size 16 --steps 2400
python3 evaluate.py artifacts/healer-v0.hlr \
  --test-text local-corpus/test.txt --out artifacts/healer-v0-eval.json
python3 inspect_model.py artifacts/healer-v0.hlr 'A useful way to study is' --bytes 120 --sample-seed 42
```

The training report includes the seed, model size, number of sampled tokens, checkpoint hash, document hashes, and validation loss. Training retains the checkpoint with the lowest measured validation loss. The evaluator uses a separate text split and saves generated outputs for five unseen prompts. A lower text loss measures better next-byte prediction. It is not a quality or safety score for chat responses.

The trainer accepts optional `--dialogues PATH --dialogue-steps N` for human-authored or explicitly licensed responses. Use JSON Lines with `prompt`, `reply`, and `source` fields. Question bytes are supplied as context and excluded from the supervised answer loss. Keep the people and scenarios in the dialogue evaluation split separate from the training examples. The first research checkpoint does not yet have a reviewed dialogue or safety training corpus.

## Phone portability

The `HLR1` checkpoint is a small binary file of float32 weights. The [Kotlin inference component](mobile/README.md) reads it directly without Ollama or a network connection. It can be used from Android code on a background thread. The DEVIL Android app does not yet ship this experimental model. Before shipping, a candidate needs to pass held-out tests on instruction following, useful answers, handling unclear questions and distress, and on-device memory and speed.

The research checkpoint runs through the inspection tool only. In the Linux notebook, **Healer** keeps the activity tools and human-help button available while a chat model is being validated. Training data and experimental weights stay local and are excluded from source control.
