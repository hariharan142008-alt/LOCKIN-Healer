# DEVIL for Linux — DEVelopment In Life

**Status: Under active development.** Formerly LOCKIN. Features and platform coverage are evolving.

A local Chrome focus extension with a GNOME desktop companion. Android and Linux data are separate.

## Current setup

Load the `extension` folder through Chrome's Developer mode, copy its extension ID, and run:

```bash
python3 desktop/connect_companion.py YOUR_EXTENSION_ID
./desktop/install-gnome-helper.sh
./desktop/install-desktop.sh
python3 desktop/lockin.py
```

After updating the extension, reload it in `chrome://extensions`. After installing or updating the GNOME helper, log out and back in, then enable it with `gnome-extensions enable lockin-activity@local`. The helper exposes its version and focused application ID to other applications in the same user session; it does not expose window titles or document contents.

Review the scripts before running them. The helper and autostart installers refuse to overwrite existing files. You can disconnect them by disabling `lockin-activity@local`, removing its user extension folder, removing `~/.config/autostart/lockin-focus.desktop`, and removing `~/.config/google-chrome/NativeMessagingHosts/com.lockin.focus.json`.

## Browser limits

Instagram, all YouTube (including youtu.be), TikTok, Reddit, Facebook, X, and Snapchat share five minutes per local day. Netflix has a separate 45-minute daily limit. Only active Chrome tabs are counted and blocked. Other sites remain accessible. At the limit, the current tab is redirected to an original mindfulness-inspired note. Timers reset at local midnight. The companion shows a desktop reset window if it is running over midnight, or after its next start when it recorded an earlier day.

The extension normally pauses time when Chrome considers the laptop idle or locked. For Netflix only, an audible tab can continue to count while the desktop is idle and Chrome is focused; a locked screen is excluded. Muted playback, browser and operating system behavior, and sleep can still cause missed or extra time. On unobserved intervals it caps catch-up at 35 seconds. This is an estimate, not a tamper-proof clock.

## Desktop notebook and breathing

Click the brain companion for a date selector, app and supported-site time, and categories that you choose: Study, Leisure, Neutral, or Unclassified. These are labels, not an automatic judgment of productivity. App and site records overlap when browsing, so don't add them as unique totals. Supported-site history requires both the Chrome bridge and GNOME helper. Other browser sites are not recorded by domain. The helper polls the focused app approximately every five seconds while the session is active and unlocked. Events can be missed; Chrome's tracked-site indication may be stale for up to 40 seconds.

A breathing reminder defaults to every 20 active minutes, adjustable from 15 to 120 minutes or disabled in the notebook. It opens a small desktop window with a Later button; it does not force a break. The silent visual guide lasts three minutes with four-second inhale, hold, exhale, and hold phases. Breathe comfortably and stop or skip holds if uncomfortable. The guided recording is not included: to use one, put your own licensed recording at `desktop/assets/breathing-guide.m4a` and enable it in Settings; while it plays, follow the recording rather than an independently timed visual cadence. The companion uses GStreamer for playback and stops audio when the guide closes. The optional quiet 40 Hz tone uses `gst-launch-1.0`, if available. Voice and tone are off by default; 40 Hz focus or health benefits are unproven. System volume also controls loudness.

## Healer and offline activities

Click **Healer** below the desktop brain or open the **Healer** tab in the notebook. The Chrome pause page still opens this tab through **Find an offline activity**. From the Linux project directory, `/usr/bin/python3 desktop/open-app.py --support` is the direct launcher.

Healer uses an installed Qwen model through Ollama on this laptop for open-ended chat, tutoring, and writing. It remembers recent turns and can plan from a deadline and the amount of work left even when the message has typos. Its smaller custom model remains available if Qwen cannot respond. Chat stays on the device and clears when you close the notebook. Healer offers **Help from a person** for situations that need human support.

The [chat guide](healer/CHAT.md) covers training and review. The [earlier v0 project guide](healer/README.md) documents the separate byte model and its Kotlin runtime.

## 21-day social commitment

In the notebook's Settings, you can explicitly start a 21-day commitment. It blocks Instagram, YouTube, TikTok, Reddit, Facebook, X, and Snapchat in the supported Chrome extension, including already open matching tabs. Netflix keeps its separate 45-minute daily limit; Study mode can still block it. The commitment ends automatically, and an **Emergency stop commitment** button is available in Settings if you need access. It does not prevent uninstalling or disabling the extension, does not cover other browsers, and can be affected by system clock changes. Do not rely on it to block every route or to secure essential services. The companion and extension must be updated and connected; this feature does not sync to Android.

## Study, drift and reflection

Start Study from the Today button or by right-clicking the brain. Presets are 25, 50 and 90 minutes; custom blocks are 10–180 minutes. The end time is stored as a wall-clock timestamp in the local database and sent to Chrome, so it can persist across restart, suspend and midnight. Chrome installs persistent rules for the listed social sites, Netflix and configurable entertainment domains, and redirects already open matching tabs. These controls are not unbypassable. Chrome must be updated and have its requested site permissions approved. If the companion is stopped during a session, Chrome keeps its last known end time and rule; ending early requires the companion.

The GNOME helper minimizes the focused application if it matches a user-labelled Leisure app or the default Steam, Spotify and Discord IDs, only while Study is active. Firefox is blocked by default during Study; you can allow it in Settings, but its websites will then be unprotected. GNOME applications may report different IDs and windows may not be minimizable. GNOME caches extension code, so this helper upgrade requires signing out and back in. The Study dialog warns when the old helper is still active.

Early exit is available in the Study dialog after a 60-second wait and the sentence shown there. Completed and early-ended sessions are recorded separately. The focus page offers an urge note and a one-minute breathing request. Urge notes store a timestamp and broad category, not a URL; they are counts of logged urges, not proof that an urge was resisted.

Outside Study, an optional five-to-ten-second pause appears before listed entertainment loads; Settings has the off switch, late-night hour and hostname list. The pause temporarily keeps the requested address in extension memory so Continue can return to it, but DEVIL does not save it to disk. If Chrome suspends the extension and the address is lost, reopen the site. Chrome itself maintains its own browser history. Your social and Netflix daily limits still apply.

While the companion is active and unlocked, local five-second samples support optional drift check-ins after 90 active minutes by default, adjustable in Settings. A five-minute gap begins a new session. User-assigned labels override suggested defaults; unclassified time is not assumed productive or leisure. The Today section reports local daily/weekly study totals, early endings, logged urges and longest active session. Activity samples are estimates, and the desktop app and site records can overlap.

The notebook has Today, Breathe, Quiet time, Journal and Settings sections. A per-user DEVIL application launcher is provided. Existing installation and vault paths retain their original names so current data remains accessible. Open Journal and choose **Set up encrypted journal** to create `~/Documents/H2 Vault/H2-vault.json`. Choose a password locally and securely save the one-time recovery key. The app verifies encrypted copies before removing entries from the old live journal table. Cancelling setup leaves the current journal untouched. Existing backups, SQLite journals or storage snapshots may still contain earlier unencrypted copies. File dates and vault metadata are visible; entry contents are encrypted. Opening the folder itself is not face-protected.

Unlock the journal using the password or recovery key, choose the date, and type to save encrypted entries. Locking or closing the notebook removes the app's in-memory key reference. Clearing activity history does not remove encrypted journal entries. Losing both the password and recovery key makes the vault unrecoverable; keep an independent backup of the vault file and recovery key.

Activity totals, user labels, settings and study data remain unencrypted locally at `~/.local/share/lockin-focus/activity.sqlite3`; Chrome's separate counters use Chrome local storage. The bridge state is in `~/.local/share/lockin-focus/state.json`; the focused-app helper policy is in `helper-policy.json` in the same folder. The notebook can clear activity history without resetting Chrome limits; categories and settings remain. No URLs, page contents or window titles are stored by the companion, and no analytics or cloud service is included.

## Limits

Chrome is the only supported website blocking browser. During Study the GNOME helper tries to minimize Firefox by default; Firefox can be explicitly allowed in Settings, and other browsers, Chrome profiles, private modes, disabling components or changing the system can bypass protection. Incognito and Guest mode have not been disabled. A normal user-controlled laptop cannot make these restrictions impossible to bypass. Wayland may ignore always-on-top and global position requests. There is no exact Reel counter, exhaustive app/website coverage, PDF content understanding, verified quote library, or cross-device sync. This version needs real-use validation after the helper is enabled.

## Google sign-in and synchronization

Google sign-in, encrypted cross-device sync, and globally unique usernames are not implemented or active. They require a Google Cloud project and desktop OAuth client, plus a separately hosted service with server-side identity verification and a database enforcing unique usernames. No provider or backend credentials are included.

Preparation for a future implementation:

1. Create a project in Google Cloud Console and configure its OAuth consent screen and test audience. Enable the Google Drive API if encrypted Drive storage is chosen.
2. Create an OAuth client of type Desktop app. Keep any downloaded configuration on your device; never paste credentials or passwords into chat. Desktop apps use the system browser and a loopback redirect with PKCE: https://developers.google.com/identity/protocols/oauth2/native-app
3. Provision a backend with a database that enforces a normalized username uniqueness constraint and verifies Google-issued ID tokens server-side. Obtain a deployment URL and configure the intended privacy policy and authorized audience.
4. Implement and test encrypted sync separately, including independent key recovery, first-device enrollment, conflict handling and offline behavior, before sending data. Google sign-in alone is not the encryption key.

These are prerequisites only: no Google account, Drive file or remote database is created by this application today.

Face-only access is not implemented. No secure biometric-to-vault-key integration has been verified. A normal file-manager folder cannot be made securely face-only by hiding its contents in the app. No system authentication settings were modified.
