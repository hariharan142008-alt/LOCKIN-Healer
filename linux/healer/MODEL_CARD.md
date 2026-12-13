# Healer v0 model card

Healer v0 is a research checkpoint trained from random initialization. It is a 123,906-parameter recurrent byte language model. The 495,644-byte HLR1 checkpoint contains only the trained weight arrays and the format header.

| Check | Result |
| --- | --- |
| Training | 2,400 updates on this laptop. 2,457,600 sampled byte tokens, including repeated text |
| Training text | 121,843 UTF-8 bytes from eleven academic source modules |
| Validation cross entropy | 5.562 to 1.473 nats per token at the selected checkpoint, step 1,700 |
| Separate test cross entropy | 1.574 nats per token |
| Instruction following | Failed manual review of the unseen study, exam, screen-use, and guilt prompts |
| Follow-up recall | Failed to repeat the explicitly supplied project name |

The text loss measures how well the model predicts bytes in held-out academic prose. The lower loss demonstrates learning, but its outputs on chat prompts were mostly incoherent. The run had no supervised dialogue training. It has no verified ability to follow instructions, offer suitable support, or handle safety-sensitive questions. Keep this checkpoint in the inspection tool and out of any live support feature. Healer needs a larger, carefully reviewed corpus of human-written dialogue and separate instruction-following and safety evaluations before chat integration.

Training text came from *Preparing for College Success* by Amy Baldwin and contributing authors, OpenStax, Rice University. It was extracted from the publisher’s [pinned February 19, 2026 revision](https://github.com/openstax/osbooks-college-success-bundle/tree/4c04b87eb2753872c2d442fe9736859ddb27bb72) under the [CC BY 4.0 license at that revision](https://raw.githubusercontent.com/openstax/osbooks-college-success-bundle/4c04b87eb2753872c2d442fe9736859ddb27bb72/LICENSE). Chapters were selected, media and quoted material omitted, and whitespace normalized. This use does not imply endorsement. Validation and test used different modules from training. One paragraph repeated verbatim across training and validation. No exact paragraph from the test split appeared in either earlier split. Corpus source and output hashes are stored locally in `local-corpus/provenance.json`.

Checkpoint SHA-256: `8198be0b0b9ef3e4ce9c9939833b5e6f69a9c7dd07fef432dd843660e968dbb5`.
