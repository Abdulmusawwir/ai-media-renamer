# Security policy

## Supported versions

Only the **latest GitHub release** receives security fixes. Older installs should update (or reinstall the latest installer) before reporting an issue, so we know the problem still exists in the current build.

## Reporting a vulnerability

Please **do not open a public issue** for a suspected security problem.

1. Go to the repository’s **Security** tab and choose **Report a vulnerability** (private security advisories are enabled for this repository).
2. Include: the affected app version, your Windows version, clear reproduction steps, the impact you believe it has, and any relevant logs or screenshots.
3. **Redact private file names, folder paths, and media details first, and never attach private media files, tokens, or secrets.** Install logs live in `%APPDATA%\ai-media-renamer\logs` (setup failures in `%APPDATA%\ai-media-renamer\cache\debug.log`) — strip personal paths before sharing excerpts.

A maintainer will triage privately on a best-effort basis (this is a small project, so there is no response-time SLA), coordinate a fix and disclosure timeline with you, and credit you in the release notes if you’d like.

## Scope notes for reporters

- The desktop app serves its local backend on loopback only, protected by a random per-launch token; browser/CLI modes bind loopback by default, with optional bearer-token LAN auth (`AMR_AUTH_ENABLED=1`).
- Setup downloads (runtime, models, FFmpeg, ExifTool) are checksum-verified before use; plain-HTTP download URLs are rejected.
- The installer is signed for the in-app updater but is **not** Authenticode code-signed, so Windows may show an “unknown publisher” warning. Only download from the official [Releases page](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest), and compare the SHA-256 digest shown there if you’re unsure about a file. Suspected tampered downloads are welcome reports via the private route above.
- Analysis itself runs entirely locally; see [PRIVACY.md](PRIVACY.md) for what does and doesn’t leave your machine.
