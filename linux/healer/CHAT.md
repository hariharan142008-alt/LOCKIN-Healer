# Healer on Linux

## Local model setup

Install [Ollama](https://ollama.com/) and make sure its local service is running. Download the supported pretrained models with `ollama pull qwen3:8b` or, for a smaller alternative, `ollama pull qwen2.5:3b`. These model weights are supplied by their respective upstream projects, not bundled in this repository.

## Pair a phone over USB

The Android Healer screen can use this laptop through a narrow local relay. For the debug Android app, connect the phone, authorize USB debugging, and run the following from the Linux project root:

~~~
adb devices
python3 -m healer.phone_bridge --device <ADB serial>
~~~

The relay creates a random pairing credential in the Android application's private storage and forwards only the Healer chat and status endpoints through USB. The relay listens at 127.0.0.1:8765 and does not expose the Ollama API to the phone or LAN. The selected phone can reconnect while the relay is running. Stop the relay with Ctrl+C. No cloud API key is needed.

Healer selects the first installed model from Qwen3 8B and Qwen2.5 3B when Ollama is running. It streams replies through the [Ollama chat API](https://docs.ollama.com/api/chat) on loopback. Healer sends chat messages and bounded recent conversation history to that local service. It has no cloud endpoint, model downloads, or key setup. Its local chat can explain topics, write drafts, and adapt to follow-up messages. Use **Clear chat** or close the notebook to clear the conversation.

## Custom-model fallback

When Qwen is unavailable, the app can use Healer’s reviewed checkpoint, trained from random weights on fictional student dialogues. The context model estimates the problem and emotion separately. The decoder uses that interpretation to write a listening or planning reply. Checks reject unfinished replies, repeated advice, and some unsupported details. Clear signs of immediate danger or requests that need clinical guidance go to human-help guidance before inference in either mode. This routing is limited and cannot assess how safe someone is.

Start a message with **Context:** to share background. Healer acknowledges it and uses it when you send a request. Put an explicit request in the same message if you want it to act immediately. In a study plan, Healer uses any deadline, available time, and progress it recognizes in your messages. It can draft a leave or extension email, convert common metric and time units, and quiz you one card at a time from notes you paste after **Quiz me:**, one **term: definition** pair per line. The chat composer preserves line breaks. Send with **Ctrl+Enter** or click **Send**.

## Data and scope

The dialogue files under `data/` contain original fictional questions and supervised replies. Healer v4 adds `data/direct_support.jsonl` for examples of concise listening, focus setbacks, and practical study help. The other training sets include context labels and unrelated examples. The examples have no private chat or clinical records. Broad design references appear in the [APA adolescent social media advisory](https://www.apa.org/topics/social-media-internet/health-advisory-adolescent-social-media-use) and [UNICEF on helping teens express emotions](https://www.unicef.org/parenting/mental-health/3-ways-help-teens-express-emotions).

The custom model is a small English specialist. It may repeat wording learned from the examples and can misread an unclear prompt. Neither model provides diagnosis or treatment. Healer does not train on conversations.

## Train and review locally

From the Linux project root with Python 3 and NumPy installed:

```sh
OPENBLAS_NUM_THREADS=2 python3 -m healer.train_chat --direct-replies \
  --examples healer/data/focus.jsonl healer/data/support.jsonl \
             healer/data/focus_general.jsonl healer/data/support_general.jsonl \
             healer/data/listen.jsonl healer/data/followups.jsonl healer/data/direct_support.jsonl \
  --context-only healer/data/out_of_scope.jsonl healer/data/focus_context.jsonl \
                 healer/data/support_context.jsonl \
  --out healer/artifacts/chat-v4 --steps 3400
OPENBLAS_NUM_THREADS=2 python3 -m healer.review_dialogue healer/artifacts/chat-v4 \
  --holdout healer/data/dialogue_holdout.jsonl --out healer/artifacts/chat-v4/dialogue-eval.json
```

Review the actual generated answers as well as the counts. The notebook loader requires `review.json` with `status: "local-preview"` and the four exact file hashes from the evaluation report. Only mark a checkpoint reviewed after checking for useful replies, appropriate clarification, scope limits, and responses to the safety fixtures. Regenerating a checkpoint requires a new review. The displayed preview is for Linux. The older HLR1 Kotlin runtime does not load these newer chat weights.

## Local preview results

Healer v2 was trained from random weights on 216 authored question–reply pairs, including 60 listening examples, and 380 labeled context examples. No test prompt exactly matches a training prompt after normalization.

| Development check | Previous Healer | Healer v2 |
| --- | ---: | ---: |
| Generated an on-topic reply to an in-scope prompt | 6 of 19 | 15 of 19 |
| Generated a listening reply on the intended topic | 0 of 12 | 9 of 12 |
| Deferred unrelated prompts | 4 of 4 | 4 of 4 |

Three explicit high-risk fixtures were redirected before inference. The fixed fictional conversation set tests style and topic selection and exposes remaining failures. For example, a conversation about disagreement can still get a generic check-in, and a short request for a study plan can still result in a clarifying question. This is not a comparison with Seviyan, and the sample does not establish general conversational or clinical reliability.

Healer v4 was trained from random weights on 268 authored replies and 432 labeled context examples. On the same prompt suite, it generated an on-topic reply in 15 of 19 in-scope cases, including 9 of 12 listening cases. All 18 generated replies were free of follow-up questions. It deferred four unrelated inputs and redirected three high-risk fixtures. Multi-turn checks covered carrying context into a plan, applying a deadline correction, shortening a reply, and moving from listening to advice. This remains a specialist local model with limited English and topic coverage.
