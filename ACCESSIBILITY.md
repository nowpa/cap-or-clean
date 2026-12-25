# Accessibility

CapOrClean is a CLI plus Markdown/JSON/SARIF output; there is no
web UI. The plain format (`--plain`) is ASCII-only for screen
readers and log scrapers, findings never rely on colour or emoji
alone (rule id, file, and line are always text), and README
badges carry alt text. The demo GIF in `docs/assets/` is
decorative; the same output is quoted verbatim as text in the
README. Report an accessibility barrier as an issue.
