# Third-party components and licenses

AI Media Renamer’s own code is distributed under the terms in [LICENSE](LICENSE). This page lists the major third-party components the app uses or downloads, and the license each is distributed under upstream. It is an informational index, not legal advice — the upstream license text for each component prevails if anything here disagrees with it.

Compiled in December 2026 from `requirements.txt`, `frontend/package.json`, and installed package metadata. Versions are omitted on purpose so this list doesn’t go stale; the lock/manifest files in the repo carry exact versions.

## Downloaded at setup time

Setup downloads these tools for you, or the app uses them when present. Each stays under its own license:

| Component | Used for | License (upstream) |
|---|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) (`llama-server`) | Local AI inference | MIT |
| [FFmpeg](https://ffmpeg.org/legal.html) (full build from gyan.dev) | Video frame extraction, audio handling | GPL-3.0 for the gyan.dev full builds; upstream FFmpeg is LGPL-2.1-or-later or GPL depending on build options — see ffmpeg.org/legal |
| [ExifTool](https://exiftool.org/) | Reading/writing file metadata | Artistic License 1.0 or GPL (dual-licensed) |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) models | Local audio transcription models | MIT (see each model card) |
| [Chromaprint / fpcalc](https://acoustid.org/chromaprint) (optional) | Audio fingerprinting for duplicate detection, when installed | LGPL-2.1-or-later |
| GGUF models — [Qwen2.5-VL](https://huggingface.co/Qwen) / Qwen2.5 text models and their `mmproj` projectors | Vision and text AI models, downloaded from Hugging Face | Model-specific terms (Tongyi Qianwen license for Qwen models) — always check the individual model card for commercial-use terms before redistributing a model |

## Python libraries (direct dependencies)

From `requirements.txt`. “Dev/build” tools are used to test and package the app; they are not shipped as app code.

| Library | License |
|---|---|
| FastAPI | MIT |
| uvicorn | BSD-3-Clause |
| pydantic | MIT |
| websockets | BSD-3-Clause |
| python-multipart | Apache-2.0 |
| PyJWT | MIT |
| httpx | BSD-3-Clause |
| requests | Apache-2.0 |
| openai (Python client, used against the local server) | Apache-2.0 |
| huggingface-hub (model downloads) | Apache-2.0 |
| faster-whisper | MIT |
| pdfplumber / pdfminer.six | MIT / MIT |
| python-docx | MIT |
| openpyxl | MIT |
| python-pptx | MIT |
| ImageHash | BSD-2-Clause |
| rich | MIT |
| cryptography (transitive floor for pdfminer.six) | Apache-2.0 OR BSD-3-Clause |

Key transitive runtime libraries: NumPy (BSD-3-Clause family), SciPy (BSD-3-Clause), Pillow (MIT-CMU), PyAV (BSD-3-Clause; note PyAV wheels bundle FFmpeg libraries — see the FFmpeg entry above), CTranslate2 (MIT), tokenizers (Apache-2.0), onnxruntime (MIT, optional voice-activity detection).

Dev/build tools: pytest, pytest-cov, ruff, mypy (all MIT); PyInstaller (GPL-2.0-or-later with its special exception allowing distribution of apps built with it).

## Frontend libraries (direct dependencies)

From `frontend/package.json`. Upstream license fields in `node_modules` package manifests.

| Library | License |
|---|---|
| React, React DOM, React Router, TanStack Query / Table / Virtual, Zustand, Framer Motion, Recharts, React Dropzone | MIT |
| Lucide React (icons) | ISC |
| Tauri JS API and plugins (`@tauri-apps/*`) | MIT OR Apache-2.0 (your choice) |

Dev/build tooling (Vite, TypeScript, Tailwind CSS, Vitest, Testing Library) is MIT/Apache-2.0 respectively and is not shipped in the app bundle.

## Desktop shell (Rust)

[Tauri v2](https://tauri.app/) is dual-licensed MIT / Apache-2.0 (your choice). Its Rust dependency crates are listed with their own licenses in `src-tauri/Cargo.lock` — most are MIT, Apache-2.0, or BSD-family, and the lockfile is the authoritative list.

## Vendored agent skills (development only, not shipped in the app)

Three text-only skills from [emilkowalski/skills](https://github.com/emilkowalski/skills) are copied into `.opencode/skills/` (`review-animations`, `remove-animations`, `improve-animations`, plus their reference docs) so coding agents get consistent motion-review rules. They are not imported by the app, not part of any build, and carry no executable scripts here. Pinned to upstream commit `f2a50de016` (2026-12-02); see `.opencode/skills/PROVENANCE.md` for the exact file list and `.opencode/skills/LICENSE-emilkowalski-skills.txt` for the full license text.

| Component | Used for | License (upstream) |
|---|---|---|
| [emilkowalski/skills](https://github.com/emilkowalski/skills) (vendored subset) | Agent motion-review checklists used in development | MIT — Copyright (c) 2026 Emil Kowalski |

## Fonts and icons

The interface uses system fonts. Icons in the UI come from Lucide (ISC, above); project artwork in `assets/` is the project’s own.

---

*Last reviewed: December 2026. If you redistribute AI Media Renamer, keep this file (or an equivalent notices list) with your distribution, alongside the copyright and license notices the [LICENSE](LICENSE) requires.*
