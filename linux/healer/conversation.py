"""Bounded session memory and direct follow-up handling for Healer."""
from dataclasses import dataclass, replace
import re

from .actions import (
    CONTEXT, CONTEXT_ONLY, CORRECTED_DAY, MAX_MESSAGE, SHORTEN, STUDY, acknowledge_context, brief_context,
    convert_units, draft_email, implied_study_request, normalize_study, study_plan,
)
from .chat import (
    ChatReply, PLAN, TOPIC_NAMES, asked_to_listen, direct_statements, follow_up, is_confirmation,
    personal_check_in, plain, subject_matches, subject_text, tokens,
)
from .safety import support_redirect
from .local_assistant import HISTORY_TURNS


NEW_TOPIC = re.compile(r"^(?:different question|new topic|new question|unrelated(?: question)?|switch(?:ing)? topics|forget that|let'?s start over)\b", re.I)
BARE_SWITCH = re.compile(r"^(?:actually\b|no [, .]|i meant\b|that's not (?:it|what)|i don't mean\b)", re.I)
RECALL = re.compile(r"^(?:(?:what|when) did i (?:just )?(?:say|tell you|mention)|(?:can|could) you remind me what i (?:said|told you|mentioned)|do you remember what i (?:said|told you|mentioned))\b")
SIMPLIFY = re.compile(r"^(?:.*\bmake (?:it|that|your (?:reply|answer|plan)) (?:simpler|shorter|one thing)\b|(?:just |give me |say )?one thing(?: only)? ?[.!?]*$|(?:what(?:'s| is) )?(?:the )?(?:one|first) (?:step|thing)(?: again)? ?[.!?]*$|(?:say|repeat) (?:that|it) (?:again|briefly)\b)")
FOLLOW = re.compile(r"^(?:(?:all right|alright|okay|ok|so|and) [, ]+)?(?:what (?:should|can|could) i (?:(?:actually|really|even) )?(?:do|try|say)(?: (?:with|in|now|next|instead|first)| [?.]|$)|how (?:do|can|could|should) i (?:start|begin|do that|handle that)|what (?:else|next)|(?:i've|i have|i) (?:already|just) (?:did|done|tried|finished|turned|put|closed|opened|sent|started)|it (?:still|didn't|doesn't)|that (?:part|didn't|doesn't))\b")
RECALL_STOP = {'what', 'when', 'was', 'is', 'did', 'i', 'say', 'tell', 'you', 'mention', 'about', 'just', 'can', 'could', 'remind', 'me', 'do', 'remember', 'told', 'earlier', 'my', 'the', 'a', 'an', 'said'}
TIME_CORRECTION = re.compile(
    r"^(?:actually [, ]+|correction [:, ]+)?(?:it is|it's|the (?:exam|test) is) (?:actually |really )?(?:today|tomorrow|next|this)\b"
)
ACTION_START = re.compile(r"^(?:if\b.*?\b(?:try|pick|put|write|check|start|choose|ask|open|set)\b|(?:try|pick|put|write|check|start|choose|ask|decide|open|set|give|take|find|look|plan|name|send|use|read|mark|circle|work)\b)", re.I)
GREETING = re.compile(r"^(?:hey(?: healer)?|hi(?: healer)?|hello(?: healer)?|yo|good (?:morning|evening))[.! ]*$", re.I)
THANKS = re.compile(r"^(?:thanks(?: healer| a lot)?|thank you(?: so much)?|thx|ty)[.! ]*$", re.I)
CAPABILITIES = re.compile(r"^(?:what (?:can|do) (?:you|u) do|how can (?:you|u) help(?: me)?|"
                          r"what (?:can|could) (?:you|u) help(?: me)? with|what are your capabilities|who are you)[.!? ]*$", re.I)
GO_AHEAD = re.compile(r"^(?:yes|yeah|yep|sure|go ahead|do it|ok(?:ay)?)[.!? ]*$", re.I)
TRANSLATE_EMPTY = re.compile(r"^(?:please )?translate(?: (?:this|it))?(?: (?:to|into) [\w -]+)?[.!?]*$", re.I)
QUIZ = re.compile(r"^(?:(?:please|can you|could you) )?quiz(?: me)?(?: on (?:these )?notes)?\s*[:\n]", re.I)
QUIZ_WITHOUT_NOTES = re.compile(r"^(?:(?:please|can you|could you) )?quiz(?: me)?(?: on (?:my|these) notes)?[.!?]*$", re.I)
REQUESTED_NEW_TASK = re.compile(r"^(?:write|draft|explain|define|convert|translate|make|help|what|how|why|stop|quit|cancel)\b", re.I)
DEBUG_AUTH = re.compile(r"\b(?:debug|fix|help with)\b.{0,45}\b(?:auth|login|sign-in)\b", re.I | re.S)
NUMBERED_STEP = re.compile(r'(?m)^1\.\s+(.+)$')


def sentences(text):
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+', text.strip()) if part.strip()]


def one_action(text):
    if step := NUMBERED_STEP.search(text):
        return step.group(1).strip()
    for sentence in sentences(text):
        if not sentence.endswith('?') and ACTION_START.search(sentence):
            action = re.split(r',?\s+(?:and\s+)?then\s+', sentence, maxsplit=1, flags=re.I)[0]
            return action.rstrip(' ,;') + ('' if action.endswith(('.', '!')) else '.')
    return next((sentence for sentence in sentences(text) if not sentence.endswith('?')), '')


def active_words(text):
    aliases = {'exam': 'test', 'exams': 'test', 'tests': 'test', 'quiz': 'test',
               'coursework': 'assignment', 'homework': 'assignment'}
    return {aliases.get(word, word) for word in tokens(text, lowercase=True) if word.isalpha() and word not in RECALL_STOP}


def fresh_message(text):
    candidate = NEW_TOPIC.sub('', text, count=1).lstrip(' :,.—-')
    return candidate or text


def follow_reference(text, prediction):
    words = plain(text)
    if FOLLOW.search(words) or TIME_CORRECTION.match(words):
        return True
    return follow_up(text) and (prediction.confidence < .60 or prediction.margin < .20)


@dataclass(frozen=True)
class Conversation:
    """One notebook's memory. Snapshots can safely cross the GTK worker boundary."""
    topic: str = ''
    anchor: str = ''
    details: tuple[str, ...] = ()
    preference: str = ''
    pending: str = ''
    last_generated: str = ''
    last_plan: str = ''
    last_reply: str = ''
    context_only: bool = False
    draft_provided: bool = False
    quiz: tuple[tuple[str, str], ...] = ()
    history: tuple[tuple[str, str], ...] = ()

    def source(self):
        # Preserve the first meaningful message as well as the most recent details.
        return '\n'.join((self.anchor[:390], *(detail[:200] for detail in self.details[-3:]))).strip()

    def recall(self, text):
        sources = [part for part in (self.anchor, *self.details) if part]
        if not sources:
            return 'I don’t have an earlier message to refer to in this chat.'
        wanted = active_words(text)
        ranked = [len(wanted & active_words(part)) for part in sources]
        match = max(range(len(sources)), key=ranked.__getitem__)
        if wanted and not ranked[match]:
            return 'I don’t see that detail in what you’ve shared in this chat.'
        corrected = next((detail for detail in reversed(self.details)
                          if TIME_CORRECTION.match(plain(detail)) and 'not' in active_words(detail)), '')
        if corrected and (not wanted or wanted & {'test', 'tomorrow', 'date', 'time'}):
            return 'Your latest correction was: “' + corrected.strip() + '”'
        return 'You said: “' + sources[match].strip() + '”'

    def respond(self, model, text, *, now=None, assistant=None, on_progress=None):
        if help_text := support_redirect(text):
            return Conversation(), ChatReply(help_text, urgent=True)
        text = text.strip()[:MAX_MESSAGE]
        state, reply = self._respond(model, text, now, assistant, on_progress)
        if reply.urgent or not text or (state == Conversation() and NEW_TOPIC.search(text)):
            return state, reply
        history = () if NEW_TOPIC.search(text) else self.history
        return replace(state, last_reply=reply.text, history=(*history[-(HISTORY_TURNS - 1):], (text, reply.text))), reply

    def _respond(self, model, text, now, assistant, on_progress):
        normalized = plain(text)
        if RECALL.search(normalized):
            return self, ChatReply(self.recall(text))
        if not text:
            return self, ChatReply('Send a message when you’re ready.')
        if GREETING.fullmatch(text):
            return self, ChatReply('Hey. I’m Healer.')
        if THANKS.fullmatch(text):
            return self, ChatReply('You’re welcome.')
        if NEW_TOPIC.search(text) and not NEW_TOPIC.sub('', text, count=1).strip(' :,.—-'):
            return Conversation(), ChatReply('Ready for a new topic.')

        state = Conversation() if NEW_TOPIC.search(text) else self
        prompt = fresh_message(text)
        if CAPABILITIES.fullmatch(prompt):
            capabilities = (
                'I can explain concepts, make a study plan with you, quiz you from notes, or draft and revise messages. '
                'If you’re stressed or stuck, I can listen or help you find a concrete next step. This chat runs on your laptop.'
                if assistant is not None else
                'I can make a study plan, quiz you from notes, draft simple emails, or help with everyday stress and focus.'
            )
            return state, ChatReply(capabilities)
        shorter = SHORTEN.fullmatch(prompt)
        if shorter and state.draft_provided:
            return state, ChatReply(draft_email(state.anchor, state.details, short=True))
        if state.last_plan and ((shorter and state.last_reply == state.last_plan) or SIMPLIFY.search(normalized)):
            action = one_action(state.last_plan)
            if action:
                return state, ChatReply(action, problem=state.topic, mode='plan')
        if shorter and state.last_reply and assistant is None:
            answer = sentences(direct_statements(state.last_reply))
            if answer:
                return state, ChatReply(answer[0], problem=state.topic, mode=state.preference)
        if shorter and not state.last_reply:
            return state, ChatReply('Paste the text you want shortened.')

        wants_to_listen = asked_to_listen(prompt)
        implied_plan = not wants_to_listen and implied_study_request(prompt)
        background = brief_context(prompt)
        if background is not None and (CONTEXT.match(prompt) or CONTEXT_ONLY.match(prompt) or (assistant is None and not (
            implied_plan or requested_support(prompt) or (state.anchor and FOLLOW.search(plain(prompt)))
        ))):
            if background:
                details = (*state.details[-2:], background) if state.context_only else ()
                state = replace(Conversation(), anchor=state.anchor if details else background, details=details,
                                context_only=True)
            return state, ChatReply(acknowledge_context(background))
        if prefix := CONTEXT.match(prompt):
            prompt = prompt[prefix.end():]

        if state.anchor and (TIME_CORRECTION.match(normalized) or CORRECTED_DAY.search(normalize_study(prompt))) and not PLAN.search(normalized):
            state = replace(state, details=(*state.details[-2:], prompt), pending='', last_plan='')
            return state, ChatReply('Got it. I’ll use that timing from here.', problem=state.topic)

        if answer := convert_units(prompt):
            return replace(state, quiz=(), draft_provided=False), ChatReply(answer)
        if TRANSLATE_EMPTY.fullmatch(prompt) and not (assistant and state.anchor):
            return state, ChatReply('Paste the text you want translated.')
        if answer := draft_email(prompt, (state.anchor, *state.details) if state.context_only else ()):
            details = (state.anchor, *state.details) if state.context_only else ()
            return Conversation(anchor=prompt, details=details, draft_provided=True), ChatReply(answer)
        if assistant is None and DEBUG_AUTH.search(prompt) and not re.search(r'\b(?:exception|error\s*[:=]|traceback)\b', prompt, re.I):
            return state, ChatReply('Paste the exact sign-in error.')
        if quiz := QUIZ.match(prompt):
            notes = []
            for line in prompt[quiz.end():].splitlines():
                term, divider, definition = line.strip(' -\t').partition(':')
                if divider and term.strip() and definition.strip():
                    notes.append((term.strip(), definition.strip()))
            if notes:
                return Conversation(quiz=tuple(notes)), ChatReply(f'What do your notes say about {notes[0][0]}?')
            return state, ChatReply('Paste your notes with one term and its definition on each line.')
        if QUIZ_WITHOUT_NOTES.fullmatch(prompt):
            return state, ChatReply('Paste your notes with one term and its definition on each line.')
        if state.quiz and re.fullmatch(r'(?:stop|quit|cancel)(?: the)?(?: quiz)?[.!]?', prompt, re.I):
            return replace(state, quiz=()), ChatReply('Quiz stopped.')
        if state.quiz and not PLAN.search(plain(prompt)) and not REQUESTED_NEW_TASK.match(prompt):
            (_, reference), *remaining = state.quiz
            feedback = 'Correct.' if plain(prompt).rstrip(' .!') == plain(reference).rstrip(' .!') else f'Your notes say: {reference}'
            if remaining:
                feedback += f'\n\nWhat do your notes say about {remaining[0][0]}?'
            else:
                feedback += '\n\nThat’s the last card.'
            return replace(state, quiz=tuple(remaining)), ChatReply(feedback)

        sources = (*filter(None, (state.anchor, *state.details)), prompt)
        confirmed = bool(GO_AHEAD.fullmatch(prompt) and state.context_only)
        plan = ''
        if not wants_to_listen and (assistant is None or STUDY.search(normalize_study(prompt))
                                   or state.context_only or state.last_plan):
            plan = study_plan(prompt, sources, now, confirmed=confirmed, implied=implied_plan)
        if plan:
            anchor = state.anchor or prompt
            details = (*state.details[-2:], prompt) if state.anchor else ()
            return replace(state, topic='exam_worry', anchor=anchor, details=details,
                           preference='plan', context_only=False, draft_provided=False, quiz=(),
                           last_plan=plan, last_generated=plan, pending=''), ChatReply(plan, problem='exam_worry', mode='plan')

        if GO_AHEAD.fullmatch(prompt) and state.last_plan and (step := one_action(state.last_plan)):
            return state, ChatReply(step, problem=state.topic, mode='plan')
        if GO_AHEAD.fullmatch(prompt) and assistant is None and not state.pending:
            return state, ChatReply('Okay.')
        if assistant is not None:
            if answer := assistant.respond(prompt, state.history, now=now, on_progress=on_progress,
                                           listen=wants_to_listen):
                return replace(state, context_only=False, draft_provided=False, quiz=(), last_plan=''), ChatReply(
                    answer, generated=True, backend='ollama',
                )
            if model is None:
                return state, ChatReply('The local model is unavailable right now. Try again in a moment.',
                                        backend='fallback')
        if model is None:
            return state, ChatReply('No chat model is available right now.', backend='fallback')

        prediction = model.context.predict(subject_text(prompt))
        independent = (prediction.problem in TOPIC_NAMES and prediction.problem != 'check_in'
                       and prediction.confidence >= .36 and prediction.margin >= .13
                       and prediction.coverage >= .38 and subject_matches(prediction.problem, prompt))
        switches = independent and state.topic and prediction.problem != state.topic
        # An explicit correction with a new subject outranks the old conversation.
        if switches or (BARE_SWITCH.search(prompt) and independent and prediction.problem != state.topic):
            state = Conversation()
        continues = bool(state.anchor and not switches and (
            follow_reference(prompt, prediction) or (independent and prediction.problem == state.topic)
            or (state.pending and is_confirmation(prompt))))
        preference = state.preference
        if asked_to_listen(prompt):
            preference = 'listen'
        elif PLAN.search(plain(prompt)) or (continues and (FOLLOW.search(plain(prompt)) and re.search(r'\b(?:what else|what next|should i|could i|can i (?:do|try)|how do i)\b', plain(prompt)))):
            preference = 'plan'
        elif not continues:
            preference = ''

        if continues or state.context_only or state.pending:
            source = state.source()
        else:
            source = ''
        forced_topic = state.topic if continues and state.topic in TOPIC_NAMES and state.topic != 'check_in' else ''
        if source and state.context_only and not independent and follow_reference(prompt, prediction):
            earlier = model.context.predict(subject_text(source))
            if earlier.problem in TOPIC_NAMES and earlier.problem != 'check_in' and earlier.confidence >= .36:
                forced_topic = earlier.problem
        answer = model.reply(prompt, prior=source, confirm_problem=state.pending,
                             mode=preference or 'auto', last_reply=state.last_generated if continues else '',
                             continuing_problem=forced_topic)
        if answer.urgent:
            return Conversation(), answer
        if assistant is not None:
            answer = replace(answer, backend='fallback')
        topic = answer.problem or (state.topic if continues else '')
        pending = answer.confirm_problem
        if continues or state.context_only:
            # Short conversational glue is useful for a reply, but should not push
            # an earlier fact out of the bounded store.
            details = state.details
            if not is_confirmation(prompt) and len(active_words(prompt)) >= 3:
                details = (*details[-2:], prompt)
            anchor = state.anchor
        else:
            anchor = prompt if topic or pending else ''
            details = ()
        last_generated = answer.text if answer.generated else (state.last_generated if continues else '')
        last_plan = answer.text if answer.mode == 'plan' else (state.last_plan if continues else '')
        return replace(state, topic=topic, anchor=anchor, details=details, preference=preference,
                       pending=pending, last_generated=last_generated, last_plan=last_plan,
                       context_only=False, draft_provided=False, quiz=()), answer


def requested_support(text):
    return personal_check_in(text, inference='neutral') or re.search(
        r"\b(?:i(?:'m|’m| am) (?:stressed|upset|burned out|burnt out|blanking)|i (?:feel|felt) \w+|"
        r"freaking out|spiraling|it (?:scares|upsets) me)\b", text, re.I
    )
