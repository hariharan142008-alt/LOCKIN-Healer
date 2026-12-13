"""Pure local Study and drift calculations, using Unix timestamps in seconds."""
from dataclasses import dataclass

EARLY_SENTENCE = 'I am choosing to stop studying early'
DEFAULT_DOMAINS = ('primevideo.com', 'hotstar.com', 'disneyplus.com', 'twitch.tv',
                   'steampowered.com', 'store.steampowered.com', 'epicgames.com', 'roblox.com')
DEFAULT_LEISURE_APPS = ('steam.desktop', 'com.valvesoftware.Steam.desktop', 'spotify.desktop',
                        'com.spotify.Client.desktop', 'discord.desktop', 'com.discordapp.Discord.desktop')
DEFAULT_LABELS = {
    'org.gnome.Nautilus.desktop':'Neutral', 'org.gnome.Evince.desktop':'Study',
    'org.gnome.Papers.desktop':'Study', 'org.gnome.TextEditor.desktop':'Study',
    'steam.desktop':'Leisure', 'com.valvesoftware.Steam.desktop':'Leisure',
    'spotify.desktop':'Leisure', 'com.spotify.Client.desktop':'Leisure',
    'discord.desktop':'Leisure', 'com.discordapp.Discord.desktop':'Leisure',
}

def remaining(end, now):
    return max(0, int(end - now)) if end is not None else 0

def active(session, now):
    return bool(session and session['status'] == 'active' and now < session['ends_at'])

def can_exit(requested_at, phrase, now):
    return requested_at is not None and now - requested_at >= 60 and phrase.strip() == EARLY_SENTENCE

def drift_due(active_seconds, threshold_minutes, recent, previous, now, snooze_until=0):
    if active_seconds < threshold_minutes * 60 or now < snooze_until: return False
    recent_known = sum(recent.get(k, 0) for k in ('Study','Leisure','Neutral'))
    previous_known = sum(previous.get(k, 0) for k in ('Study','Leisure','Neutral'))
    if recent_known == 0: return False
    share = recent.get('Leisure', 0) / recent_known
    prior = previous.get('Leisure', 0) / previous_known if previous_known else None
    return share > 0.5 or (prior is not None and recent.get('Leisure',0) > 0 and share > prior + 0.05)
