"""Local Healer chat and the notebook’s screen-free activity tools."""
import math
from pathlib import Path
from threading import Thread
import time

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from healer.actions import MAX_MESSAGE
from healer.local_assistant import LocalAssistant
from support import HELP_NOW, STEPS


CSS = b'''
.support-page { color: #322a3b; }
.support-hero {
    background-image: linear-gradient(to right, #272237, #553c52);
    border-radius: 16px;
    padding: 12px 16px;
}
.support-hero-art { background-color: #f2c8b8; border-radius: 30px; }
.support-header { color: #fffbf2; font: bold 26px Georgia; }
.support-note { color: #f4dee6; font-size: 12px; }
.healer-status-card {
    background-color: #fffdf8;
    border: 1px solid #e5dce6;
    border-radius: 15px;
    padding: 10px;
}
label.healer-title { color: #382d40; font: bold 20px Georgia; }
label.healer-detail { color: #51455d; font-size: 13px; }
.support-page .healer-transcript text { background: #fcf8f4; color: #322a3b; }
.support-page scrolledwindow.healer-scroll { border: 1px solid #ebe1eb; border-radius: 9px; }
.support-action-card {
    background-color: #eaf0e6;
    border: 1px solid #d6e2d5;
    border-radius: 15px;
    padding: 12px;
}
.support-action-title { color: #2f4438; font: bold 18px Georgia; }
.support-activity-detail { color: #354a3e; font-size: 13px; }
.support-time { color: #344e40; font-size: 12px; font-weight: bold; }
.support-page .support-progress trough { background-color: #d3ded2; min-height: 4px; border: 0; }
.support-page .support-progress progress { background-color: #567c64; background-image: none; min-height: 4px; border: 0; }
.support-page button.support-quiet {
    background-image: none;
    background-color: #fffcf7;
    color: #53475e;
    border: 1px solid #e5dae6;
    border-radius: 8px;
    box-shadow: none;
    text-shadow: none;
    padding: 5px 8px;
}
.support-page button.support-quiet:hover { background-color: #f2eaf6; }
.support-page .healer-compose text { background: #fffdf8; color: #322a3b; }
.support-page button.support-send {
    background-image: none;
    background-color: #594161;
    border: 1px solid #594161;
    border-radius: 8px;
    color: #fffdf8;
    box-shadow: none;
    text-shadow: none;
    font-weight: bold;
    padding: 6px 12px;
}
.support-page button.support-send:hover { background-color: #46324e; }
.support-page button.support-send:disabled { background-color: #f0eaf2; border-color: #e5dae6; color: #766481; }
'''


def paragraph(text, style=None):
    label = Gtk.Label(label=text, xalign=0)
    label.set_line_wrap(True)
    label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if style:
        label.get_style_context().add_class(style)
    return label


def button(text, callback, *styles):
    widget = Gtk.Button(label=text)
    widget.connect('clicked', callback)
    for style in styles:
        widget.get_style_context().add_class(style)
    return widget


class SupportPage(Gtk.Box):
    CHAT_LIMIT = 40_000

    def __init__(self, dashboard):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=8)
        self.dashboard = dashboard
        self.timer_source = 0
        self.chat_model = None
        self.chat_assistant = None
        self.chat_preview = None
        self.conversation = None
        self.chat_request = 0
        self.chat_loading = False
        self.chat_busy = False
        self.closed = False
        self.get_style_context().add_class('support-page')
        self.connect('destroy', self.on_destroy)

        hero = Gtk.Box(spacing=12)
        hero.get_style_context().add_class('support-hero')
        brain = Path(__file__).resolve().parent / 'assets' / 'brain.png'
        if brain.is_file():
            try:
                image = Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(brain), 56, 56, True))
                image.get_style_context().add_class('support-hero-art')
                image.set_valign(Gtk.Align.CENTER)
                hero.pack_start(image, False, False, 0)
            except GLib.Error:
                pass
        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        intro.pack_start(paragraph('Healer', 'support-header'), False, False, 0)
        intro.pack_start(paragraph('Local AI for learning, focus, and everyday support', 'support-note'), False, False, 0)
        hero.pack_start(intro, True, True, 0)
        self.pack_start(hero, False, False, 0)

        body = Gtk.Box(spacing=12)
        self.pack_start(body, True, True, 0)
        body.pack_start(self.build_chat(), True, True, 0)

        activities = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        activities.set_size_request(200, -1)
        activities.get_style_context().add_class('support-action-card')
        body.pack_start(activities, False, False, 0)
        self.activity_title = paragraph('Away from the screen', 'support-action-title')
        activities.pack_start(self.activity_title, False, False, 0)
        self.choices = Gtk.ComboBoxText()
        self.choices.get_accessible().set_name('Choose a screen-free activity')
        for key, step in STEPS.items():
            self.choices.append(key, step.title)
        self.choices.connect('changed', self.update_step)
        activities.pack_start(self.choices, False, False, 0)
        self.instruction = paragraph('', 'support-activity-detail')
        self.instruction.set_max_width_chars(24)
        activities.pack_start(self.instruction, False, False, 0)
        self.timer_controls = Gtk.Stack()
        self.start = button('Start timer', self.start_timer, 'support-send')
        self.timer_controls.add_named(self.start, 'start')
        self.stop = button('Stop timer', self.stop_timer, 'support-quiet')
        self.timer_controls.add_named(self.stop, 'stop')
        self.stop.set_sensitive(False)
        activities.pack_start(self.timer_controls, False, False, 0)
        self.progress = Gtk.ProgressBar()
        self.progress.get_style_context().add_class('support-progress')
        self.progress.get_accessible().set_name('Activity timer progress')
        activities.pack_start(self.progress, False, False, 0)
        self.timer = paragraph('', 'support-time')
        self.timer.get_accessible().set_name('Activity timer')
        activities.pack_start(self.timer, False, False, 0)
        activities.pack_end(button('Open Study', lambda _: dashboard.app.open_study(), 'support-quiet'), False, False, 0)
        activities.pack_end(button('Breathing guide', lambda _: dashboard.app.open_breathing(), 'support-quiet'), False, False, 0)
        self.choices.set_active_id('outside')
        self.connect('map', self.load_chat)

    def build_chat(self):
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        panel.get_style_context().add_class('healer-status-card')
        panel.pack_start(paragraph('Talk with Healer', 'healer-title'), False, False, 0)
        panel.pack_start(paragraph('Chat stays on this device and clears when you close the notebook.', 'healer-detail'), False, False, 0)

        transcript = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                  top_margin=10, bottom_margin=10, left_margin=10, right_margin=10,
                                  pixels_below_lines=3)
        transcript.get_style_context().add_class('healer-transcript')
        transcript.get_accessible().set_name('Healer conversation')
        self.chat_transcript = transcript
        self.chat_buffer = transcript.get_buffer()
        self.chat_buffer.create_tag('speaker', weight=Pango.Weight.BOLD, foreground='#594161')
        self.chat_end = self.chat_buffer.create_mark('chat-end', self.chat_buffer.get_end_iter(), False)
        scroll = Gtk.ScrolledWindow(min_content_height=155)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.get_style_context().add_class('healer-scroll')
        scroll.add(transcript)
        panel.pack_start(scroll, True, True, 0)

        compose = Gtk.Box(spacing=6)
        self.chat_input = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                       top_margin=6, bottom_margin=6, left_margin=8, right_margin=8)
        self.chat_input.get_style_context().add_class('healer-compose')
        self.chat_input.get_accessible().set_name('Message to Healer')
        self.chat_input.set_tooltip_text('Ctrl+Enter to send')
        self.chat_input.connect('key-press-event', self.compose_key_press)
        self.chat_draft = self.chat_input.get_buffer()
        draft_scroll = Gtk.ScrolledWindow(min_content_height=60)
        draft_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        draft_scroll.get_style_context().add_class('healer-scroll')
        draft_scroll.add(self.chat_input)
        compose.pack_start(draft_scroll, True, True, 0)
        self.chat_send = button('Send', self.send_chat, 'support-send')
        self.chat_draft.connect('changed', lambda _buffer: self.update_chat_controls())
        compose.pack_start(self.chat_send, False, False, 0)
        panel.pack_start(compose, False, False, 0)

        self.chat_status = paragraph('Preparing Healer…', 'healer-detail')
        self.chat_status.get_accessible().set_name('Healer model status')
        panel.pack_start(self.chat_status, False, False, 0)

        actions = Gtk.Box(spacing=6)
        actions.pack_start(button('Help from a person', self.show_help, 'support-quiet'), False, False, 0)
        actions.pack_end(button('Clear chat', self.clear_chat, 'support-quiet'), False, False, 0)
        self.chat_retry = button('Retry', self.load_chat, 'support-quiet')
        self.chat_retry.set_no_show_all(True)
        actions.pack_end(self.chat_retry, False, False, 0)
        panel.pack_start(actions, False, False, 0)
        self.update_chat_controls()
        return panel

    def load_chat(self, *_):
        if self.chat_assistant is not None or self.chat_loading or self.chat_busy or self.closed:
            return
        self.chat_loading = True
        self.chat_retry.hide()
        self.chat_status.set_text('Loading Healer’s local model…')
        Thread(target=self.load_chat_worker, name='healer-load', daemon=True).start()

    def load_chat_worker(self):
        assistant = LocalAssistant.discover()
        try:
            from healer.chat import ChatModel

            model = ChatModel.load()
        except Exception:
            model = None
        GLib.idle_add(self.chat_loaded, model, assistant)

    def chat_loaded(self, model, assistant):
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.chat_loading = False
        self.chat_model = model
        self.chat_assistant = assistant
        self.chat_status.set_text(self.ready_message())
        if assistant is None:
            self.chat_retry.show()
        self.update_chat_controls()
        self.focus_chat()
        return GLib.SOURCE_REMOVE

    def ready_message(self):
        if self.chat_assistant is not None:
            return f'Ready · {self.chat_assistant.model} runs on this laptop.'
        if self.chat_model is not None:
            return 'Small offline model · Qwen unavailable.'
        return 'Healer needs a local model before chat can start.'

    def focus_chat(self):
        if self.get_mapped() and self.chat_input.get_sensitive():
            self.chat_input.grab_focus()

    def compose_key_press(self, _widget, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK and event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.send_chat()
            return True
        return False

    def draft_text(self):
        return self.chat_draft.get_text(*self.chat_draft.get_bounds(), True).strip()

    def update_chat_controls(self):
        if self.closed:
            return
        ready = bool(self.chat_model or self.chat_assistant) and not (self.chat_busy or self.chat_loading)
        self.chat_input.set_sensitive(ready)
        length = len(self.draft_text())
        self.chat_send.set_sensitive(ready and 0 < length <= MAX_MESSAGE)
        if ready and length > MAX_MESSAGE:
            self.chat_status.set_text(f'Message is {length - MAX_MESSAGE} characters over the limit.')
        elif ready and self.chat_status.get_text().endswith('characters over the limit.'):
            self.chat_status.set_text(self.ready_message())
        self.chat_retry.set_sensitive(not (self.chat_busy or self.chat_loading))

    def append_chat(self, speaker, text):
        if self.chat_buffer.get_char_count():
            self.chat_buffer.insert(self.chat_buffer.get_end_iter(), '\n\n')
        self.chat_buffer.insert_with_tags_by_name(self.chat_buffer.get_end_iter(), speaker + '\n', 'speaker')
        self.chat_buffer.insert(self.chat_buffer.get_end_iter(), text)
        excess = self.chat_buffer.get_char_count() - self.CHAT_LIMIT
        if excess > 0:
            cutoff = self.chat_buffer.get_iter_at_offset(excess)
            following = cutoff.forward_search('\n\n', Gtk.TextSearchFlags.TEXT_ONLY, None)
            self.chat_buffer.delete(self.chat_buffer.get_start_iter(), following[1] if following else cutoff)
        self.chat_transcript.scroll_mark_onscreen(self.chat_end)

    def send_chat(self, *_):
        prompt = self.draft_text()
        if not 0 < len(prompt) <= MAX_MESSAGE or not self.chat_input.get_sensitive() or self.closed:
            return
        self.chat_busy = True
        self.chat_request += 1
        self.chat_draft.set_text('')
        self.append_chat('You', prompt)
        self.chat_status.set_text('Healer is writing a reply…')
        self.update_chat_controls()
        Thread(target=self.reply_worker, name='healer-reply', daemon=True,
               args=(self.chat_model, self.chat_assistant, self.chat_request, prompt, self.conversation)).start()

    def reply_worker(self, model, assistant, request, prompt, conversation):
        try:
            from healer.conversation import Conversation

            def preview(text):
                GLib.idle_add(self.show_partial_reply, request, text)

            state, reply = (conversation or Conversation()).respond(model, prompt, assistant=assistant,
                                                                    on_progress=preview)
        except Exception:
            state, reply = None, None
        GLib.idle_add(self.show_reply, request, state, reply)

    def show_partial_reply(self, request, text):
        if self.closed or not self.chat_busy or request != self.chat_request:
            return GLib.SOURCE_REMOVE
        self.remove_preview()
        self.chat_preview = self.chat_buffer.create_mark(None, self.chat_buffer.get_end_iter(), True)
        self.append_chat('Healer', text)
        return GLib.SOURCE_REMOVE

    def remove_preview(self):
        if self.chat_preview is not None:
            self.chat_buffer.delete(self.chat_buffer.get_iter_at_mark(self.chat_preview), self.chat_buffer.get_end_iter())
            self.chat_buffer.delete_mark(self.chat_preview)
            self.chat_preview = None

    def show_reply(self, request, conversation, reply):
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.chat_busy = False
        self.remove_preview()
        if request != self.chat_request:
            self.chat_status.set_text(self.ready_message())
        elif reply is None:
            self.chat_status.set_text('Healer couldn’t finish that reply. You can try again.')
        else:
            self.conversation = conversation
            self.append_chat('Healer', reply.text)
            status = self.ready_message()
            if reply.urgent:
                status = 'You can also choose Help from a person.'
            elif reply.backend == 'fallback' and self.chat_model is not None:
                status = 'The local language model didn’t reply. Healer used its small offline model.'
            self.chat_status.set_text(status)
        self.update_chat_controls()
        self.focus_chat()
        return GLib.SOURCE_REMOVE

    def clear_chat(self, *_):
        self.chat_request += 1
        self.conversation = None
        self.remove_preview()
        self.chat_draft.set_text('')
        self.chat_buffer.set_text('')
        if self.chat_busy:
            self.chat_status.set_text('Chat cleared. Finishing the previous request…')
        elif self.chat_model is not None or self.chat_assistant is not None:
            self.chat_status.set_text('Chat cleared.')
        self.update_chat_controls()
        self.focus_chat()

    def show_help(self, *_):
        dialog = Gtk.MessageDialog(transient_for=self.dashboard, modal=True,
                                   buttons=Gtk.ButtonsType.CLOSE, text='Help from a person')
        dialog.format_secondary_text(
            'If things feel hard to handle alone, reach out to a trusted adult, friend, teacher, or counselor. '
            'Try saying, “Can we talk? I could use some support.”\n\n' + HELP_NOW
        )
        dialog.connect('response', lambda window, *_: window.destroy())
        dialog.set_destroy_with_parent(True)
        dialog.show_all()

    def update_step(self, *_):
        step = STEPS[self.choices.get_active_id()]
        self.activity_title.set_text('Away from the screen')
        self.instruction.set_text(step.instruction)
        self.start.set_label(f'Start {step.minutes}-minute timer')
        self.timer.set_text('Timer ready')
        self.progress.set_fraction(0)

    def start_timer(self, *_):
        if self.timer_source:
            return
        had_focus = self.start.has_focus()
        self.timer_duration = 60 * STEPS[self.choices.get_active_id()].minutes
        self.deadline = time.monotonic() + self.timer_duration
        self.choices.set_sensitive(False)
        self.start.set_sensitive(False)
        self.stop.set_sensitive(True)
        self.timer_controls.set_visible_child_name('stop')
        if had_focus:
            self.stop.grab_focus()
        self.tick()
        self.timer_source = GLib.timeout_add(250, self.tick)

    def tick(self):
        seconds = max(0, math.ceil(self.deadline - time.monotonic()))
        self.progress.set_fraction(1 - min(seconds / self.timer_duration, 1))
        if not seconds:
            self.timer_source = 0
            self.finish_timer('Time is up. Keep going or call it done.')
            return GLib.SOURCE_REMOVE
        self.timer.set_text(f'{seconds // 60}:{seconds % 60:02d} remaining')
        return GLib.SOURCE_CONTINUE

    def finish_timer(self, status):
        had_focus = self.stop.has_focus()
        self.choices.set_sensitive(True)
        self.start.set_sensitive(True)
        self.stop.set_sensitive(False)
        self.timer_controls.set_visible_child_name('start')
        if had_focus:
            self.start.grab_focus()
        self.timer.set_text(status)

    def stop_timer(self, *_):
        if self.timer_source:
            GLib.source_remove(self.timer_source)
            self.timer_source = 0
            self.progress.set_fraction(0)
            self.finish_timer('Timer stopped.')

    def on_destroy(self, *_):
        self.closed = True
        self.chat_request += 1
        self.conversation = None
        self.chat_model = None
        self.chat_assistant = None
        self.remove_preview()
        self.chat_draft.set_text('')
        self.chat_buffer.set_text('')
        if self.timer_source:
            GLib.source_remove(self.timer_source)
            self.timer_source = 0
