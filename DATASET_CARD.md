---
license:
- cc0-1.0
- cc-by-4.0
language:
- en
task_categories:
- text-to-speech
tags:
- voice-cloning
- tts
- librivox
- libritts
- vctk
- characters
- roleplay
- audio
pretty_name: LibriVox Character Voices
size_categories:
- 1K<n<10K
---

# LibriVox Character Voices

**3,713 voices, ready to clone.** Each one is a single clean clip (5–30 s, mono 24 kHz WAV) with the exact transcript of what is spoken in it.

The clips are cut from LibriVox **full-cast dramatic readings**, where each part in a play or novel is read by a different volunteer. So most of these are people *performing a character*: the stern nanny, the pompous duke, the frightened child. They're not narrators reading.

Alongside them are 413 plain reading voices for range: 305 speakers from LibriTTS-R (studio-restored LibriVox audiobooks) and 108 from VCTK (English speakers with British, Scottish, Irish, American, Canadian, South African and other accents).

Drop-in reference audio for zero-shot cloning TTS (Chatterbox, F5-TTS, XTTS, Fish Speech, and similar), for game NPCs, SillyTavern characters, audiobooks and so on.

| | |
|---|---|
| Voices | 3,713 (1,858 male, 1,855 female) |
| Audio | 18.8 hours, mono 24 kHz 16-bit WAV |
| Sources | 3,300 from 251 LibriVox dramatic readings (761 readers), 305 LibriTTS-R speakers, 108 VCTK speakers |
| Ages | 1,710 adult, 790 old, 633 young, 191 child, 389 unlabelled |
| Delivery | 2,082 acted, 1,631 read |

## Fields

Each row in `metadata.jsonl`:

| Field | Meaning |
|---|---|
| `file_name` | the clip |
| `character` | the part in the book this clip was cut for ("Peter's Grandmother", "Eustacia Vye"); from the book's speech tags, so occasionally wrong, and null for 194 clips where it couldn't be recovered |
| `gender`, `age` | as heard in the clip (`child` / `young` / `adult` / `old`); `age` is null for most LibriTTS-R and VCTK voices |
| `delivery` | `acted` (performing a character) or `read` (reading lines plainly) |
| `pitch_hz` | median pitch, measured |
| `style` | texture and manner tags: raspy, haughty, british, breathy, nasal… |
| `description` | one line on how the voice sounds |
| `transcript` | the exact words in the clip, in order; most cloners use it for alignment |
| `duration_s` | clip length |
| `book`, `reader` | the LibriVox recording and volunteer reader (null when uncredited, and for LibriTTS-R and VCTK) |
| `source` | `LibriVox drama`, `LibriTTS-R` or `VCTK` |
| `license` | `cc0-1.0` or `cc-by-4.0`, per clip |
| `speaker` | the LibriTTS-R or VCTK speaker ID |

```python
from datasets import load_dataset
ds = load_dataset("RPGForgeAI/librivox-character-voices", split="train")
old_women = ds.filter(lambda r: r["gender"] == "female" and r["age"] == "old" and r["delivery"] == "acted")
```

## How it was made

1. Lined up every quoted line of each LibriVox dramatic reading with its Project Gutenberg text, so each line has its exact words and timing.
2. Assigned each line to the part its speech tag names ("said Fagin") and the volunteer who read that part. Lines far from that part's voice (by speaker embedding) were dropped, and the clearest remaining lines were joined into one ~20 s reference clip per part. A clip that still held two voices was skipped.
3. Every clip was listened to by an audio model (Gemini) for gender, age, delivery and cleanliness. Clips with a second speaker spliced in or heavy noise were dropped, as were clips whose gender couldn't be heard.
4. Pitch was measured. Descriptions and style tags were generated from the listening notes.
5. The LibriTTS-R and VCTK voices are one clip per speaker, chosen from that speaker's recordings and joined to about 25 s. Their gender, accent and manner come from the voice library's tags.

The labels are machine-made and mostly right, but not perfect. If a voice is mislabelled, open a discussion.

## License

Each row's `license` field says which applies:

- **LibriVox drama clips (3,300): CC0 1.0.** The LibriVox recordings are in the public domain, and these clips and their metadata are released under CC0. No attribution is required, but please credit the LibriVox volunteers: every row names its book and reader. Thanks to everyone at [LibriVox](https://librivox.org).
- **LibriTTS-R clips (305): CC BY 4.0.** From [LibriTTS-R](https://www.openslr.org/141/) (Koizumi et al., 2023), itself built from LibriVox audiobooks.
- **VCTK clips (108): CC BY 4.0.** From the [CSTR VCTK Corpus](https://datashare.ed.ac.uk/handle/10283/3443) (Yamagishi, Veaux and MacDonald, University of Edinburgh, 2019).

Using the CC BY clips means crediting LibriTTS-R and VCTK as above. Filter on `license == "cc0-1.0"` for the public-domain set only.

**Please don't use these clips to impersonate the individual readers.** The voices are here for giving characters a voice, not for cloning a real person and passing it off as them.

## About

Built for the NPC voices in [RPG Forge](https://rpgforge.ai), where you can create and play text RPGs with voiced characters. Released for anyone who needs voices for their own characters.

[![RPG Forge: create and play AI text RPGs at rpgforge.ai](https://raw.githubusercontent.com/RPGForgeAI/namesmith/main/media/rpgforge-banner.webp)](https://rpgforge.ai)
