<div align="center">

<img src="assets/header.png" alt="AI Media Renamer" width="760">

# Your media library, organized by AI. In minutes, not weekends.

**Stop hunting through "final_v3_ACTUAL.mp4".**

AI Media Renamer looks at every video, photo, document, and audio file you throw at it — understands what's actually inside — then renames, categorizes, and tags everything so your library finally makes sense. Analysis runs **100% on your own machine**. No cloud, no uploads, no subscriptions.

[![Latest release](https://img.shields.io/github/v/release/Abdulmusawwir/ai-media-renamer?label=latest%20release&style=flat-square)](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/Abdulmusawwir/ai-media-renamer/total?label=downloads&style=flat-square)](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-blue?style=flat-square)
[![License](https://img.shields.io/badge/license-Community%20(noncommercial%20redistribution)-blue?style=flat-square)](LICENSE)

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
- [Highlights](#highlights)
- [FAQ](#faq)
- [License](#license)
- [Support the project](#support-the-project)

</details>

---

## Why you'll love it

**You lose hours every week to a messy media library.** Downloads folder full of `IMG_5821.jpg` and `Recording_004.m4a`. A freelance folder where every edit is `final_final_v2_really.mp4`. Your DaVinci or Premiere timeline is chaos because nothing has a name you can find.

This is the tool that fixes it.

- **Drop in your mess → get back order.** One click starts the AI. It samples a representative frame from every video, reads every document, transcribes every voice note, and figures out what each file is.
- **Names you'd actually search for.** `IMG_5821.jpg` becomes `quran_carving_ornate_detail.jpg`. `Recording_004.m4a` becomes `voice_note_team_standup_notes.m4a`.
- **Metadata written *into* the file — not a spreadsheet you'll ignore.** DaVinci Resolve and Premiere Pro read it natively; Explorer surfaces the EXIF keywords on images. Search "drone" and everything drone-related shows up.
- **Private by design.** Analysis runs locally with llama.cpp, downloaded once by setup (or reused if you already have one). Your family videos and client work are never uploaded.
- **Safe.** Nothing is touched until you hit Commit, and one click on **Rollback last batch** reverses it.

---

## What it looks like

<div align="center">

<img src="assets/demo.gif" alt="Demo: in the Analysis page, picking a folder, adding a video file, running the AI, and seeing the file marked Done and ready for review" width="760">

*Watch it work: pick a folder → add a file → Run AI Analysis → Done, ready to review.*

![Guided Analysis page: add media from Files, Folder, or Recent, then run the AI](assets/screenshot-analysis.png)

*Start here: add files or a folder, then one click runs the AI.*

![AI picks a name, category, and tags for every file](assets/screenshot-staging.png)

*AI reviews every file and proposes a filename, category, and searchable tags — all in one editable table.*

<img src="assets/screenshot-setup.png" alt="In-app AI setup asks what you organize and reuses your own llama.cpp models when it finds them" width="640">

*One-click in-app setup asks what you organize (videos, photos, docs, audio…) and downloads exactly what you need — or reuses a llama.cpp model you already have, in a minimal window styled like the app.*

<img src="assets/screenshot-models.png" alt="Models page: your llama.cpp launcher scripts grouped per model with a hardware-fit estimate and a rough time per file" width="760">

*Your own models, one click: launcher scripts are grouped per model, with what the GGUF metadata says, a fit estimate for your hardware, and a rough time per file.*

</div>

---

## What it handles

| | What the AI does for it |
|---|---|
| 🎬 **Videos** | Watches frames from across the clip, reads the audio track, names the shot (`beach_sunset_drone_pan`) |
| 📷 **Photos** | Understands the subject, adds tags Explorer can search |
| 📄 **Documents** | Reads PDF, DOCX, XLSX, CSV, PPTX, TXT, MD, RTF and names them by content |
| 🎧 **Audio** | Transcribes voice notes locally, names them from what was said |
| ♻️ **Duplicates** | Spots near-identical photos, videos, and audio before they double your clutter |

---

## Download and install

> [!IMPORTANT]
> **Only download from the official Releases page.** Windows may show an "unknown publisher" warning on first run because the installer is signed for secure in-app updates, but is not code-signed by a certificate authority Microsoft trusts. If you're unsure, compare the download's SHA-256 digest with the one shown for that file on the release page.

1. Download the `AI.Media.Renamer_*_x64-setup.exe` installer from the [official Releases page](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest) — per-user, no admin, no accounts. It's the largest `.exe` file on the page. **Only download from there** — unofficial copies may be tampered with.
2. Run it and launch the app. If AI isn't set up yet, a banner offers one-click setup in a dedicated window: it downloads the llama.cpp runtime and a model that fits what you organize (videos, photos, docs, audio) — or, if you already run llama.cpp with your own models, it uses one of those instead and downloads no model at all. This happens **once**; afterwards everything runs locally.
3. Add files by drag-and-drop, the native picker, or the folder browser → **Run AI Analysis** → review in the staging table → **Commit** (one-click Rollback reverses the batch).

**Good to know before you install:**

- **Windows 10/11 (64-bit).** The installer is built for 64-bit Windows.
- **First setup needs internet** to download the runtime and model — a few hundred MB for the light choices, several GB for the highest-quality vision model (nothing is downloaded when setup finds an existing llama.cpp model). Analysis itself never uploads anything.
- **Your files stay put until you Commit.** Closing the app window hides it to the tray instead of quitting — click the tray icon (or choose **Show**) to bring it back, **Quit** to exit.
- **Your data lives in `%APPDATA%\ai-media-renamer`** (config, models, sessions, logs), overridable with `AMR_DATA_DIR`. Uninstalling the app leaves that folder in place, so a reinstall finds your models and sessions.
- **Updates are signed and in-app** - "Check for Updates" in Settings or the tray. If an update you expect isn't offered, download the latest installer from the Releases page and reinstall.

---

## Run from source

Prefer the command line, or want the full feature list, CLI flags, and system requirements? See [README_TECH.md](README_TECH.md). Browser mode needs Python 3.10+; analysis also needs FFmpeg 6+ and ExifTool 12+ installed (the desktop setup installs its own copies automatically).

```bash
# Browser mode (FastAPI backend + React SPA)
pip install -r requirements.txt
python launch.py
```

For a desktop release build, use the single supported command — `npm run build:desktop` (needs Node 20+ and Rust; see README_TECH.md). Docker, the Windows `start.bat` launcher, manual dev servers, and LAN access options are collected in [README_TECH.md](README_TECH.md#other-ways-to-run-it) under *Other ways to run it*. Want to help improve it? See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Who it's for

- **Content creators & editors** — whose drives are full of untitled exports.
- **Photographers** — drowning in `DSC_####` files that all look alike.
- **Freelancers & small studios** — needing client work organized and taggable.
- **Anyone with a chaotic downloads folder** — you know who you are.

---

## Highlights

- **Guided Analysis flow** — Files / Folder / Recent source switcher, live result cards, and per-file status while the AI works.
- **One-click in-app setup** in a minimal window, with the main window visible on launch, instant sidebar navigation that keeps pages alive (and collapses on narrower windows), and resumable downloads if the connection drops.
- **Friendly failure handling** — setup and startup problems show in-app pages with logs and retry options instead of native dialogs.
- **Bring your own model** — already run llama.cpp with your own GGUF files? The Models page finds them (and your launcher scripts) and loads one with a click; setup reuses it instead of downloading anything.
- **Made for big folders** — a crashed batch resumes where it stopped, identical files are analyzed once, and the model is unloaded after 10 idle minutes so your PC gets its memory back.

Full release history, going back to the v2.0 rewrite, is in [CHANGELOG.md](CHANGELOG.md).

---

## FAQ

<details>
<summary><strong>Does it work without internet after setup?</strong></summary>

Yes. Once setup has downloaded the runtime and model (or picked up a llama.cpp model you already had), analysis is 100% local and works fully offline. Internet is only used when you run setup again or check for updates.

</details>

<details>
<summary><strong>Do I need a powerful PC?</strong></summary>

No. It runs on the CPU alone — just slower. A GPU with enough VRAM makes it much faster, and the Models page shows a fit estimate plus a rough time per file for each model before you load it, so you can see what your machine can take. The app also unloads the model after 10 idle minutes to give the memory back.

</details>

<details>
<summary><strong>Can I use my own model?</strong></summary>

Yes. If you already have llama.cpp (or just a `.gguf` file), the Models page lists what it finds on your machine and loads it with one click, keeping the flags from your launcher scripts. Setup can also reuse it instead of downloading a model. Any GGUF that llama.cpp can run works; the app shows a fit estimate for your hardware.

</details>

<details>
<summary><strong>Can I use it for client or commercial work?</strong></summary>

Yes — use is free for personal and commercial projects alike. The license restricts *selling copies*, not using the software in your work. See [License](#license) below.

</details>

<details>
<summary><strong>How do I completely remove my data?</strong></summary>

Uninstalling the app leaves your data folder in place on purpose (so a reinstall keeps your models and sessions). To remove everything, delete `%APPDATA%\ai-media-renamer` after uninstalling — config, models, sessions, and logs all live there. A reinstall would then download models again during setup.

</details>

<details>
<summary><strong>Something failed — where are the logs?</strong></summary>

In the installed app, logs live in `%APPDATA%\ai-media-renamer\logs`, and setup failures are recorded in `%APPDATA%\ai-media-renamer\cache\debug.log`. The in-app startup-error page also has an **Open Logs** button. Please remove private file names and paths before sharing logs publicly.

</details>

---

## License

AI Media Renamer is free to use and modify, including for commercial work. Redistribution is **non-commercial only**: copies (original or modified) may only be shared free of charge, the copyright and license notices must stay in place, redistributions must credit the original author, and modified redistributions stay under the same license. Selling copies of the software itself is not allowed under this license.

The full terms are in [LICENSE](LICENSE). AI models downloaded by setup and third-party components (such as llama.cpp, FFmpeg, and ExifTool) remain under their own licenses — see [THIRD-PARTY.md](THIRD-PARTY.md) for the full list.

---

## Support the project

If this saves you a weekend a month, consider [sponsoring the project on GitHub](https://github.com/sponsors/Abdulmusawwir) — it funds development and testing.

[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4%EF%B8%8F%20GitHub%20Sponsors-blue?style=flat-square&logo=githubsponsors)](https://github.com/sponsors/Abdulmusawwir)

---

<div align="center">

**Made with ❤️ from Tanzania by [Abdul Musawwir](https://github.com/Abdulmusawwir)**

Free forever · Runs on your machine, not ours

</div>
