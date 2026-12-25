# Local library comparison

Use this workflow to calibrate broad production properties such as dynamics,
brightness, vocal space and activity. It uses fixed-size numeric descriptors
of a short local excerpt. It does not export recordings, retain note or
rhythm sequences, or train a model to reproduce a song.

## What the project tried

- **Dec 22, BodyCanvas 690.** The project tested local-library retrieval using
  normalized spectral-band energy, stereo width, spectral flux, dynamics and
  related statistics. It measured 423 usable files from a partly targeted
  sample, then compared experiment outputs with selected references. The
  selection method introduces sampling bias. The retained implementation is
  a handcrafted feature search, not evidence of a learned embedding model.
- **Dec 25, BodyCanvas 770 → 771, Codex.** The owner asked to compare renders
  with similar local tracks. The study selected nine reference excerpts,
  compared pulse and dynamics, and separated a tuning input from held-out
  vocal inputs. The checked Telegram reply reports the nine-track gallery.
- **Dec 25, BodyCanvas 780 → 781, Codex.** A follow-up used the frozen gallery
  to compare varied arrangement candidates. The experiment logs show a grid,
  controls, and holdouts. The retained evidence supports iterative
  comparison and selection rather than gradient descent through audio.

See the [reviewed exchange excerpts](../conversations/library-comparison.md).
The reference identities, feature dumps, media and private paths remain local.

## Reproduce the comparison locally

Requires Python 3 and FFmpeg. Use a small directory of audio you have access
to and place the baseline and candidate renders outside that directory.

```sh
python3 workflows/library-comparison/compare.py baseline.wav ./references \
  --candidate candidate-a.wav --candidate candidate-b.wav --seconds 24 --top 5
```

This portable implementation uses five coarse descriptors and robust scaling
across the reference pool. It ranks references by distance to the baseline,
freezes that gallery for the current report, then scores every candidate
against the same gallery median. This is a simplified reimplementation.
The output contains local filenames, so inspect it before sharing.

Use identical inputs, durations and level treatment when comparing generator
settings. Search a bounded grid of broad controls such as backing level,
brightness, space and activity. Retain the baseline and change one variable
at a time for diagnosis. Use a separate input and reference set for the
final check. A smaller distance only means a closer match on these broad
features. Check by listening before adopting a setting.
