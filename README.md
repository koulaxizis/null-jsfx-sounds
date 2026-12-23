# NULL JSFX Sounds

The recorded sounds of the NULL JSFX instruments **Drum Kit** and **Sample Keys**
(https://nulljsfx.tech). Every sound here comes from a source that allows redistribution:
CC0 (public domain) or CC-BY (credit given in [CREDITS.md](CREDITS.md)). Nothing is taken from
commercial or "royalty-free" sample packs, whose licences forbid redistribution.

- `sets/`: the sets the instruments read (format: [FORMAT.md](FORMAT.md)).
- `recipes/`: how each set is made from its source, pinned to a commit.
- `sources.json`: the licence ledger, with the checksum of every file.
- `tools/curate.py`: builds a set from its recipe; `tools/check.py`: the CI check of the ledger.
- `tools/modal.py`: the modal synthesis of the kit Found Objects (household objects struck,
  every sound computed, nothing recorded; MIT).

The tools are MIT. Each set keeps the licence of its source (`sources.json`).
