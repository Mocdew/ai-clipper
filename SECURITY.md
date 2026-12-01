# Security Policy

## Supported versions

Only the latest release gets security fixes.

## Reporting a vulnerability

Please **do not** open a public issue. Report it privately through
[GitHub security advisories](https://github.com/Mocdew/ai-clipper/security/advisories/new).
Include steps to reproduce and the version you used. You'll get a reply within 7 days.

AI Clipper runs yt-dlp and ffmpeg on URLs and files you give it, and optionally sends
transcripts to the LLM provider you configure. Issues in those areas (command injection,
path traversal, leaking API keys into logs or outputs) are especially welcome.
