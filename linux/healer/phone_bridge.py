"""Pair one debug Android installation over USB with Healer's local laptop model."""
import argparse
from dataclasses import replace
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import subprocess
from threading import Event, Lock, Thread

from .actions import CONTEXT
from .conversation import Conversation
from .local_assistant import LocalAssistant

PORT = 8765
PACKAGE = 'com.example.scrollpause'
MAX_BODY = 32_000


def adb(serial, *args, data=None, **kwargs):
    command = ['adb', '-s', serial, *args]
    return subprocess.run(command, input=data, capture_output=True, timeout=10, **kwargs)


def pair_phone(serial, token):
    command = f"run-as {PACKAGE} sh -c 'umask 077; mkdir -p files/healer; cat > files/healer/pair'"
    result = adb(serial, 'shell', '-T', command, data=token.encode('ascii'))
    if result.returncode:
        raise RuntimeError('Could not pair the installed debug LOCKIN app.')
    if adb(serial, 'reverse', f'tcp:{PORT}', f'tcp:{PORT}').returncode:
        raise RuntimeError('Could not create the private USB connection.')


def watch_usb(serial, stop):
    while not stop.wait(5):
        try:
            routes = adb(serial, 'reverse', '--list')
            if routes.returncode == 0 and f'tcp:{PORT} tcp:{PORT}'.encode() not in routes.stdout:
                adb(serial, 'reverse', f'tcp:{PORT}', f'tcp:{PORT}')
        except (OSError, subprocess.TimeoutExpired):
            continue


def read_request(body):
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError('Invalid request')
    prompt = data.get('prompt')
    history = data.get('history', [])
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2000:
        raise ValueError('Invalid prompt')
    if not isinstance(history, list) or len(history) > 6:
        raise ValueError('Invalid history')
    for turn in history:
        if not isinstance(turn, list) or len(turn) != 2 or not all(isinstance(text, str) for text in turn):
            raise ValueError('Invalid turn')
    return prompt, tuple((user, answer) for user, answer in history)


class Bridge(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, token):
        self.token = token
        self.generation = Lock()
        super().__init__(('127.0.0.1', PORT), Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *_):
        # Never write prompts or request headers to logs.
        pass

    def authorized(self):
        supplied = self.headers.get('Authorization', '')
        return hmac.compare_digest(supplied.encode('utf-8'), ('Bearer ' + self.server.token).encode('ascii'))

    def do_GET(self):
        if not self.authorized():
            return self.send_error(403)
        if self.path != '/status':
            return self.send_error(404)
        if LocalAssistant.discover() is None:
            return self.send_error(503)
        self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_POST(self):
        if not self.authorized():
            return self.send_error(403)
        if self.path != '/chat':
            return self.send_error(404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_BODY:
                raise ValueError('Invalid length')
            prompt, history = read_request(self.rfile.read(length))
        except (ValueError, OSError, UnicodeError):
            return self.send_error(400)
        assistant = LocalAssistant.discover()
        if assistant is None or not self.server.generation.acquire(blocking=False):
            return self.send_error(503)
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
            self.send_header('Connection', 'close')
            self.end_headers()

            def emit(**data):
                self.wfile.write((json.dumps(data, ensure_ascii=False) + '\n').encode())
                self.wfile.flush()

            # The handset owns chat history. This request holds no disk-based session.
            session = Conversation(history=history)
            if history:
                user, response = history[-1]
                session = replace(session, anchor=user, last_reply=response,
                                  context_only=bool(CONTEXT.match(user) and response.startswith('Got it')))
            _, answer = session.respond(None, prompt, assistant=assistant,
                                        on_progress=lambda text: emit(text=text, done=False))
            if answer.backend == 'fallback':
                emit(error=True, done=True)
            else:
                emit(text=answer.text, done=True, source=assistant.model + ' · laptop')
        except (OSError, BrokenPipeError):
            pass
        except Exception:
            try:
                self.wfile.write(b'{"error":true,"done":true}\n')
            except OSError:
                pass
        finally:
            self.server.generation.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='ADB serial of the phone to pair')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', args.device):
        parser.error('Invalid ADB serial')
    if LocalAssistant.discover() is None:
        parser.error('Start Ollama with an installed Qwen model first.')
    token = secrets.token_hex(32)
    stop = Event()
    with Bridge(token) as server:
        pair_phone(args.device, token)
        Thread(target=watch_usb, args=(args.device, stop), daemon=True).start()
        print('Healer paired over USB. Listening only on laptop loopback.', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == '__main__':
    main()
