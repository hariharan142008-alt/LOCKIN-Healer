"""Healer's conversational backend, using an already-installed Ollama model."""
from contextlib import contextmanager
from datetime import datetime
import http.client
import json
import os
import re
import time


MODELS = ('qwen3:8b', 'qwen2.5:3b')
SYSTEM = """You are Healer, the local H² LOCKIN assistant for study, focus, writing, and everyday support.
Answer the latest request directly. Infer intent through typos and slang. Use the user's actual details and latest corrections. Act on an implied request. Briefly acknowledge background that has no request.
Match the user's language. Make plans concrete using deadlines, work left, and available time. Work around sleep late at night. If timing is unknown, keep the schedule conditional.
Write the requested draft or revision. Keep the facts the user gave you and leave out unstated excuses. Use standard, accurate examples and include an exception when it changes the answer. Ask one short question only if otherwise blocked.
When the user vents, reflect their specific concern. Skip advice and follow-up questions unless asked. Avoid shame, diagnosis, platitudes, and guessing their feelings. For immediate danger, direct them toward emergency help and a trusted person. Never invent a helpline.
Keep support appropriate for students, including teenagers. Encourage trusted adults when they need help. Do not facilitate harm, unsafe eating or weight loss, age-restricted activities, or secrecy from appropriate support.
You have no web access, files, or tools. Never claim to have taken an action. Be honest about uncertainty. Start with the answer. Skip greetings, preambles, sign-offs, and closing offers of more help."""

MAX_RESPONSE_BYTES = 256 * 1024
HISTORY_CHARS = 6000
HISTORY_TURNS = 6
QUIZ_START = re.compile(r"\b(?:quiz|test) me\b", re.I)
DRAFT_REQUEST = re.compile(
    r"\b(?:write|draft|compose|rewrite)\b.{0,55}\b(?:email|message|note|letter|reply|text)\b|"
    r"^(?:rewrite|revise|shorten)\b|^make (?:it|that) (?:warmer|shorter|more|less|half)\b", re.I | re.S
)
INVITATION = re.compile(r"(?:would you like|do you want|want me|let me know|feel free)\b[^.!?]*"
                        r"\b(?:more|other questions|help|clarify|continue|additional|proceed|adjust\w*)\b", re.I)
PREAMBLE = re.compile(r"^(?:(?:certainly|sure|of course|understood)[!,.\s]+)", re.I)
DRAFT_PREAMBLE = re.compile(r"^here['’]s\s+(?:a|the)\s+[^\n]{1,90}:\s*", re.I)


def quiz_question(text):
    """Return the first quiz question without introductory prose or later questions."""
    before, separator, _ = text.partition('?')
    if not separator:
        return ''
    last = re.split(r'\n|\b(?:question|q)\s*\d+\s*:|(?<=[.!])\s+', before, flags=re.I)[-1]
    return last.strip(' \t*-#') + '?'


def clean_reply(text, *, listen=False):
    text = PREAMBLE.sub('', text).strip()
    text = DRAFT_PREAMBLE.sub('', text)
    sections = [part.strip() for part in text.split('\n\n') if part.strip() and part.strip() != '---']
    if len(sections) > 1 and INVITATION.match(sections[-1]):
        sections.pop()
    text = '\n\n'.join(sections)
    if listen:
        sentences = re.split(r'(?<=[.!?])\s+', text)
        statements = [part for part in sentences if '?' not in part and not re.fullmatch(
            r"(?:i['’]m here to listen|i hear you|i understand)[.!]?", part, re.I
        )]
        return ' '.join(statements).strip()
    return text


@contextmanager
def local_response(path, payload=None, *, timeout):
    # Fixed loopback address. HTTPConnection does not use proxies or follow redirects.
    connection = http.client.HTTPConnection('127.0.0.1', 11434, timeout=timeout)
    try:
        body = json.dumps(payload).encode('utf-8') if payload is not None else None
        headers = {'Content-Type': 'application/json'} if body else {}
        connection.request('POST' if body else 'GET', path, body=body, headers=headers)
        with connection.getresponse() as response:
            if response.status != 200:
                raise http.client.HTTPException(f'Ollama HTTP {response.status}')
            yield response
    finally:
        connection.close()


def request_json(path, *, timeout):
    try:
        with local_response(path, timeout=timeout) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) <= MAX_RESPONSE_BYTES:
            result = json.loads(data)
            return result if isinstance(result, dict) else None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    return None


def stream_reply(payload, progress):
    deadline = time.monotonic() + 120
    partial = ''
    displayed = 0.0
    received = 0
    try:
        with local_response('/api/chat', payload, timeout=55) as response:
            while line := response.readline(MAX_RESPONSE_BYTES + 1):
                received += len(line)
                if received > MAX_RESPONSE_BYTES or time.monotonic() > deadline:
                    return None
                item = json.loads(line)
                if not isinstance(item, dict) or item.get('error'):
                    return None
                message = item.get('message')
                chunk = message.get('content') if isinstance(message, dict) else None
                if isinstance(chunk, str) and chunk:
                    partial += chunk
                    now = time.monotonic()
                    if progress is not None and now - displayed >= .16:
                        progress(partial)
                        displayed = now
                if item.get('done') is True:
                    return partial.strip() or None
    except (OSError, http.client.HTTPException, ValueError):
        return None
    return None


class LocalAssistant:
    def __init__(self, model):
        self.model = model

    @classmethod
    def discover(cls):
        data = request_json('/api/tags', timeout=2)
        if data and isinstance(models := data.get('models'), list):
            installed = {model.get('name') for model in models
                         if isinstance(model, dict) and not model.get('remote_host')}
            for name in MODELS:
                if name in installed:
                    return cls(name)
        return None

    def respond(self, prompt, history, *, now=None, on_progress=None, listen=False):
        now = now or datetime.now().astimezone()
        clock = now.strftime('%A, %d %B %Y, %H:%M %Z').strip()
        quiz = bool(QUIZ_START.search(prompt))
        instructions = SYSTEM
        if quiz:
            instructions += '\nAsk exactly one stand-alone quiz question. Output only that question, ending with one question mark.'
        elif listen:
            instructions += ('\nThis is a listening turn. Write two short declarative sentences. Reflect what the '
                             'user actually said and how it felt. Do not guess what they were doing, why they acted, '
                             'or what they intended. Do not ask any question or give advice.')
        elif DRAFT_REQUEST.search(prompt):
            instructions += ('\nReturn just the requested draft. Use only facts the user supplied. '
                             'If they did not give a reason for something, omit the reason even if an earlier draft supplied one.')
        messages = [{'role': 'system', 'content': f'{instructions}\nLocal date and time: {clock}.'}]
        recent = []
        remaining = HISTORY_CHARS - len(prompt)
        for user, assistant in reversed(history[-HISTORY_TURNS:]):
            size = len(user) + len(assistant)
            if size > remaining:
                break
            recent.append((user, assistant))
            remaining -= size
        for user, assistant in reversed(recent):
            messages.extend(({'role': 'user', 'content': user}, {'role': 'assistant', 'content': assistant}))
        final_prompt = f'{prompt}\n/no_think' if self.model == 'qwen3:8b' else prompt
        messages.append({'role': 'user', 'content': final_prompt})
        answer = stream_reply({
            'model': self.model, 'messages': messages, 'stream': True, 'think': False, 'keep_alive': '2m',
            'options': {'num_ctx': 4096, 'num_predict': 95 if quiz else 320, 'temperature': .2,
                        'num_thread': min(6, os.cpu_count() or 1)},
        }, on_progress if not (quiz or listen) else None)
        if not answer:
            return None
        return (quiz_question(answer) if quiz else clean_reply(answer, listen=listen)) or None
