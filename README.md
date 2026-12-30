<div align="center">

<img src="images/logo.png" alt="Astronoka" width="520">

# Astronoka – English Translation

**A complete English fan translation of MuuMuu's space farming game for the PlayStation**

by **Illusia Translations**

[**⬇ Download the patch**](https://github.com/IllusiaTranslations/astronoka-english/releases/latest) · [How to apply it](#how-to-apply-the-patch) · [Edit the translation](EDITING.md)

<img src="images/title.png" alt="Title screen" width="320">

</div>

> [!IMPORTANT]
> **This is a machine translation, made with extensive use of AI.** AI was used for the text, the redrawn graphics and the tools. There may be mistranslations, awkward lines or bugs that nobody has noticed yet. **We would appreciate any corrections or bug reports:** please [open an issue](https://github.com/IllusiaTranslations/astronoka-english/issues), with a screenshot if you can.

## About the game

You are a new farmer on an asteroid of your own, with the farm robot **Pete** at your side. Grow strange space vegetables, crossbreed them into even stranger ones and enter them in contests, all the way up to the All-Universe Vegetable Contest. But every night, the **Baboos** come to eat your crops. Lay out your traps well, because each generation of Baboos learns from the last one.

アストロノーカ (*Astronoka*) was developed by MuuMuu and System Sacom and published by Enix in Japan in 1998.

<div align="center">

| | | |
|:---:|:---:|:---:|
| <img src="images/farm.png" alt="The farm" width="260"> | <img src="images/battle.png" alt="A night battle with traps" width="260"> | <img src="images/contest.png" alt="A vegetable contest" width="260"> |
| Your farm among the stars | Traps against hungry Baboos | Vegetable contests |

</div>

## Meet the neighbors

<div align="center">

| | | |
|:---:|:---:|:---:|
| <img src="images/pete.png" alt="Pete" width="260"> | <img src="images/pedro.png" alt="Pedro" width="260"> | <img src="images/baboo.png" alt="A Baboo" width="260"> |
| **Pete**<br>your loyal farm robot | **Pedro**<br>a traveling salesman with a trap for everything | **The Baboos**<br>always hungry, and always evolving |

</div>

There are also the Old Timer, who has retired from farming but not from dating; Dr. Corduroy and his crossbreeders; the Traveling Chef; and a whole universe of rivals and chatty farmers on AstroNet.

## What is translated

- ✅ The whole story, all conversations, contests and endings
- ✅ More than 460 AstroNet messages
- ✅ Crops, seeds, traps, items and their help pages
- ✅ Menus, night battles, saving and the swap service
- ✅ Buttons, tabs and the farming license paper, redrawn in the style of the originals
- ✅ English letters of different widths, with line breaks that fit them
- ✅ Name screen with English letters

Left in Japanese on purpose: a few decorative signs in the artwork.

<div align="center">

| | |
|:---:|:---:|
| <img src="images/crossbreeding.png" alt="Crossbreeding" width="260"> | <img src="images/town.png" alt="Pantaloon Town" width="260"> |
| Crossbreeding | Pantaloon Town |

</div>

## How to apply the patch

You need your own copy of the original Japanese game (SLPM-86088), disc 1, as a `.bin` file. No game files are included here.

1. Download the zip from the [**Releases**](https://github.com/IllusiaTranslations/astronoka-english/releases/latest) page and unpack it.
2. Open an xdelta patcher, such as Delta Patcher (Windows) or Rom Patcher JS (in the browser).
3. Choose your original `.bin` and `Astronoka (English v1.0).xdelta`, apply, and save the result as `Astronoka (English v1.0).bin`.
4. Put `Astronoka (English v1.0).cue` from the zip in the same folder and open that file in your emulator.

| | Original .bin | After patching (v1.0) |
|---|---|---|
| **Size** | 292,064,304 bytes | 292,064,304 bytes |
| **CRC32** | `44B96F3E` | `77FCB79C` |
| **SHA-1** | `686726afd10925b69f98b3d1b2de7fcd51d3d4e4` | `03a077b009def629867a8ed254c54895969dc70c` |

> [!NOTE]
> The patch was tested in an emulator (PCSX-Redux), not yet on a real PlayStation, and it has not been played from start to finish. Continue from memory card saves, not from save states made with another version of the disc.

## Edit the translation yourself

All the English text is in this repository as plain tables, and the tools build a finished disc from your own copy of the game:

```
pip install -r requirements.txt
python setup.py "Astronoka (Japan) (Disc 1).cue"
python tools/build.py
```

[EDITING.md](EDITING.md) explains where everything is and how long a line may be.

## License

The tools (`setup.py` and the scripts in `tools/`) are free to use, change and share under the [MIT License](LICENSE). It does not cover the game, its story, characters, logo and artwork, or the Illusia Translations logo.

## Legal

This is an unofficial fan project, not affiliated with or endorsed by MuuMuu, System Sacom or Enix (now Square Enix). The game, its characters, its logo and the artwork in the screenshots belong to their owners. Please don't sell the patch, and don't share patched discs.
