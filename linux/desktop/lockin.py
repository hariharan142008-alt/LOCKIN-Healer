#!/usr/bin/python3
"""LOCKIN desktop companion: local time estimates and optional breathing reminders."""
import argparse
import datetime
import fcntl
import json
import math
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import time
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gst', '1.0')
from gi.repository import Gtk, Gdk, GdkPixbuf, Gio, GLib, Gst
from analytics import Ledger, CATEGORIES, BASE
from study import EARLY_SENTENCE, DEFAULT_LABELS, drift_due, remaining
from vault import Vault, new_material

# The desktop launcher runs this script directly, with desktop/ on its path.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from support_view import SupportPage, CSS as SUPPORT_CSS

STATE = BASE / 'state.json'
BRAIN = pathlib.Path(__file__).resolve().parent / 'assets' / 'brain.png'
GUIDED_AUDIO = pathlib.Path(__file__).resolve().parent / 'assets' / 'breathing-guide.m4a'
Gst.init(None)
CSS = b'''
window { background: #f9f5ec; color: #2f302b; font-family: Lato, sans-serif; }
label.title { font-family: Georgia, serif; font-weight: bold; font-size: 27px; color: #302d28; }
label.timer { font-family: monospace; font-size: 17px; font-weight: bold; color: #a4483e; }
label.note { color: #706a5e; font-size: 12px; }
label.eyebrow { color: #aa5d50; font-size: 10px; font-weight: bold; letter-spacing: 1.4px; }
.popup-card { background: #fffdf8; border: 1px solid #dfd5c8; border-radius: 14px; padding: 20px; }
label.popup-message { color: #5f5c54; font-size: 14px; }
label.popup-hint { color: #8b8274; font-size: 11px; }
label.phase { color: #48443e; font-family: Georgia, serif; font-weight: bold; font-size: 21px; }
label.break-counter { color: #a4483e; font-family: monospace; font-size: 14px; }
button { border-radius: 7px; }
button.primary-action { background-image: none; background-color: #a94c42; border: 1px solid #a94c42; color: #fffdf8; font-weight: bold; padding: 10px 14px; box-shadow: none; text-shadow: none; }
button.primary-action:hover { background-color: #8f3d35; }
button.secondary-action { background-image: none; background-color: #f9f5ec; border: 1px solid #d8cdbf; color: #5c564e; padding: 10px 14px; box-shadow: none; text-shadow: none; }
window.pet-window { background-color: transparent; background-image: none; }
button.pet-chat { background: #253e39; color: #f3f7ee; border: 1px solid #88a390; border-radius: 14px; padding: 4px 14px; font-weight: bold; text-shadow: none; }
button.pet-chat:hover { background: #3c584e; }
button.pet-chat:focus { outline: 1px solid #dbeadf; outline-offset: -3px; }
button.pet-button, button.pet-button:hover, button.pet-button:active { background: transparent; background-image: none; border: none; box-shadow: none; padding: 0; }
.notebook-page { background: #f7f4ef; }
.dashboard-hero { background: #eaf2ed; border: 1px solid #dbe7df; border-radius: 18px; padding: 20px; }
.dashboard-card { background: #fffdfa; border: 1px solid #ece5dc; border-radius: 16px; padding: 16px; }
label.dashboard-heading { color: #35483d; font-family: Georgia, serif; font-size: 28px; font-weight: bold; }
label.dashboard-subheading { color: #6e7b70; font-size: 13px; }
label.card-label { color: #7b8178; font-weight: bold; font-size: 10px; }
label.card-value { color: #314b3c; font-family: Lato, sans-serif; font-size: 21px; font-weight: bold; }
label.card-footer { color: #85867f; font-size: 11px; }
list, list row, scrolledwindow, viewport, textview, textview text { background: #fffdfa; color: #353b35; }
notebook header { background: transparent; border: none; }
notebook header tabs tab { background: #ebece6; color: #657067; border: none; border-radius: 8px; margin: 3px; padding: 8px; }
notebook header tabs tab:checked { background: #dcebe0; color: #304b39; }
notebook stack { background: transparent; }

'''

def dbus_value(bus_name, path, iface, method):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return bus.call_sync(bus_name, path, iface, method, None, None, Gio.DBusCallFlags.NONE, 700, None).unpack()[0]
    except (GLib.Error, IndexError):
        return None

def label(text, css=None):
    widget = Gtk.Label(label=text, xalign=0); widget.set_line_wrap(True)
    if css: widget.get_style_context().add_class(css)
    return widget

def duration(seconds):
    seconds = max(0, int(seconds)); return f'{seconds//3600}h {(seconds%3600)//60}m' if seconds >= 3600 else f'{seconds//60}m {seconds%60:02d}s'

class Breathing(Gtk.Window):
    def __init__(self, app, seconds=180):
        self.seconds=seconds
        super().__init__(title='LOCKIN · breathing break'); self.app=app; self.set_default_size(430,420)
        self.start_time=None; self.last_phase=None; self.closed=False; self.audio=None; self.player=None; self.guided=False
        self.connect('destroy', self.on_close)
        outer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=26); self.add(outer)
        outer.pack_start(label('LOCKIN  /  A MOMENT TO RESET','eyebrow'),False,False,0)
        outer.pack_start(label('Take a little pause.','title'),False,False,0)
        outer.pack_start(label('Breathe comfortably and skip holds if you need to. '+('This pause is one minute.' if self.seconds==60 else 'The recording is about five minutes; the silent guide is three.'),'popup-message'),False,False,0)
        card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10,margin_top=3,margin_bottom=3); card.get_style_context().add_class('popup-card'); outer.pack_start(card,True,True,0)
        self.phase=Gtk.Label(label='Ready when you are'); self.phase.get_style_context().add_class('phase'); self.phase.set_line_wrap(True); self.phase.set_justify(Gtk.Justification.CENTER); card.pack_start(self.phase,True,True,0)
        self.left=Gtk.Label(label='Ready'); self.left.get_style_context().add_class('break-counter'); card.pack_start(self.left,False,False,0)
        self.progress=Gtk.ProgressBar(); self.progress.set_fraction(0); card.pack_start(self.progress,False,False,0)
        controls=Gtk.Box(spacing=10); outer.pack_start(controls,False,False,0)
        self.start=Gtk.Button(label='Begin breathing'); self.start.get_style_context().add_class('primary-action'); self.start.connect('clicked',self.begin); controls.pack_start(self.start,True,True,0)
        stop=Gtk.Button(label='Close'); stop.get_style_context().add_class('secondary-action'); stop.connect('clicked',lambda *_:self.destroy()); controls.pack_start(stop,False,False,0)
    def on_close(self,*_):
        self.closed=True; self.stop_audio(); self.app.breathing=None
    def stop_audio(self):
        if self.player:
            self.player.set_state(Gst.State.NULL); self.player=None
        if self.audio:
            self.audio.terminate(); self.audio=None
    def begin(self,*_):
        if self.start_time is not None: return
        self.guided=bool(self.seconds==180 and self.app.ledger.get('voice',False))
        if self.guided and not GUIDED_AUDIO.is_file():
            self.phase.set_text('Guided recording not installed')
            self.left.set_text('Add a recording or turn off audio in Settings.'); return
        if self.guided:
            self.player=Gst.ElementFactory.make('playbin','breathing-audio')
            if not self.player:
                self.phase.set_text('Audio player unavailable'); return
            self.player.set_property('uri',GUIDED_AUDIO.as_uri())
            if self.player.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                self.stop_audio(); self.phase.set_text('Unable to play the recording'); return
        self.start_time=time.monotonic(); self.start.set_sensitive(False)
        if self.app.ledger.get('gamma',False) and shutil.which('gst-launch-1.0'):
            # Optional low-volume experimental tone; no focus or medical benefit is claimed.
            self.audio=subprocess.Popen(['gst-launch-1.0','-q','audiotestsrc','freq=40','volume=0.01','!','audioconvert','!','audioresample','!','autoaudiosink'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.tick(); GLib.timeout_add(250,self.tick)
    def tick(self):
        if self.closed: return False
        elapsed=int(time.monotonic()-self.start_time)
        total = self.seconds
        if self.player:
            bus=self.player.get_bus(); message=bus.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS)
            if message and message.type == Gst.MessageType.ERROR:
                self.stop_audio(); self.phase.set_text('The recording could not be played.'); self.left.set_text('Check your audio output.'); return False
            if message and message.type == Gst.MessageType.EOS:
                self.stop_audio(); self.phase.set_text('A little space, just for you.'); self.left.set_text('Finished'); self.progress.set_fraction(1.0); return False
            ok,duration=self.player.query_duration(Gst.Format.TIME)
            total=max(1,int(duration/Gst.SECOND)) if ok and duration>0 else 0
            ok,position=self.player.query_position(Gst.Format.TIME)
            if ok: elapsed=int(position/Gst.SECOND)
        if total and elapsed>=total and not self.guided:
            self.stop_audio(); self.phase.set_text('A little space, just for you.'); self.left.set_text('Finished'); self.progress.set_fraction(1.0); return False
        if self.guided:
            self.phase.set_text('Follow the guided recording')
            if total:
                remaining=max(0,total-elapsed); self.left.set_text(f'{remaining//60:02d}:{remaining%60:02d} remaining'); self.progress.set_fraction(min(1.0,elapsed/total))
            else:
                self.left.set_text('Playing recording'); self.progress.pulse()
            return True
        phases=['Breathe in gently','Pause comfortably','Breathe out slowly','Pause comfortably']
        part=(elapsed//4)%4; remaining=total-elapsed
        self.phase.set_text(phases[part]+' · '+str(4-elapsed%4))
        self.left.set_text(f'{remaining//60:02d}:{remaining%60:02d}  /  {total//60:02d}:{total%60:02d}'); self.progress.set_fraction(elapsed/total)
        return True

class Dashboard(Gtk.Window):
    def __init__(self, app):
        super().__init__(title='H² LOCKIN · your space'); self.app=app; self.set_default_size(790,680)
        self.connect('destroy',self.dashboard_closed)
        self.get_style_context().add_class('notebook-page')
        frame=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=24); self.add(frame)
        header=Gtk.Box(spacing=16); frame.pack_start(header,False,False,0)
        intro=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4); header.pack_start(intro,True,True,0)
        intro.pack_start(label('H² LOCKIN  /  YOUR FOCUS SPACE','eyebrow'),False,False,0)
        intro.pack_start(label('A little space for you.','dashboard-heading'),False,False,0)
        intro.pack_start(label('Take things one moment at a time.','dashboard-subheading'),False,False,0)
        if BRAIN.is_file():
            pix=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BRAIN),80,80,True)
            header.pack_end(Gtk.Image.new_from_pixbuf(pix),False,False,0)
        tabs=Gtk.Notebook(); tabs.set_scrollable(True); tabs.set_vexpand(True); frame.pack_start(tabs,True,True,0)
        today=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=13,margin=12)
        tabs.append_page(today,Gtk.Label(label='Today'))
        self.support_page = SupportPage(self)
        self.support_tab = tabs.append_page(self.support_page, Gtk.Label(label='Healer'))
        self.tabs = tabs
        hero=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6); hero.get_style_context().add_class('dashboard-hero'); today.pack_start(hero,False,False,0)
        hero.pack_start(label('A GENTLE CHECK-IN','card-label'),False,False,0)
        hero.pack_start(label('You have room to begin again.','phase'),False,False,0)
        chat_button = Gtk.Button(label='Open Healer')
        chat_button.get_style_context().add_class('primary-action')
        chat_button.set_halign(Gtk.Align.START)
        chat_button.connect('clicked', lambda *_: self.show_support())
        hero.pack_start(chat_button, False, False, 0)
        cards=Gtk.Box(spacing=12,homogeneous=True); today.pack_start(cards,False,False,0)
        social=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); social.get_style_context().add_class('dashboard-card'); cards.pack_start(social,True,True,0)
        social.pack_start(label('SOCIAL MEDIA','card-label'),False,False,0)
        self.social_value=label('—','card-value'); social.pack_start(self.social_value,False,False,0)
        social.pack_start(label('of 5 minutes remaining','card-footer'),False,False,0)
        netflix=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5); netflix.get_style_context().add_class('dashboard-card'); cards.pack_start(netflix,True,True,0)
        netflix.pack_start(label('NETFLIX','card-label'),False,False,0)
        self.netflix_value=label('—','card-value'); netflix.pack_start(self.netflix_value,False,False,0)
        netflix.pack_start(label('of 45 minutes remaining','card-footer'),False,False,0)
        heading=Gtk.Box(spacing=8); today.pack_start(heading,False,False,0)
        heading.pack_start(label('Your activity','phase'),True,True,0)
        self.days=Gtk.ComboBoxText(); heading.pack_start(self.days,False,False,0)
        refresh=Gtk.Button(label='Refresh'); refresh.get_style_context().add_class('secondary-action'); refresh.connect('clicked',lambda *_:self.refresh()); heading.pack_start(refresh,False,False,0)
        self.days.connect('changed',lambda *_:self.render())
        self.rows=Gtk.ListBox(); self.rows.set_selection_mode(Gtk.SelectionMode.NONE)
        self.empty=label('Nothing recorded for this day yet.   Your activity will appear here when tracking is available.','dashboard-subheading')
        self.empty.set_margin_top(24); self.empty.set_margin_bottom(24); self.empty.set_margin_start(16); self.empty.set_margin_end(16)
        self.rows.set_placeholder(self.empty)
        scroll=Gtk.ScrolledWindow(); scroll.set_vexpand(True); scroll.set_min_content_height(115); scroll.get_style_context().add_class('dashboard-card'); scroll.add(self.rows); today.pack_start(scroll,True,True,0)
        self.summary=label('','note'); today.pack_start(self.summary,False,False,0)
        today.pack_start(label('Choose your own categories. App and website time can overlap.','card-footer'),False,False,0)
        self.study_button = Gtk.Button(label='Study')
        self.study_button.get_style_context().add_class('secondary-action')
        self.study_button.connect('clicked', lambda *_: app.open_study())
        today.pack_start(self.study_button, False, False, 0)
        self.study_line=label('','note'); today.pack_start(self.study_line,False,False,0)
        breathe_page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14,margin=20)
        tabs.append_page(breathe_page,Gtk.Label(label='Breathe'))
        breathe_page.pack_start(label('BREATHE  /  FIND YOUR RHYTHM','eyebrow'),False,False,0)
        breathe_page.pack_start(label('A few moments for yourself.','dashboard-heading'),False,False,0)
        breathe_page.pack_start(label('Follow a comfortable rhythm. You can stop at any time.','dashboard-subheading'),False,False,0)
        breathe_card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin_top=8); breathe_card.get_style_context().add_class('dashboard-card'); breathe_page.pack_start(breathe_card,False,False,0)
        breathe_card.pack_start(label('BOX BREATHING  ·  4 / 4 / 4 / 4','card-label'),False,False,0)
        breathe_card.pack_start(label('A gentle guide, at your pace.','phase'),False,False,0)
        breathe_card.pack_start(label('Silent visual guide: 3 minutes. Your supplied audio recording: approximately 5 minutes. Choose audio in Settings.','dashboard-subheading'),False,False,0)
        begin_breath=Gtk.Button(label='Open breathing guide'); begin_breath.get_style_context().add_class('primary-action'); begin_breath.connect('clicked',lambda *_:app.open_breathing()); breathe_card.pack_start(begin_breath,False,False,0)
        quiet_page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14,margin=20)
        tabs.append_page(quiet_page,Gtk.Label(label='Quiet time'))
        quiet_page.pack_start(label('QUIET TIME  /  RESET','eyebrow'),False,False,0)
        quiet_page.pack_start(label('Find a little stillness.','dashboard-heading'),False,False,0)
        quiet_page.pack_start(label('A simple three-minute timer. No score, no pressure.','dashboard-subheading'),False,False,0)
        quiet_card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin_top=8); quiet_card.get_style_context().add_class('dashboard-card'); quiet_page.pack_start(quiet_card,False,False,0)
        self.quiet_label=label('03:00','card-value'); quiet_card.pack_start(self.quiet_label,False,False,0)
        self.quiet_note=label('Sit comfortably or simply take a break.','note'); quiet_card.pack_start(self.quiet_note,False,False,0)
        self.quiet_start=Gtk.Button(label='Start quiet time'); self.quiet_start.get_style_context().add_class('primary-action'); self.quiet_start.connect('clicked',self.start_quiet); quiet_card.pack_start(self.quiet_start,False,False,0)
        journal_page=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=20)
        tabs.append_page(journal_page,Gtk.Label(label='Journal'))
        journal_page.pack_start(label('JOURNAL  /  YOUR ENCRYPTED SPACE','eyebrow'),False,False,0)
        journal_page.pack_start(label('Your own page.','dashboard-heading'),False,False,0)
        journal_page.pack_start(label('Your journal is encrypted on this laptop. Unlock it when you want to write.','dashboard-subheading'),False,False,0)
        self.journal_day=datetime.date.today().isoformat(); self.loading_journal=False
        date_row=Gtk.Box(spacing=8); journal_page.pack_start(date_row,False,False,0)
        date_row.pack_start(label('JOURNAL DATE','card-label'),False,False,0)
        self.journal_dates=Gtk.ComboBoxText(); self.journal_dates.set_sensitive(False); self.journal_dates.connect('changed',self.select_journal_day); date_row.pack_start(self.journal_dates,False,False,0)
        self.vault_status=label('','note'); journal_page.pack_start(self.vault_status,False,False,0)
        controls=Gtk.Box(spacing=8);journal_page.pack_start(controls,False,False,0)
        self.unlock_button=Gtk.Button(label='Unlock journal' if app.vault.exists() else 'Set up encrypted journal'); self.unlock_button.get_style_context().add_class('primary-action'); self.unlock_button.connect('clicked',self.open_vault);controls.pack_start(self.unlock_button,False,False,0)
        self.lock_button=Gtk.Button(label='Lock journal');self.lock_button.get_style_context().add_class('secondary-action');self.lock_button.connect('clicked',self.lock_vault);self.lock_button.set_sensitive(False);controls.pack_start(self.lock_button,False,False,0)
        self.password_button=Gtk.Button(label='Change password');self.password_button.get_style_context().add_class('secondary-action');self.password_button.connect('clicked',self.change_vault_password);self.password_button.set_sensitive(False);controls.pack_start(self.password_button,False,False,0)
        self.journal_view=Gtk.TextView(); self.journal_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR); self.journal_view.set_left_margin(14); self.journal_view.set_right_margin(14); self.journal_view.set_top_margin(14); self.journal_view.set_bottom_margin(14);self.journal_view.set_sensitive(False)
        self.journal_buffer=self.journal_view.get_buffer();self.journal_buffer.connect('changed',self.save_journal)
        journal_scroll=Gtk.ScrolledWindow(); journal_scroll.set_vexpand(True); journal_scroll.set_min_content_height(180); journal_scroll.get_style_context().add_class('dashboard-card'); journal_scroll.add(self.journal_view); journal_page.pack_start(journal_scroll,True,True,0)
        journal_page.pack_start(label('The journal file is in Documents / H2 Vault. Existing backups may still contain old unencrypted entries.','note'),False,False,0)
        self.vault_status.set_text('Locked · unlock using your password or recovery key.' if app.vault.exists() else 'Not yet encrypted · set up a password and recovery key first.')
        settings_scroll=Gtk.ScrolledWindow(); settings_scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
        tabs.append_page(settings_scroll,Gtk.Label(label='Settings'))
        settings=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14,margin=14); settings_scroll.add(settings)
        settings.pack_start(label('Make space to breathe.','dashboard-heading'),False,False,0)
        settings.pack_start(label('Gentle reminders are yours to control.','dashboard-subheading'),False,False,0)
        settings.pack_start(label('REMINDER INTERVAL · MINUTES','card-label'),False,False,0)
        self.interval=Gtk.SpinButton.new_with_range(15,120,5); self.interval.set_value(app.ledger.get('interval',20)); self.interval.connect('value-changed',lambda b:app.ledger.set('interval',b.get_value_as_int())); settings.pack_start(self.interval,False,False,0)
        self.reminders=Gtk.CheckButton(label='Suggest a breathing break while I am active'); self.reminders.set_active(app.ledger.get('reminders',True)); self.reminders.connect('toggled',lambda b:app.ledger.set('reminders',b.get_active())); settings.pack_start(self.reminders,False,False,0)
        self.voice=Gtk.CheckButton(label='Use your guided audio recording (about 5 minutes)'); self.voice.set_active(app.ledger.get('voice',False)); self.voice.connect('toggled',lambda b:app.ledger.set('voice',b.get_active())); settings.pack_start(self.voice,False,False,0)
        self.gamma=Gtk.CheckButton(label='Experimental 40 Hz tone · benefit unproven'); self.gamma.set_active(app.ledger.get('gamma',False)); self.gamma.connect('toggled',lambda b:app.ledger.set('gamma',b.get_active())); settings.pack_start(self.gamma,False,False,0)
        breathe=Gtk.Button(label='Begin a breathing break'); breathe.get_style_context().add_class('primary-action'); breathe.connect('clicked',lambda *_:app.open_breathing()); settings.pack_start(breathe,False,False,0)
        clear=Gtk.Button(label='Clear activity history'); clear.get_style_context().add_class('secondary-action'); clear.connect('clicked',self.clear_history); settings.pack_start(clear,False,False,0)
        settings.pack_start(label('STUDY & FOCUS','card-label'),False,False,0)
        settings.pack_start(label('21-DAY SOCIAL COMMITMENT','card-label'),False,False,0)
        self.commitment_status=label('', 'note'); settings.pack_start(self.commitment_status,False,False,0)
        self.commitment_start=Gtk.Button(label='Start 21-day commitment'); self.commitment_start.connect('clicked',self.start_commitment); settings.pack_start(self.commitment_start,False,False,0)
        self.commitment_stop=Gtk.Button(label='Emergency stop commitment'); self.commitment_stop.connect('clicked',self.stop_commitment); settings.pack_start(self.commitment_stop,False,False,0)
        settings.pack_start(label('Blocks the listed social sites in supported Chrome. Netflix keeps its separate limit. Other browsers and extension removal can bypass this. Emergency stop is always available.', 'note'),False,False,0)

        self.firefox=Gtk.CheckButton(label='Allow Firefox during Study (websites there are not blocked)'); self.firefox.set_active(app.ledger.get('allow_firefox_in_study',False)); self.firefox.connect('toggled',lambda b:app.set_setting('allow_firefox_in_study',b.get_active())); settings.pack_start(self.firefox,False,False,0)
        self.friction=Gtk.CheckButton(label='Brief pause before entertainment outside Study'); self.friction.set_active(app.ledger.get('friction_enabled',True)); self.friction.connect('toggled',lambda b:app.set_setting('friction_enabled',b.get_active())); settings.pack_start(self.friction,False,False,0)
        settings.pack_start(label('LATE-NIGHT HOUR · 0–23','card-label'),False,False,0)
        self.late=Gtk.SpinButton.new_with_range(0,23,1); self.late.set_value(app.ledger.get('friction_late_hour',22)); self.late.connect('value-changed',lambda b:app.set_setting('friction_late_hour',b.get_value_as_int())); settings.pack_start(self.late,False,False,0)
        self.drift=Gtk.CheckButton(label='Gentle drift check-ins'); self.drift.set_active(app.ledger.get('drift_enabled',True)); self.drift.connect('toggled',lambda b:app.set_setting('drift_enabled',b.get_active())); settings.pack_start(self.drift,False,False,0)
        settings.pack_start(label('DRIFT CHECK-IN AFTER · MINUTES','card-label'),False,False,0)
        self.drift_threshold=Gtk.SpinButton.new_with_range(30,360,10); self.drift_threshold.set_value(app.ledger.get('drift_threshold',90)); self.drift_threshold.connect('value-changed',lambda b:app.set_setting('drift_threshold',b.get_value_as_int())); settings.pack_start(self.drift_threshold,False,False,0)
        settings.pack_start(label('ENTERTAINMENT DOMAINS · ONE PER LINE','card-label'),False,False,0)
        domains=Gtk.TextView(); domains.set_wrap_mode(Gtk.WrapMode.NONE); domains.set_size_request(-1,130); self.domain_buffer=domains.get_buffer(); self.domain_buffer.set_text('\n'.join(app.ledger.entertainment()))
        domain_scroll=Gtk.ScrolledWindow(); domain_scroll.set_size_request(-1,140); domain_scroll.add(domains); settings.pack_start(domain_scroll,False,False,0)
        save_domains=Gtk.Button(label='Save entertainment list'); save_domains.get_style_context().add_class('secondary-action'); save_domains.connect('clicked',self.save_domains); settings.pack_start(save_domains,False,False,0)
        self.domains_status=label('Enter hostnames only, such as twitch.tv.','note'); settings.pack_start(self.domains_status,False,False,0)
        settings.pack_start(label('App names require the GNOME helper. Site history covers supported Chrome sites.','note'),False,False,0)
        self.refresh(); self.update_limits(); GLib.timeout_add_seconds(5,self.update_limits)
    def show_support(self):
        self.tabs.set_current_page(self.support_tab)
        self.support_page.focus_chat()

    def save_domains(self,*_):
        text=self.domain_buffer.get_text(self.domain_buffer.get_start_iter(),self.domain_buffer.get_end_iter(),True)
        try:
            self.app.ledger.set_entertainment(text.splitlines()); self.app.ledger.write_helper_policy(); self.domains_status.set_text('Entertainment list saved locally.')
        except ValueError as error: self.domains_status.set_text(str(error))
    def dashboard_closed(self,*_):
        self.app.vault.lock(); self.app.dashboard=None
    def open_vault(self,*_):
        if self.app.vault.exists():
            dialog=Gtk.Dialog(title='Unlock your journal',transient_for=self,modal=True); dialog.add_button('Cancel',Gtk.ResponseType.CANCEL);dialog.add_button('Unlock',Gtk.ResponseType.OK)
            area=dialog.get_content_area();area.set_spacing(10);area.set_margin_start(18);area.set_margin_end(18);area.set_margin_top(16);area.set_margin_bottom(16)
            area.pack_start(label('Enter your vault password or recovery key.','note'),False,False,0)
            entry=Gtk.Entry();entry.set_visibility(False);entry.set_activates_default(True);area.pack_start(entry,False,False,0)
            recovery=Gtk.CheckButton(label='Use recovery key');area.pack_start(recovery,False,False,0);dialog.set_default_response(Gtk.ResponseType.OK);dialog.show_all()
            if dialog.run()==Gtk.ResponseType.OK:
                try:
                    self.app.vault.unlock(entry.get_text(),recovery.get_active())
                    self.app.ledger.finish_interrupted_journal_migration(self.app.vault)
                    self.show_unlocked_journal()
                except (ValueError,OSError,sqlite3.Error) as error:self.app.vault.lock();self.loading_journal=False;self.vault_status.set_text(str(error))
            entry.set_text('');dialog.destroy();return
        dialog=Gtk.Dialog(title='Set up encrypted journal',transient_for=self,modal=True);dialog.add_button('Cancel',Gtk.ResponseType.CANCEL);dialog.add_button('Continue',Gtk.ResponseType.OK)
        area=dialog.get_content_area();area.set_spacing(10);area.set_margin_start(18);area.set_margin_end(18);area.set_margin_top(16);area.set_margin_bottom(16)
        area.pack_start(label('Choose a new password locally. The password shared in chat is exposed; use a different one. Existing journal entries will be encrypted after you save the recovery key.','note'),False,False,0)
        first=Gtk.Entry();first.set_visibility(False);first.set_placeholder_text('New password (at least 8 characters)');area.pack_start(first,False,False,0)
        second=Gtk.Entry();second.set_visibility(False);second.set_placeholder_text('Repeat password');area.pack_start(second,False,False,0);dialog.show_all()
        if dialog.run()!=Gtk.ResponseType.OK: first.set_text('');second.set_text('');dialog.destroy();return
        password=first.get_text();same=password==second.get_text();first.set_text('');second.set_text('');dialog.destroy()
        if not same:self.vault_status.set_text('Passwords did not match. No data was changed.');return
        try:document,key,recovery_key=new_material(password)
        except ValueError as error:self.vault_status.set_text(str(error));return
        finally:password=None
        recovery_dialog=Gtk.Dialog(title='Save your recovery key',transient_for=self,modal=True);recovery_dialog.add_button('Cancel setup',Gtk.ResponseType.CANCEL);recovery_dialog.add_button('I saved the key',Gtk.ResponseType.OK)
        box=recovery_dialog.get_content_area();box.set_spacing(10);box.set_margin_start(18);box.set_margin_end(18);box.set_margin_top(16);box.set_margin_bottom(16)
        box.pack_start(label('Copy this key and keep it somewhere safe. It can unlock your journal if you forget the password. Anyone with the key can unlock it.','note'),False,False,0)
        key_entry=Gtk.Entry();key_entry.set_editable(False);key_entry.set_text(recovery_key);box.pack_start(key_entry,False,False,0);recovery_dialog.show_all()
        confirmed=recovery_dialog.run()==Gtk.ResponseType.OK;key_entry.set_text('');recovery_dialog.destroy();recovery_key=None
        if not confirmed:self.vault_status.set_text('Setup cancelled. Your existing journal was not changed.');return
        try:
            count=self.app.ledger.migrate_journal_to_vault(self.app.vault,document,key)
        except (OSError,ValueError,sqlite3.Error) as error:
            self.app.vault.lock();self.vault_status.set_text('Migration did not finish: '+str(error)+'. Existing entries were retained.');return
        try:
            self.show_unlocked_journal();self.vault_status.set_text('Encrypted journal unlocked · '+str(count)+' earlier entries moved.')
        except (OSError,ValueError) as error:
            self.loading_journal=False;self.app.vault.lock();self.vault_status.set_text('Encrypted copy created, but could not open it: '+str(error))
    def show_unlocked_journal(self):
        today=datetime.date.today().isoformat(); days=self.app.vault.days()
        if today not in days:days.insert(0,today)
        self.loading_journal=True;self.journal_dates.remove_all()
        for day in days:self.journal_dates.append_text(day)
        self.journal_dates.set_active(days.index(today));self.journal_day=today
        text=self.app.vault.get(today);self.journal_buffer.set_text(text);self.loading_journal=False
        self.journal_dates.set_sensitive(True);self.journal_view.set_sensitive(True);self.unlock_button.set_sensitive(False);self.lock_button.set_sensitive(True);self.password_button.set_sensitive(True);self.vault_status.set_text('Encrypted journal unlocked on this laptop.')
    def change_vault_password(self,*_):
        if self.app.vault.key is None:return
        dialog=Gtk.Dialog(title='Change vault password',transient_for=self,modal=True)
        dialog.add_button('Cancel',Gtk.ResponseType.CANCEL);dialog.add_button('Change password',Gtk.ResponseType.OK)
        area=dialog.get_content_area();area.set_spacing(10);area.set_margin_start(18);area.set_margin_end(18);area.set_margin_top(16);area.set_margin_bottom(16)
        area.pack_start(label('Choose a new password. Your recovery key stays the same.','note'),False,False,0)
        first=Gtk.Entry();first.set_visibility(False);first.set_placeholder_text('New password');area.pack_start(first,False,False,0)
        second=Gtk.Entry();second.set_visibility(False);second.set_placeholder_text('Repeat password');area.pack_start(second,False,False,0);dialog.show_all()
        result=dialog.run();password=first.get_text();same=password==second.get_text();first.set_text('');second.set_text('');dialog.destroy()
        if result!=Gtk.ResponseType.OK:return
        if not same:self.vault_status.set_text('Passwords did not match. Password was not changed.');return
        try:self.app.vault.change_password(password);self.vault_status.set_text('Vault password changed. Your recovery key is unchanged.')
        except (ValueError,OSError) as error:self.vault_status.set_text('Password was not changed: '+str(error))
        finally:password=None
    def select_journal_day(self,combo):
        if self.loading_journal or self.app.vault.key is None:return
        day=combo.get_active_text()
        if not day:return
        try:
            text=self.app.vault.get(day);self.loading_journal=True;self.journal_day=day;self.journal_buffer.set_text(text);self.loading_journal=False
        except (ValueError,OSError) as error:self.loading_journal=False;self.vault_status.set_text('Could not open entry: '+str(error))
    def lock_vault(self,*_):
        self.loading_journal=True;self.journal_buffer.set_text('');self.loading_journal=False;self.app.vault.lock()
        self.journal_view.set_sensitive(False);self.journal_dates.set_sensitive(False);self.journal_dates.remove_all();self.unlock_button.set_label('Unlock journal');self.unlock_button.set_sensitive(True);self.lock_button.set_sensitive(False);self.password_button.set_sensitive(False);self.vault_status.set_text('Journal locked.')
    def save_journal(self,buffer):
        if self.loading_journal or self.app.vault.key is None:return
        text=buffer.get_text(buffer.get_start_iter(),buffer.get_end_iter(),True)
        try:self.app.vault.put(self.journal_day,text);self.vault_status.set_text('Encrypted and saved locally.')
        except (OSError,ValueError) as error:self.vault_status.set_text('Could not save: '+str(error))
    def start_quiet(self,*_):
        self.quiet_started=time.monotonic(); self.quiet_start.set_sensitive(False)
        self.quiet_note.set_text('Take your time. You can leave this page whenever you like.')
        self.quiet_tick(); GLib.timeout_add_seconds(1,self.quiet_tick)
    def quiet_tick(self):
        if self.app.dashboard is not self: return False
        remaining=max(0,180-int(time.monotonic()-self.quiet_started))
        self.quiet_label.set_text(f'{remaining//60:02d}:{remaining%60:02d}')
        if remaining==0:
            self.quiet_note.set_text('Finished. Take the next moment at your own pace.')
            self.quiet_start.set_sensitive(True); return False
        return True
    def start_commitment(self,*_):
        dialog=Gtk.MessageDialog(transient_for=self,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.OK_CANCEL,text='Start a 21-day social commitment?')
        dialog.format_secondary_text('Listed social sites will be blocked in supported Chrome for 21 days. Netflix keeps its separate limit. An emergency stop remains available here. Other browsers and removing the extension can bypass it.')
        answer=dialog.run(); dialog.destroy()
        if answer==Gtk.ResponseType.OK:
            try: self.app.ledger.start_commitment(); self.app.ledger.write_helper_policy()
            except ValueError: pass
            self.update_limits()
    def stop_commitment(self,*_):
        dialog=Gtk.MessageDialog(transient_for=self,modal=True,message_type=Gtk.MessageType.WARNING,buttons=Gtk.ButtonsType.OK_CANCEL,text='End the commitment early?')
        dialog.format_secondary_text('Use this if you need access. Your regular daily limits will still apply.')
        answer=dialog.run(); dialog.destroy()
        if answer==Gtk.ResponseType.OK:
            self.app.ledger.emergency_end_commitment(); self.app.ledger.write_helper_policy(); self.update_limits()
    def update_limits(self):
        if self.app.dashboard is not self: return False
        end=self.app.ledger.commitment_end()
        self.commitment_status.set_text('Active until '+datetime.datetime.fromtimestamp(end).strftime('%d %b %Y, %H:%M') if end else 'No 21-day commitment is active.')
        self.commitment_start.set_sensitive(not bool(end)); self.commitment_stop.set_sensitive(bool(end))
        current=self.app.ledger.study_current()
        self.study_line.set_text(('Study · '+duration(remaining(current['ends_at'],time.time()))+' remaining') if current else 'Study mode is off.')
        try:
            state=json.loads(STATE.read_text())
            if state.get('day') != datetime.date.today().isoformat() or time.time()*1000-(state.get('updated') or 0)>40000: raise ValueError()
            social=max(0,300000-int(state.get('socialUsed') or state.get('used') or 0))//1000
            netflix=max(0,2700000-int(state.get('netflixUsed') or 0))//1000
            self.social_value.set_text(f'{social//60}:{social%60:02d}')
            self.netflix_value.set_text(f'{netflix//60}:{netflix%60:02d}')
        except (OSError,ValueError,TypeError):
            self.social_value.set_text('Not connected'); self.netflix_value.set_text('Not connected')
        return True
    def clear_history(self,*_):
        dlg=Gtk.MessageDialog(transient_for=self,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.NONE,text='Clear recorded activity history?')
        dlg.format_secondary_text('This clears app and website activity totals. It does not reset Chrome limits or your categories.')
        dlg.add_button('Cancel',Gtk.ResponseType.CANCEL); dlg.add_button('Clear history',Gtk.ResponseType.OK)
        result=dlg.run(); dlg.destroy()
        if result==Gtk.ResponseType.OK: self.app.ledger.clear_history(); self.refresh()
    def refresh(self):
        selected=self.days.get_active_text(); days=self.app.ledger.days(); today=datetime.date.today().isoformat()
        if today not in days: days.insert(0,today)
        self.days.remove_all()
        for day in days: self.days.append_text(day)
        self.days.set_active(days.index(selected) if selected in days else 0)
        self.render()
    def render(self):
        for child in self.rows.get_children(): self.rows.remove(child)
        day=self.days.get_active_text()
        if not day: return
        rows=self.app.ledger.rows(day); category_totals={}
        for kind,name,seconds,cat in rows:
            suggestion=(DEFAULT_LABELS.get(name) if kind=='app' else 'Leisure') if cat=='Unclassified' else None
            row=Gtk.Box(spacing=10,margin=7); row.pack_start(label(('App: ' if kind=='app' else 'Site: ')+name+(' (suggested: '+suggestion+')' if suggestion else '')),True,True,0); row.pack_start(label(duration(seconds)),False,False,0)
            picker=Gtk.ComboBoxText()
            for c in CATEGORIES: picker.append_text(c)
            picker.set_active(CATEGORIES.index(cat) if cat in CATEGORIES else 0)
            picker.connect('changed',lambda b,k=kind,n=name: self.assign(k,n,b.get_active_text()))
            row.pack_start(picker,False,False,0); self.rows.add(row)
            category_totals[cat]=category_totals.get(cat,0)+seconds
        summary=' · '.join(f'{k}: {duration(v)}' for k,v in category_totals.items()) if rows else 'No activity recorded for this day yet.'
        date=datetime.date.fromisoformat(day); start=datetime.datetime.combine(date,datetime.time.min).timestamp(); end=datetime.datetime.combine(date+datetime.timedelta(days=1),datetime.time.min).timestamp()
        daily=self.app.ledger.reflection(start,end); weekly=self.app.ledger.reflection(start-6*86400,end)
        self.summary.set_text(summary+'\nStudy: '+duration(daily['study_seconds'])+' · completed '+str(daily['completed'])+' · ended early '+str(daily['early'])+' · urges noted '+str(daily['urges'])+' · longest active session '+duration(daily['longest_drift_seconds'])+'\nLast 7 days: '+duration(weekly['study_seconds'])+' study · '+str(weekly['completed'])+' completed')
        self.rows.show_all()
    def assign(self,kind,name,category):
        if category: self.app.ledger.category(kind,name,category); GLib.idle_add(self.render)

class Companion(Gtk.Window):
    def __init__(self):
        super().__init__(title='H² LOCKIN companion'); self.ledger=Ledger(); self.vault=Vault(); self.dashboard=None; self.breathing=None; self.reminder=None
        self.day=datetime.date.today().isoformat(); self.last_tick=time.monotonic(); self.focus_seconds=0; self.last_midnight_notice=self.ledger.get('last_reset_notice','')
        previous_day=self.ledger.get('last_seen_day',self.day); self.ledger.set('last_seen_day',self.day)
        if previous_day != self.day and self.last_midnight_notice != self.day:
            self.ledger.set('last_reset_notice',self.day); self.last_midnight_notice=self.day; GLib.idle_add(self.reminder_window,True)
        self.set_default_size(130,130); self.set_decorated(False); self.set_keep_above(True); self.connect('destroy',self.quit)
        self.get_style_context().add_class('pet-window')
        visual=self.get_screen().get_rgba_visual()
        if visual: self.set_visual(visual)
        self.set_app_paintable(True)
        self.connect('draw',self.draw_transparent)
        self.set_title('LOCKIN brain companion')
        self.pet=Gtk.Button(); self.pet.get_style_context().add_class('pet-button')
        self.pet.set_tooltip_text('Open notebook. Drag to move. Choose Healer below to open its activity tools.')
        self.pet.get_accessible().set_name('Open LOCKIN dashboard')
        if BRAIN.is_file():
            pix=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BRAIN),128,128,True)
            self.brain_image=Gtk.Image.new_from_pixbuf(pix)
            self.brain_canvas=Gtk.Fixed(); self.brain_canvas.set_size_request(128,154)
            self.brain_canvas.put(self.brain_image,0,22); self.pet.add(self.brain_canvas)
            GLib.timeout_add(40,self.animate_pet)
        else: self.pet.set_label('LOCKIN')
        self.pet.connect('clicked',self.pet_clicked)
        self.pet.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.pet.connect('button-press-event',self.pet_press); self.pet.connect('motion-notify-event',self.pet_motion)
        pet_controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        pet_controls.pack_start(self.pet, True, True, 0)
        self.chat_shortcut = Gtk.Button(label='Healer', halign=Gtk.Align.CENTER)
        self.chat_shortcut.get_style_context().add_class('pet-chat')
        self.chat_shortcut.get_accessible().set_name('Open H² Healer')
        self.chat_shortcut.connect('clicked', lambda *_: self.open_support())
        pet_controls.pack_start(self.chat_shortcut, False, False, 0)
        self.add(pet_controls); self.drag_origin=None; self.jump_started=None
        # These labels keep the existing state reporting available without showing a large window.
        self.timer=label('Waiting for Chrome…'); self.status=label(''); self.helper=label('')
        self.update(); GLib.timeout_add_seconds(5,self.update)
    def pet_clicked(self,*_):
        settings=Gtk.Settings.get_default()
        if settings is not None and not settings.get_property('gtk-enable-animations'):
            self.open_dashboard(); return
        self.jump_started=time.monotonic()
        GLib.timeout_add(600,lambda:(self.open_dashboard(),False)[1])
    def animate_pet(self):
        if not self.get_visible(): return True
        settings=Gtk.Settings.get_default()
        enabled=settings is None or settings.get_property('gtk-enable-animations')
        now=time.monotonic()
        if enabled and self.jump_started is not None and now-self.jump_started < 0.55:
            # Jump inside a larger transparent canvas so the desktop window stays put.
            offset=max(0,int(22-20*math.sin(math.pi*(now-self.jump_started)/0.55)))
        else:
            self.jump_started=None; offset=int(round(22+2*math.sin(now*1.2))) if enabled else 22
        self.brain_canvas.move(self.brain_image,0,offset)
        return True
    def draw_transparent(self,widget,cr):
        cr.save(); cr.set_operator(0); cr.paint(); cr.restore(); return False
    def pet_press(self,widget,event):
        if event.button==3:
            menu=Gtk.Menu()
            for caption,callback in [('Open notebook',self.open_dashboard),('Healer',self.open_support),('Study',self.open_study),('Minimize',self.iconify),('Quit LOCKIN',self.quit)]:
                item=Gtk.MenuItem(label=caption); item.connect('activate',lambda _item,cb=callback:cb()); menu.append(item)
            menu.show_all(); menu.popup_at_pointer(event); return True
        if event.button==1:
            self.drag_origin=(event.x_root,event.y_root,event.time)
        return False
    def pet_motion(self,widget,event):
        if self.drag_origin and event.state & Gdk.ModifierType.BUTTON1_MASK:
            x,y,stamp=self.drag_origin
            if abs(event.x_root-x)+abs(event.y_root-y)>8:
                self.drag_origin=None
                self.begin_move_drag(1,int(x),int(y),stamp)
                return True
        return False
    def quit(self,*_): self.ledger.close(); Gtk.main_quit()
    def open_dashboard(self):
        if not self.dashboard: self.dashboard=Dashboard(self)
        self.dashboard.show_all(); self.dashboard.update_limits(); self.dashboard.present()
    def open_support(self):
        self.open_dashboard()
        self.dashboard.show_support()
    def set_setting(self,key,value):
        self.ledger.set(key,value); self.ledger.write_helper_policy()
    def open_study(self):
        current=self.ledger.study_current()
        helper_version=dbus_value('local.lockin.Activity','/local/lockin/Activity','local.lockin.Activity','GetVersion')
        dialog=Gtk.Dialog(title='Study session',transient_for=self,modal=False)
        dialog.add_button('Close',Gtk.ResponseType.CLOSE)
        area=dialog.get_content_area(); area.set_spacing(10); area.set_margin_start(18); area.set_margin_end(18); area.set_margin_top(14); area.set_margin_bottom(14)
        if helper_version != '2': area.pack_start(label('Desktop app blocking requires the updated helper. Log out and back in first.','note'),False,False,0)
        if not current:
            area.pack_start(label('Choose a study block. Entertainment is paused in Chrome. Firefox is treated as leisure unless allowed in Settings.','note'),False,False,0)
            choices=Gtk.Box(spacing=8); area.pack_start(choices,False,False,0)
            spin=Gtk.SpinButton.new_with_range(10,180,1); spin.set_value(25)
            for n in (25,50,90):
                button=Gtk.Button(label=str(n)+' min'); button.connect('clicked',lambda _b,value=n:spin.set_value(value)); choices.pack_start(button,True,True,0)
            area.pack_start(label('Custom minutes (10–180)','note'),False,False,0); area.pack_start(spin,False,False,0)
            start=Gtk.Button(label='Start study'); start.get_style_context().add_class('primary-action'); area.pack_start(start,False,False,0)
            msg=label('','note'); area.pack_start(msg,False,False,0)
            def begin(*_):
                try:
                    self.ledger.start_study(spin.get_value_as_int()); self.ledger.write_helper_policy(); dialog.destroy()
                except ValueError as e: msg.set_text(str(e))
            start.connect('clicked',begin)
        else:
            counter=label('','timer'); area.pack_start(counter,False,False,0)
            text=label('Ending early is your choice. Wait 60 seconds, then type: '+EARLY_SENTENCE,'note'); area.pack_start(text,False,False,0)
            request=Gtk.Button(label='Request early end'); area.pack_start(request,False,False,0)
            entry=Gtk.Entry(); entry.set_placeholder_text(EARLY_SENTENCE); area.pack_start(entry,False,False,0)
            finish=Gtk.Button(label='End study early'); area.pack_start(finish,False,False,0)
            status=label('','note'); area.pack_start(status,False,False,0)
            def request_early(*_): self.ledger.request_exit(); refresh()
            def end_early(*_):
                if self.ledger.finish_early(entry.get_text()): self.ledger.write_helper_policy(); dialog.destroy()
                else: status.set_text('Wait until the countdown ends and enter the sentence exactly.')
            def refresh():
                if not dialog.get_visible(): return False
                session=self.ledger.study_current()
                if not session: counter.set_text('Study complete.'); finish.set_sensitive(False); request.set_sensitive(False); return False
                counter.set_text('Study · '+duration(remaining(session['ends_at'],time.time()))+' remaining')
                elapsed=max(0,int(time.time()-(session['early_requested_at'] or time.time()))) if session['early_requested_at'] else 0
                wait=max(0,60-elapsed); request.set_sensitive(session['early_requested_at'] is None)
                finish.set_sensitive(session['early_requested_at'] is not None and wait==0)
                if session['early_requested_at'] is not None: status.set_text('You can confirm in '+str(wait)+' seconds.' if wait else 'You can now confirm your choice.')
                return True
            request.connect('clicked',request_early); finish.connect('clicked',end_early)
            dialog.connect('show',lambda *_:refresh()); GLib.timeout_add_seconds(1,refresh)
        dialog.connect('response',lambda w,*_:w.destroy()); dialog.show_all(); dialog.present()
    def show_drift(self,session):
        if self.reminder: return False
        w=Gtk.Window(title='LOCKIN · check-in'); self.reminder=w; w.set_default_size(430,300)
        w.connect('destroy',lambda *_:setattr(self,'reminder',None))
        outer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=26); w.add(outer)
        outer.pack_start(label('LOCKIN  /  A GENTLE CHECK-IN','eyebrow'),False,False,0)
        outer.pack_start(label('A moment to check in.','title'),False,False,0)
        mix=self.ledger.drift_mix(time.time()-1800,time.time()); known=sum(mix.get(k,0) for k in ('Study','Leisure','Neutral'))
        word='mostly leisure' if known and mix.get('Leisure',0)/known>0.5 else 'more leisure than earlier'
        message='You have been active for '+duration(session['active_seconds'])+'. The last 30 minutes included '+word+'.'
        if session['snoozes']>=2: message+=' Would a small change feel useful?'
        outer.pack_start(label(message,'popup-message'),True,True,0)
        buttons=Gtk.Box(spacing=8); outer.pack_start(buttons,False,False,0)
        study=Gtk.Button(label='Start study'); study.connect('clicked',lambda *_:(w.destroy(),self.open_study())); buttons.pack_start(study,True,True,0)
        pause=Gtk.Button(label='Take a break'); pause.connect('clicked',lambda *_:(w.destroy(),self.open_breathing())); buttons.pack_start(pause,True,True,0)
        later=Gtk.Button(label='Continue 10 min'); later.connect('clicked',lambda *_:(self.ledger.drift_snooze(session['id']),w.destroy())); buttons.pack_start(later,True,True,0)
        def on_delete(*_): self.ledger.drift_snooze(session['id']); return False
        w.connect('delete-event',on_delete); self.ledger.drift_mark(session['id']); w.show_all(); w.present(); return True
    def open_breathing(self,seconds=180):
        if not self.breathing: self.breathing=Breathing(self,seconds)
        self.breathing.show_all(); self.breathing.present()
    def reminder_window(self,reset=False):
        if self.reminder: return False
        w=Gtk.Window(title='LOCKIN · '+('daily reset' if reset else 'breathing reminder')); self.reminder=w; w.set_default_size(430,300)
        w.connect('destroy',lambda *_:setattr(self,'reminder',None))
        outer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12,margin=26); w.add(outer)
        outer.pack_start(label('LOCKIN  /  YOUR FOCUS SPACE','eyebrow'),False,False,0)
        outer.pack_start(label('A fresh page.' if reset else 'A moment to pause.','title'),False,False,0)
        card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8,margin_top=2,margin_bottom=4); card.get_style_context().add_class('popup-card'); outer.pack_start(card,True,True,0)
        card.pack_start(label('YOUR DAILY RESET' if reset else 'A LITTLE BREATHING BREAK','eyebrow'),False,False,0)
        card.pack_start(label('Your social and Netflix limits are ready for a new day.' if reset else 'Give yourself three gentle minutes, whenever you are ready.','popup-message'),True,True,0)
        card.pack_start(label('A small step is enough.' if reset else 'No rush. You can come back later.','popup-hint'),False,False,0)
        actions=Gtk.Box(spacing=10); outer.pack_start(actions,False,False,0)
        primary=Gtk.Button(label='Open notebook' if reset else 'Open breathing guide'); primary.get_style_context().add_class('primary-action')
        primary.connect('clicked',lambda *_:(w.destroy(),self.open_dashboard() if reset else self.open_breathing())); actions.pack_start(primary,True,True,0)
        dismiss=Gtk.Button(label='Dismiss' if reset else 'Maybe later'); dismiss.get_style_context().add_class('secondary-action'); dismiss.connect('clicked',lambda *_:w.destroy()); actions.pack_start(dismiss,False,False,0)
        w.show_all(); w.present(); return False
    def update(self):
        now=time.monotonic(); delta=min(6,max(0,int(now-self.last_tick))); self.last_tick=now
        self.ledger.write_helper_policy()
        for _,kind,created in self.ledger.take_requests():
            if kind=='breathe60' and time.time()-created<120:self.open_breathing(60)
            if kind=='open_dashboard' and time.time()-created<120:self.open_dashboard()
            if kind=='open_support' and time.time()-created<120:self.open_support()
        today=datetime.date.today().isoformat()
        if today!=self.day:
            self.day=today; self.focus_seconds=0; self.ledger.set('last_seen_day',today)
            if self.last_midnight_notice != today:
                self.ledger.set('last_reset_notice',today); self.last_midnight_notice=today; self.reminder_window(reset=True)
        idle=dbus_value('org.gnome.Mutter.IdleMonitor','/org/gnome/Mutter/IdleMonitor/Core','org.gnome.Mutter.IdleMonitor','GetIdletime')
        locked=dbus_value('org.gnome.ScreenSaver','/org/gnome/ScreenSaver','org.gnome.ScreenSaver','GetActive')
        active=idle is not None and idle < 60000 and locked is False
        app_id=dbus_value('local.lockin.Activity','/local/lockin/Activity','local.lockin.Activity','GetActive')
        self.helper.set_text('App tracking: enabled' if app_id is not None else 'App tracking: GNOME helper not enabled')
        state={}
        try: state=json.loads(STATE.read_text())
        except (OSError,ValueError): pass
        fresh=state.get('day')==today and time.time()*1000-(state.get('updated') or 0)<40000
        if fresh:
            social=max(0,300000-int(state.get('socialUsed') or state.get('used') or 0))//1000
            netflix=max(0,2700000-int(state.get('netflixUsed') or 0))//1000
            self.timer.set_text(f'Social {social//60}:{social%60:02d} left\nNetflix {netflix//60}:{netflix%60:02d} left')
            self.status.set_text('Tracking: '+state['active'] if state.get('active') else 'No tracked Chrome site active')
        else:
            self.timer.set_text('Chrome status unavailable'); self.status.set_text('Connect the extension and local bridge; see the setup guide.')
        if active and delta:
            if app_id: self.ledger.add(today,'app',app_id,delta)
            site=state.get('active') if fresh and app_id and ('chrome' in app_id.lower() or 'chromium' in app_id.lower()) else None
            if site:self.ledger.add(today,'site',site,delta)
            category=self.ledger.label_for('site',site) if site else self.ledger.label_for('app',app_id or '')
            session=self.ledger.drift_record(category,delta)
            if session and self.ledger.get('drift_enabled',True) and not session['notified'] and not self.ledger.study_current() and not self.reminder:
                wall=time.time(); recent=self.ledger.drift_mix(wall-1800,wall); prior=self.ledger.drift_mix(wall-3600,wall-1800)
                if drift_due(session['active_seconds'],self.ledger.get('drift_threshold',90),recent,prior,wall,session['snooze_until']):self.show_drift(session)
            self.focus_seconds+=delta
            interval=self.ledger.get('interval',20)*60
            if self.ledger.get('reminders',True) and self.focus_seconds>=interval:
                self.focus_seconds=0
                if not self.breathing: self.reminder_window()
        return True

def main():
    parser = argparse.ArgumentParser(description='Open the H² LOCKIN desktop companion.')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--open-dashboard', dest='action', action='store_const', const='open_dashboard')
    view.add_argument('--open-support', dest='action', action='store_const', const='open_support')
    action = parser.parse_args().action

    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The process holds this lock until exit. Keep the file so concurrent starts
    # all acquire the same inode, including after a crash.
    with (BASE / 'companion.lock').open('a') as instance_lock:
        try:
            fcntl.flock(instance_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if action:
                ledger = Ledger()
                try:
                    ledger.request_action(action)
                finally:
                    ledger.close()
            return
        run_companion(action)


def run_companion(action):
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS + SUPPORT_CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    logo = pathlib.Path(__file__).resolve().parent / 'assets' / 'h2.svg'
    if logo.is_file():
        try:
            Gtk.Window.set_default_icon_from_file(str(logo))
        except GLib.Error:
            pass
    window = Companion()
    window.show_all()
    if action:
        def open_requested_view():
            if action == 'open_support':
                window.open_support()
            else:
                window.open_dashboard()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(open_requested_view)
    Gtk.main()


if __name__ == '__main__':
    main()
