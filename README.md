# LOCKIN / H²

**Android 1.8.0 · Linux desktop and Chrome extension · Healer AI**

This repository contains the Android app at its root, the [Linux companion](linux/README.md), and the [optional Healer cloud service](cloud/README.md). It is a voluntary digital wellbeing and study tool. The cloud source is deployment-ready for local testing; it is not a live hosted service.

## Model setup

On Linux, install Ollama from its official site and run `ollama pull qwen3:8b`. Optionally install `qwen2.5:3b` for a smaller fallback. Healer automatically uses an installed model from this list via loopback. These are upstream pretrained models, not weights created by LOCKIN. Model weights, personal data, APKs, local experimental checkpoints, and credentials are not included in this source release. See [Healer on Linux](linux/healer/CHAT.md) for setup, model scope, and reproducible custom-model training.

## Android focus features

LOCKIN is a local-first Android focus app for short-form scrolling habits. It uses a fixed five-minute daily limit for selected apps and opted-in browsers, then sends the app or browser to the Home screen and offers a wellbeing suggestion.

## What it does

- Includes Instagram and YouTube in the fixed, non-editable five-minute daily limit; other installed apps can be selected too.
- Can count an entire opted-in Chrome or Samsung Internet session toward that same limit. This includes unrelated browsing in that browser.
- Uses Android Usage Access plus a local foreground timer while the Accessibility Service is active to measure selected-app time.
- Counts accessible scroll events as an estimate. Android does not expose a reliable count of every Reel or Short watched.
- Can return a selected app or opted-in browser to Home when the shared limit is reached.
- Supports user-entered website hosts encrypted with AES-GCM and Android Keystore. Matching host and subdomains can be blocked in opted-in supported browsers when the browser exposes its address bar.
- Keeps reminders silent from 2:00 AM through 6:59 AM; the limit and blocking remain active.
- Keeps usage data and rules on the device. It does not send browsing history, page text, or current browser hosts to a server.

## How strict is it?

**Strict when configured; not impossible to bypass.** With Usage Access and Accessibility enabled, selected apps and an opted-in browser share a hard five-minute daily limit. Reaching it sends the current selected app or browser Home. Browser-wide counting is designed to keep working even when the browser hides the current website address.

Android still allows the device owner to disable permissions or Accessibility, switch browsers, clear app storage, or uninstall LOCKIN. Website-host matching depends on what each browser exposes, and the app cannot disable private browsing everywhere. The scroll counter is an estimate, not an exact Reel or Shorts watch counter. LOCKIN is a self-management aid, not a tamper-proof parental-control system or exhaustive adult-content filter.

## Setup

1. Install and open LOCKIN.
2. Grant Usage Access so Android can provide selected-app time totals.
3. In **Apps**, choose Chrome or Samsung Internet and accept its disclosure. This counts all use of that browser toward the shared limit, including non-social pages.
4. Enable **LOCKIN limit and scroll tracking** in Android Accessibility settings for live time tracking, scroll signals, and Home-screen blocking.
5. In **Settings**, optionally add website hosts to the encrypted blocklist.

Reminders are silent from 2:00 AM to 7:00 AM local time. Blocking stays active overnight.

## Build

Open this project in Android Studio with JDK 21 and Android SDK Platform 35. Build the `app` debug configuration. The application ID remains `com.example.scrollpause` so updates preserve existing app data and permissions when signed with the same key.

## Healer

Open **Healer** from the bottom navigation. Chats stay in memory and are cleared on closing the screen or pressing Clear chat.

- **Phone model** uses LiteRT-LM and Qwen3 0.6B for offline inference. Download the verified [Qwen3-0.6B model file](https://huggingface.co/litert-community/Qwen3-0.6B/resolve/8d42ab5f1db14cad987fac57aeb17d070f9e180d/Qwen3-0.6B.litertlm) and select Import offline model. The import checks its exact size and SHA-256 hash.
- **Paired laptop** uses the existing Ollama installation through an authenticated USB connection. From the Linux project root, run the command in the [Healer guide](linux/healer/CHAT.md). It pairs a debug-signed installation of LOCKIN through authorized ADB. Keep the relay running while the laptop is used for inference.
- **Cloud** in version 1.8.0 connects to the private HTTPS service described in the [Healer Cloud project](cloud/README.md). Sign-in is explicit, starts a fresh chat, and stores the session credential only in memory. Cloud inference requires a deployed and configured service.
- Use the laptop switch to keep a conversation entirely on your phone. If USB inference is unavailable, the app can use its installed phone model. Local and USB modes need no cloud API key or subscription. Cloud mode requires a configured service and its sign-in credential.

Phone inference loads the model for each reply and releases it afterward. Keep prompts and conversation history short on memory-constrained phones. Healer can make factual errors. Serious safety concerns should be discussed with a trusted person or professional.

## Privacy and technical limits

Selected-app totals use Android Usage Access records, which may be delayed, with a local foreground timer while Accessibility is running. Browser host matching reads only an address-bar node; it does not inspect page text. A browser update can change or hide that node. Site-specific blocking can therefore miss a page even while the whole-browser timer remains active.

Custom rules are encrypted at rest and have no in-app remove action. Android **Clear storage** or uninstall can erase the rules and encryption key. Time totals cover whole-app/browser use, not only Reels or Shorts. LOCKIN does not identify each video reliably.

The Accessibility API is used for app-time enforcement and scroll-event measurement; LOCKIN is not an accessibility tool. Review the in-app disclosure before enabling the service.
