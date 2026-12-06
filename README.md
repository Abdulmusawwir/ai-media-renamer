<div align="center">

<img src="assets/header.png" alt="AI Media Renamer" width="760">

# Your media library, organized by AI. In minutes, not weekends.

**Stop hunting through "final_v3_ACTUAL.mp4".**

AI Media Renamer looks at every video, photo, document, and audio file you throw at it — understands what's actually inside — then renames, categorizes, and tags everything so your library finally makes sense. Analysis runs **100% on your own machine**. No cloud, no uploads, no subscriptions.

[![Latest release](https://img.shields.io/github/v/release/Abdulmusawwir/ai-media-renamer?label=latest%20release&style=flat-square)](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/Abdulmusawwir/ai-media-renamer/total?label=downloads&style=flat-square)](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-blue?style=flat-square)

**[⬇ Download for Windows](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest)** — free installer, one-click in-app setup, no accounts.

</div>

<details>
<summary><strong>Contents</strong></summary>

- [Why you'll love it](#why-youll-love-it)
- [What it looks like](#what-it-looks-like)
- [What it handles](#what-it-handles)
- [Download and install](#download-and-install)
- [Run from source](#run-from-source)
- [Who it's for](#who-its-for)
- [What's new](#whats-new)
- [Support the project](#support-the-project)

</details>

---

## Why you'll love it

**You lose hours every week to a messy media library.** Downloads folder full of `IMG_5821.jpg` and `Recording_004.m4a`. A freelance folder where every edit is `final_final_v2_really.mp4`. Your DaVinci or Premiere timeline is chaos because nothing has a name you can find.

This is the tool that fixes it.

- **Drop in your mess → get back order.** One click starts the AI. It samples a representative frame from every video, reads every document, transcribes every voice note, and figures out what each file is.
- **Names you'd actually search for.** `IMG_5821.jpg` becomes `quran_carving_ornate_detail.jpg`. `Recording_004.m4a` becomes `voice_note_team_standup_notes.m4a`.
- **Metadata written *into* the file — not a spreadsheet you'll ignore.** DaVinci Resolve and Premiere Pro read it natively; Explorer surfaces the EXIF keywords on images. Search "drone" and everything drone-related shows up.
- **Private by design.** Analysis runs locally with llama.cpp, downloaded once by setup. Your family videos and client work are never uploaded.
- **Safe.** Nothing is touched until you hit Commit, and one click on **Rollback last batch** reverses it.

---

## What it looks like

<div align="center">

![AI picks a name, category, and tags for every file](assets/screenshot-staging.png)

*AI reviews every file and proposes a filename, category, and searchable tags — all in one editable table.*

<img src="assets/screenshot-setup.png" alt="In-app AI setup asks what you organize and downloads what you need" width="640">

*One-click in-app setup asks what you organize (videos, photos, docs, audio…) and downloads exactly what you need — in a minimal window styled like the app.*

</div>

---

## What it handles

| | What the AI does for it |
|---|---|
| 🎬 **Videos** | Watches a frame, reads the audio track, names the shot (`beach_sunset_drone_pan`) |
| 📷 **Photos** | Understands the subject, adds tags Explorer can search |
| 📄 **Documents** | Reads PDF, DOCX, XLSX, CSV, PPTX, TXT, MD, RTF and names them by content |
| 🎧 **Audio** | Transcribes voice notes locally, names them from what was said |
| ♻️ **Duplicates** | Spots near-identical photos, videos, and audio before they double your clutter |

---

## Download and install

1. Download the `AI Media Renamer_*_x64-setup.exe` installer from the [Releases page](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest) — per-user, no admin, no accounts.
2. Run it and launch the app. If AI isn't set up yet, a banner offers one-click setup in a dedicated window: it downloads the llama.cpp runtime and a model that fits what you organize (videos, photos, docs, audio). This happens **once**; afterwards everything runs locally.
3. Add files by drag-and-drop, the native picker, or the folder browser → **Run AI Analysis** → review in the staging table → **Commit** (one-click Rollback reverses the batch).

**Good to know before you install:**

- **First setup needs internet** to download the runtime and model — a few hundred MB for the light choices, several GB for the highest-quality vision model. Analysis itself never uploads anything.
- **Your files stay put until you Commit.** Closing the app window hides it to the tray instead of quitting — click the tray icon (or choose **Show**) to bring it back, **Quit** to exit.
- **Your data lives in `%APPDATA%\ai-media-renamer`** (config, models, sessions, logs), overridable with `AMR_DATA_DIR`. Uninstalling the app leaves that folder in place, so a reinstall finds your models and sessions.
- **Updates are signed and in-app** — "Check for Updates" in Settings or the tray. If you installed an earlier v2.2.6 build, download and reinstall manually: the version number didn't change, so the auto-updater won't offer it.

---

## Run from source

Prefer the command line, or want the full feature list, CLI flags, and system requirements? See [README_TECH.md](README_TECH.md).

```bash
# Browser mode (FastAPI backend + React SPA)
pip install -r requirements.txt
python launch.py
```

For a desktop release build, use the single supported command — `npm run build:desktop` (needs Node 20+ and Rust; see README_TECH.md). Docker, the Windows `start.bat` launcher, manual dev servers, and LAN access options are collected in README_TECH.md under *Other ways to run it*.

---

## Who it's for

- **Content creators & editors** — whose drives are full of untitled exports.
- **Photographers** — drowning in `DSC_####` files that all look alike.
- **Freelancers & small studios** — needing client work organized and taggable.
- **Anyone with a chaotic downloads folder** — you know who you are.

---

## What's new

The current v2.2.6 build is the interface polish release: a guided Analysis flow (Files / Folder / Recent switcher, live result cards, per-file status), a minimal in-app setup window with the main window visible on launch and instant sidebar navigation, resumable downloads, and an in-app startup-error page instead of a native dialog.

Full history, going back to the v2.0 rewrite, is in [CHANGELOG.md](CHANGELOG.md).

---

## Support the project

If this saves you a weekend a month, consider [sponsoring the project on GitHub](https://github.com/sponsors/Abdulmusawwir) — it funds development and testing.

[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4%EF%B8%8F%20GitHub%20Sponsors-blue?style=flat-square&logo=githubsponsors)](https://github.com/sponsors/Abdulmusawwir)

---

<div align="center">

**Made with ❤️ from Tanzania by [Abdul Musawwir](https://github.com/Abdulmusawwir)**

Free forever · Runs on your machine, not ours

</div>
