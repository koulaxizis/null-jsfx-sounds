# Sample set format, versions 1 and 2

Every set is two files with the same name in `sets/kits/` (Drum Kit) or `sets/keys/` (Sample Keys):

- `<id>.flac`: all zones one after another, stereo, 24-bit, 44.1 kHz.
- `<id>.txt`: the zone map, numbers only, separated by commas and new lines (the separators a JSFX
  reads with `file_var()` in text mode), so the native plugins and the web runtime read it with a
  plain number parser.

`<id>.txt`:

| Position | Value |
|---|---|
| 1 | format version (1) |
| 2 | sample rate of the `.flac` (44100) |
| 3 | channels (2) |
| 4 | frames in the `.flac` |
| 5 | number of zones Z |
| then Z rows of 11 numbers, comma-separated | `key_lo key_hi root vel_lo vel_hi rr start len loop_start loop_len choke` |

- `key_lo..key_hi`: the MIDI keys of the zone; `root`: the key at which it plays at its own pitch.
- `vel_lo..vel_hi`: the velocities (1..127) of the zone.
- `rr`: round robin number, 1..n. Zones with the same keys and velocities and another `rr` take turns.
- `start`, `len`: the zone's frames in the `.flac` (from 0).
- `loop_start`, `loop_len`: a sustain loop inside the zone, relative to `start`; `0 0` is none.
- `choke`: 0 none, else a group: a new note of a group stops the notes of the other keys of that
  group (open and closed hi-hat).

`<id>.json` repeats the zones with names and the source file of each, for people and the site.

## Drum Kit roles

Every kit fills the same 16 keys, so a kit can be swapped under a pattern and presets keep their
meaning: 36 Kick, 37 Side Stick, 38 Snare, 39 Rimshot or Clap, 40 Snare 2, 41 Low Tom,
42 Closed Hat, 43 Perc 1, 44 Pedal Hat, 45 Mid Tom, 46 Open Hat, 47 Perc 2, 48 High Tom,
49 Crash, 50 Perc 3, 51 Ride. Hi-hats are choke group 1.

## Sample Keys

An instrument maps its notes over the keyboard: each sampled note (its `root`) covers the keys
nearest to it, a key halfway between two roots going to the higher one (pitched down), with its
velocity layers (softest first) and round robins. The keys outside the sampled range play the
lowest or highest root. Decaying instruments (pianos, guitars, basses, mallets) have no loop
(`0 0`). Sustained ones (Strings, French Horn, Flute, Sax, Organ, Voice Ah) have a sustain loop
in every zone: Sample Keys repeats it for as long as the note sounds, also while Release fades
it after the key is let go. A looped zone ends at its loop end and is followed by three more
frames, a copy of the first three of the loop, so the 4-point interpolation reads across the
jump; `len` counts them, `loop_start + loop_len` is the loop end.

A keys recipe (`recipes/keys/`) names the source's files with a pattern of `{note}` (C4, F#2,
Ab1), `{vl}` (the velocity layer as the source names it), `{rr}` and `{mic}`, the octave the
source's octave 0 sits at, the layers to keep, how far apart the roots are (`min_gap`), the
round robins (`max_rr`), the key range and the longest note (low and high). `parts` lists
several sources of one instrument that share the keyboard (Strings: cellos, violas, violins),
each with its own pattern, octave, layers and range of roots. `loop` gives every note a sustain
loop: `{"mode": "smpl"}` takes the loop of the source's WAV files (their `smpl` chunk),
`{"mode": "auto", "from_s", "len_s", "xfade_s"}` finds one where the audio before the loop start
and before the loop end are most alike in shape and level and the level inside the loop moves
least; either way the loop end is crossfaded into the audio before the loop start (`xfade_s`),
so the jump is seamless. `tools/curate.py`
checks the pitch of every note against its name and stops when the octave is wrong, and
brings every zone to the median peak of its velocity layer, so a layer plays evenly over the
keyboard.

## Version 2: converted SFZ instruments (Sample Keys' Set File, 4.3)

Version 2 is not stored in this repository: `sfz2null` (in the NULL JSFX repository,
`web/runtime/sfz2null.js` with its command line `tools/sfz2null.js`, the same code orOS Studio
runs) writes it from an SFZ instrument, and Sample Keys plays it with Source on Set File from
REAPER's `Data/null_jsfx_keys/studio`. A set is `<name>.txt` (the map), `<name>.json` (for
people) and `audio/<name>.wav` (every sample once, stereo, 32-bit float, 44.1 kHz).

`<name>.txt`, numbers only like version 1:

| Position | Value |
|---|---|
| 1 | format version (2) |
| 2 | sample rate of the audio (44100) |
| 3 | channels (2) |
| 4 | frames in the audio |
| 5 | number of zones Z |
| 6 | L, the length of the audio's path |
| 7..6+L | the path's UTF-8 bytes, one number each: the audio inside `null_jsfx_keys` (e.g. `studio/audio/<name>.wav`), at most 240 |
| then Z rows of 29 numbers | the 11 of version 1, then 18 more |

The first 11 are version 1's, except that `rr` is the SFZ `seq_position` and `choke` is unused
(0). The 18 more, in order: `volume` (dB), `pan` (-100..100), `tune` (cents, `transpose`
included), `keytrack` (cents per key), `veltrack` (%), `delay`, `attack`, `hold`, `decay` (s),
`sustain` (%), `release` (s), `loop_mode` (0 none, 1 one-shot, 2 continuous, 3 sustain),
`trigger` (0 attack, 1 release), `lorand`, `hirand`, `group`, `off_by`, `seq_length`.

A key plays every zone that matches it (its keys, velocities, trigger, a random number per note
within `lorand..hirand`, and its place in the sequence of the zones with the same keys, lowest
velocity and `seq_length`). The NULL JSFX Bible (Part II.1) gives the formulas.

## Limits

A set stays within the JSFX memory of the instruments (32M values, `options:maxmem`):
a kit at most 200 s of stereo audio, an instrument at most 300 s, a converted SFZ instrument at most
about 380 s at 44.1 kHz (the converter stops beyond).
