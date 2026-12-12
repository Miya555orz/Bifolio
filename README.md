# Bifolio Media Assets

This orphan branch stores large demo video and GIF assets so that users cloning `main` with `--single-branch` or downloading the source ZIP do not have to download heavy media files.

## Files

- `docs/assets/demo.gif` (6.7 MB) — README interactive demo GIF
- `docs/showcase/4号位_视觉与答辩兜底/03_演示视频/Bifolio_答辩断网兜底_1080p.mp4` (5.8 MB) — 1080p offline defense demo video

## Fetch media locally (optional)

```bash
git fetch origin media
git checkout origin/media -- docs/
```