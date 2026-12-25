# Accessibility

CapOrClean is a CLI plus Markdown/JSON/SARIF output; there is no
web UI. The plain format (`--plain`) is ASCII-only for screen
readers and log scrapers, findings never rely on colour or emoji
alone (rule id, file, and line are always text), and README
badges carry alt text. The demo GIF in `docs/assets/` carries
alt text describing the run and its verdict, and the same
output is quoted verbatim as text in the README, so nothing
depends on the animation. Report an accessibility barrier as an issue.
