# Editing the translation

## Setup

You need Python 3.10 or newer, about 600 MB of free space and your own copy of the original Japanese disc 1 as `.bin` and `.cue` (checksums in the [README](README.md)).

```
pip install -r requirements.txt
python setup.py "Astronoka (Japan) (Disc 1).cue"
```

This unpacks the disc to `Dump/` and writes the tables to `reference/` with the Japanese next to the English. Both folders are made from the game, so git ignores them. Please never upload them.

## Where the text is

| File | What |
|---|---|
| `translation/01_...` to `14_ending.tsv` | Everything in the game, one table per part |
| `translation/20_...` to `23_...` | AstroNet: contests, traps, crops, mailbox |
| `glossary.tsv` | Names of crops, traps, Baboos, places and other terms. Texts that are nothing but such a name are taken from here |
| `pictures.tsv` | Words drawn as pictures (buttons, tabs, license). Change the *English* column |

The tables are tab-separated UTF-8 text. Edit the **English** column only. Be careful with spreadsheet programs: import every column as text, or use a text editor.

Then check, build and play:

```
python tools/translation.py check
python tools/pictures.py check
python tools/build.py
```

The disc is written to `Build/`. Save states belong to one build of the disc: after a new build, continue from a memory card save.

## Rules for the text

- `\n` = line break. Dialogue is wrapped automatically, so breaks are only needed where you want one.
- `%s`, `%d` = a name or number filled in by the game. Keep all of them, in the same order.
- `{1}` to `{8}` = colors. `{3}Basic Bait{1}` = red, then back to normal.
- `{+20}` = skip 20 pixels, `{>100}` = go on 100 pixels from the left edge. Used in tables and lists.
- `!` at the start of a text marks an answer. Keep it, and don't start other texts with it.
- `[` at the start of a trap help page makes its box wider. Keep it, too.
- Use plain `'`, `"`, `-` and `...`: curly quotes and long dashes are drawn very wide.

| Where | Width in pixels | Rows |
|---|---|---|
| Dialogue | 216 | 3 (or as many as the Japanese has) |
| Trap help and item pages | 264 | 11 |
| AstroNet subjects | 190 | 1 |
| Names of crops with their traits | 190 | 1 |

A letter is about 6 pixels wide on average. Some short texts have a limit of their own, which is written in the *Note* column.

## Style of this translation

- American English.
- The pests are called Baboos (the name used in the game's own credits).
- Pete calls the player "Boss". Pedro is formal and flowery.
- Quality words are grades, from F- to SS++, because they have to fit in front of long crop names.

## The tools

| Script | What |
|---|---|
| `tools/build.py` | Builds the disc from everything below |
| `tools/script.py`, `tools/refs.py` | Finds the texts in the program files and puts them back |
| `tools/text_engine.py` | Program changes: letter widths, line breaks, player names, logo on the title screen |
| `tools/fit.py`, `tools/translation.py`, `tools/glossary.py` | Checks of width, height, codes and glossary words |
| `tools/pictures.py` | Redrawn buttons, tabs and license |
| `tools/psx_disc.py`, `tools/iso_tool.py`, `tools/tim_tool.py`, `tools/mips_tool.py` | General PlayStation formats |

Two traps for anyone changing more than text: no file may become larger than its sectors on the original disc, and longer texts share one pool of about 78 KB in memory. `build.py` prints how much of it is used.
