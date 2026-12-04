#!/usr/bin/env python3
"""Build SQLite searchable catalogue (catalogue.db) and CSV listing (catalogue.csv)
from metadata.jsonl and any locally downloaded WAV files."""

import csv
import json
import os
import re
import sqlite3
import struct
import wave
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
METADATA_PATH = BASE_DIR / "metadata.jsonl"
DB_PATH = BASE_DIR / "catalogue.db"
CSV_PATH = BASE_DIR / "catalogue.csv"
HF_BASE = "https://huggingface.co/datasets/RPGForgeAI/librivox-character-voices/resolve/main"

ACCENT_RULES = [
    ("British", lambda s, d: "british" in s or "english" in s or bool(re.search(r"\b(british|english)\b", d))),
    ("English", lambda s, d: "english" in s or bool(re.search(r"\benglish\b", d))),
    ("American", lambda s, d: "american" in s or bool(re.search(r"\b(american|midwestern|new york|new england|boston|texas|southern drawl|southern twang)\b", d))),
    ("Scottish", lambda s, d: "scottish" in s or bool(re.search(r"\b(scottish|scots|highland)\b", d))),
    ("Cockney", lambda s, d: "cockney" in s or bool(re.search(r"\bcockney\b", d))),
    ("Irish", lambda s, d: "irish" in s or "northern irish" in s or bool(re.search(r"\birish\b", d))),
    ("Northern Irish", lambda s, d: "northern irish" in s or bool(re.search(r"\bnorthern irish\b", d))),
    ("Welsh", lambda s, d: "welsh" in s or bool(re.search(r"\bwelsh\b", d))),
    ("Southern (US)", lambda s, d: "southern" in s or bool(re.search(r"\bsouthern\b", d))),
    ("Canadian", lambda s, d: "canadian" in s or bool(re.search(r"\bcanadian\b", d))),
    ("Australian", lambda s, d: "australian" in s or bool(re.search(r"\baustralian\b", d))),
    ("New Zealand", lambda s, d: "new zealand" in s or bool(re.search(r"\bnew zealand\b", d))),
    ("South African", lambda s, d: "south african" in s or bool(re.search(r"\bsouth african\b", d))),
    ("Indian / South Asian", lambda s, d: "indian" in s or bool(re.search(r"\b(indian|south asian)\b", d))),
    ("French", lambda s, d: bool(re.search(r"\bfrench\b", d))),
    ("German / Germanic", lambda s, d: bool(re.search(r"\bgerman(ic)?\b", d))),
    ("Slavic / Eastern European / Russian", lambda s, d: bool(re.search(r"\b(slavic|russian|eastern european)\b", d))),
    ("Scandinavian / Nordic", lambda s, d: bool(re.search(r"\b(scandinavian|nordic)\b", d))),
    ("Continental / European", lambda s, d: bool(re.search(r"\b(continental|european)\b", d))),
    ("Mid-Atlantic", lambda s, d: bool(re.search(r"\bmid-atlantic\b", d))),
    ("Foreign (Any)", lambda s, d: "foreign" in s or bool(re.search(r"\bforeign\b", d))),
]


def extract_accents(styles: list[str], description: str) -> list[str]:
    s_set = {x.lower() for x in (styles or [])}
    d_low = (description or "").lower()
    accents = [name for name, fn in ACCENT_RULES if fn(s_set, d_low)]
    return accents


def inspect_wav(path: Path) -> dict:
    """Extract technical WAV metadata and any embedded RIFF INFO chunks."""
    info = {
        "file_size": path.stat().st_size,
        "sample_rate": None,
        "channels": None,
        "bits_per_sample": None,
        "riff_info": {},
    }
    try:
        with wave.open(str(path), "rb") as w:
            info["channels"] = w.getnchannels()
            info["sample_rate"] = w.getframerate()
            info["bits_per_sample"] = w.getsampwidth() * 8
    except Exception:
        pass

    try:
        with open(path, "rb") as f:
            riff = f.read(12)
            if len(riff) == 12 and riff[:4] == b"RIFF" and riff[8:12] == b"WAVE":
                while True:
                    hdr = f.read(8)
                    if len(hdr) < 8:
                        break
                    cid, csize = struct.unpack("<4sI", hdr)
                    if cid == b"LIST":
                        data = f.read(csize)
                        if data[:4] == b"INFO":
                            pos = 4
                            while pos + 8 <= len(data):
                                tag = data[pos : pos + 4].decode("latin1", errors="replace")
                                tsize = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
                                val = (
                                    data[pos + 8 : pos + 8 + tsize]
                                    .rstrip(b"\x00")
                                    .decode("utf-8", errors="replace")
                                )
                                info["riff_info"][tag] = val
                                pos += 8 + tsize + (tsize % 2)
                    else:
                        f.seek(csize, os.SEEK_CUR)
                    if csize % 2 == 1:
                        f.seek(1, os.SEEK_CUR)
    except Exception:
        pass

    return info


def build():
    if not METADATA_PATH.exists():
        raise FileNotFoundError(f"Missing {METADATA_PATH}")

    rows = []
    with open(METADATA_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;

        CREATE TABLE voices (
            id TEXT PRIMARY KEY,
            file_name TEXT NOT NULL UNIQUE,
            character TEXT,
            gender TEXT NOT NULL,
            age TEXT,
            delivery TEXT NOT NULL,
            pitch_hz INTEGER NOT NULL,
            styles_json TEXT NOT NULL,
            styles_text TEXT NOT NULL,
            accents_json TEXT NOT NULL,
            accents_text TEXT NOT NULL,
            description TEXT NOT NULL,
            transcript TEXT NOT NULL,
            duration_s REAL NOT NULL,
            book TEXT,
            reader TEXT,
            source TEXT NOT NULL,
            license TEXT NOT NULL,
            speaker TEXT,
            hf_url TEXT NOT NULL,
            downloaded INTEGER NOT NULL DEFAULT 0,
            file_size INTEGER,
            sample_rate INTEGER,
            channels INTEGER,
            bits_per_sample INTEGER,
            wav_info TEXT
        );

        CREATE TABLE voice_styles (
            voice_id TEXT NOT NULL,
            style TEXT NOT NULL,
            PRIMARY KEY (voice_id, style),
            FOREIGN KEY (voice_id) REFERENCES voices(id) ON DELETE CASCADE
        );

        CREATE TABLE voice_accents (
            voice_id TEXT NOT NULL,
            accent TEXT NOT NULL,
            PRIMARY KEY (voice_id, accent),
            FOREIGN KEY (voice_id) REFERENCES voices(id) ON DELETE CASCADE
        );

        CREATE INDEX idx_voices_gender ON voices(gender);
        CREATE INDEX idx_voices_age ON voices(age);
        CREATE INDEX idx_voices_delivery ON voices(delivery);
        CREATE INDEX idx_voices_pitch ON voices(pitch_hz);
        CREATE INDEX idx_voices_duration ON voices(duration_s);
        CREATE INDEX idx_voices_source ON voices(source);
        CREATE INDEX idx_voices_license ON voices(license);
        CREATE INDEX idx_voices_book ON voices(book);
        CREATE INDEX idx_voices_downloaded ON voices(downloaded);
        CREATE INDEX idx_voice_styles_style ON voice_styles(style);
        CREATE INDEX idx_voice_accents_accent ON voice_accents(accent);

        CREATE VIRTUAL TABLE voices_fts USING fts5(
            id UNINDEXED,
            character,
            description,
            transcript,
            book,
            reader,
            speaker,
            styles_text,
            accents_text,
            content='voices',
            content_rowid='rowid'
        );
        """
    )

    csv_fields = [
        "id",
        "file_name",
        "character",
        "gender",
        "age",
        "delivery",
        "pitch_hz",
        "accents",
        "styles",
        "description",
        "transcript",
        "duration_s",
        "book",
        "reader",
        "source",
        "license",
        "speaker",
        "downloaded",
        "file_size",
        "sample_rate",
        "channels",
        "bits_per_sample",
        "hf_url",
    ]

    downloaded_count = 0
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(cf, fieldnames=csv_fields)
        writer.writeheader()

        for r in rows:
            vid = r["id"]
            file_name = r["file_name"]
            styles = r.get("style") or []
            styles_json = json.dumps(styles, ensure_ascii=False)
            styles_text = ", ".join(styles)
            accents = extract_accents(styles, r["description"])
            accents_json = json.dumps(accents, ensure_ascii=False)
            accents_text = ", ".join(accents)
            hf_url = f"{HF_BASE}/{file_name}"

            local_path = BASE_DIR / file_name
            downloaded = 0
            file_size = None
            sample_rate = None
            channels = None
            bits_per_sample = None
            wav_info_json = None

            if local_path.exists() and local_path.is_file() and local_path.stat().st_size > 44:
                downloaded = 1
                downloaded_count += 1
                winfo = inspect_wav(local_path)
                file_size = winfo["file_size"]
                sample_rate = winfo["sample_rate"]
                channels = winfo["channels"]
                bits_per_sample = winfo["bits_per_sample"]
                wav_info_json = json.dumps(winfo["riff_info"], ensure_ascii=False)

            cur.execute(
                """
                INSERT INTO voices (
                    id, file_name, character, gender, age, delivery, pitch_hz,
                    styles_json, styles_text, accents_json, accents_text,
                    description, transcript, duration_s,
                    book, reader, source, license, speaker, hf_url,
                    downloaded, file_size, sample_rate, channels, bits_per_sample, wav_info
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    file_name,
                    r.get("character"),
                    r["gender"],
                    r.get("age"),
                    r["delivery"],
                    int(r["pitch_hz"]),
                    styles_json,
                    styles_text,
                    accents_json,
                    accents_text,
                    r["description"],
                    r["transcript"],
                    float(r["duration_s"]),
                    r.get("book"),
                    r.get("reader"),
                    r["source"],
                    r["license"],
                    r.get("speaker"),
                    hf_url,
                    downloaded,
                    file_size,
                    sample_rate,
                    channels,
                    bits_per_sample,
                    wav_info_json,
                ),
            )

            for s in set(styles):
                cur.execute(
                    "INSERT INTO voice_styles (voice_id, style) VALUES (?, ?)",
                    (vid, s.lower()),
                )

            for a in accents:
                cur.execute(
                    "INSERT INTO voice_accents (voice_id, accent) VALUES (?, ?)",
                    (vid, a),
                )

            writer.writerow(
                {
                    "id": vid,
                    "file_name": file_name,
                    "character": r.get("character") or "",
                    "gender": r["gender"],
                    "age": r.get("age") or "",
                    "delivery": r["delivery"],
                    "pitch_hz": r["pitch_hz"],
                    "accents": accents_text,
                    "styles": styles_text,
                    "description": r["description"],
                    "transcript": r["transcript"],
                    "duration_s": r["duration_s"],
                    "book": r.get("book") or "",
                    "reader": r.get("reader") or "",
                    "source": r["source"],
                    "license": r["license"],
                    "speaker": r.get("speaker") or "",
                    "downloaded": downloaded,
                    "file_size": file_size or "",
                    "sample_rate": sample_rate or "",
                    "channels": channels or "",
                    "bits_per_sample": bits_per_sample or "",
                    "hf_url": hf_url,
                }
            )

    cur.execute("INSERT INTO voices_fts(voices_fts) VALUES('rebuild');")
    conn.commit()
    conn.close()
    print(f"Built {DB_PATH} and {CSV_PATH}: {len(rows)} voices ({downloaded_count} local WAVs).")


if __name__ == "__main__":
    build()
