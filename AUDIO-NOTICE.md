# Audio sources and runtime credits

The audio72 scores, mappings, electronic voices and review player were authored
for this project. No neural audio model, paid API or microphone is used by this
recorded-input build. Existing visual runtime licenses remain separate.

The installed native runtime uses DawDreamer0.8.3 (GPL-3.0), with its bundled
Faust libraries2.39.1 and physical-modeling/formant instruments. These are
computed instruments, not evidence of recorded acoustic realism. See the
[DawDreamer license](https://github.com/DBraun/DawDreamer/blob/v0.8.3/LICENSE)
and [Faust library licenses](https://github.com/grame-cncm/faustlibraries).
Retain their notices and applicable licensing obligations when distributing
runtime/code; this document does not relicense third-party software.

Two worlds use selected public CC0 recordings:

- [Versilian Community Sample Library](https://github.com/sgossner/VCSL),
  revision`c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e`: Kawai grand-piano
  sustains. Versilian Studios / Sam Gossner.
- [VSCO2 Community Edition](https://github.com/sgossner/VSCO-2-CE),
  revision`440300901dfe9275fd84e0b7763af1f8443ae62e`: cello-section sustains.
  Recordings by Sam Gossner and Simon Dalzell; cutting by Elan Hickler/Soundemote.

Exact paths, public URLs, blob hashes, SHA256s and audited MIDI roots are in
`research/AUDIO72_SAMPLE_ASSETS.json`. The local manifest adds private filesystem
locations; source binaries stay in`.local/owner72/assets/`. Filename octave
conventions were checked against decoded PCM before the full render: their C3
is approximately261.6Hz (MIDI60). The initial incorrect-register pilot remains
preserved and is excluded from the catalogue.

Objective meters use the existing MIT-licensed
[Earshot](https://github.com/Leonxlnx/earshot) source already retained in the
enhanced Chamber checkout. The research source pins record its revision;
measurement reports fingerprint the actual imported feature module. Meters
are not a listening judgment or an independent claim of musical quality.

NumPy, SciPy, Numba and SoundFile are existing dependencies. FFmpeg prepares
local audition containers. Source repositories and papers investigated without
integration are listed in the research report; they are not runtime dependencies.
