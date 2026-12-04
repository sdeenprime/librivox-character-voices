#!/usr/bin/env python3
"""CLI search & on-demand WAV downloader for LibriVox Character Voices (catalogue.db)."""

import argparse
import csv
import json
import re
import sqlite3
import sys
import urllib.request
from pathlib import Path

from build_catalogue import inspect_wav

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "catalogue.db"


def safe_fts_query(q: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_']+", q)
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"*' for t in tokens)


def query_voices(
    conn: sqlite3.Connection,
    *,
    q: str = "",
    gender: str = "",
    age: str = "",
    delivery: str = "",
    accent: str = "",
    styles: list[str] | None = None,
    match_any_style: bool = False,
    min_pitch: int | None = None,
    max_pitch: int | None = None,
    min_dur: float | None = None,
    max_dur: float | None = None,
    source: str = "",
    license_: str = "",
    book: str = "",
    reader: str = "",
    downloaded_only: bool = False,
    sort: str = "relevance",
    limit: int = 24,
    offset: int = 0,
):
    where = ["1=1"]
    params: list = []

    fts_expr = safe_fts_query(q.strip()) if q and q.strip() else ""
    join_fts = ""
    if fts_expr:
        join_fts = "JOIN voices_fts ON voices.rowid = voices_fts.rowid"
        where.append("voices_fts MATCH ?")
        params.append(fts_expr)

    if gender:
        where.append("LOWER(voices.gender) = LOWER(?)")
        params.append(gender)

    if age:
        if age.lower() in ("none", "null", "unknown", "unlabelled"):
            where.append("voices.age IS NULL")
        else:
            where.append("LOWER(voices.age) = LOWER(?)")
            params.append(age)

    if delivery:
        where.append("LOWER(voices.delivery) = LOWER(?)")
        params.append(delivery)

    if accent:
        if accent.lower() in ("none", "null", "unlabelled", "unspecified"):
            where.append("voices.id NOT IN (SELECT DISTINCT voice_id FROM voice_accents)")
        else:
            where.append(
                "voices.id IN (SELECT voice_id FROM voice_accents WHERE LOWER(accent) LIKE LOWER(?))"
            )
            params.append(f"%{accent}%")

    if source:
        where.append("LOWER(voices.source) = LOWER(?)")
        params.append(source)

    if license_:
        where.append("LOWER(voices.license) = LOWER(?)")
        params.append(license_)

    if book:
        where.append("LOWER(COALESCE(voices.book, '')) LIKE LOWER(?)")
        params.append(f"%{book}%")

    if reader:
        where.append("LOWER(COALESCE(voices.reader, '')) LIKE LOWER(?)")
        params.append(f"%{reader}%")

    if min_pitch is not None:
        where.append("voices.pitch_hz >= ?")
        params.append(min_pitch)

    if max_pitch is not None:
        where.append("voices.pitch_hz <= ?")
        params.append(max_pitch)

    if min_dur is not None:
        where.append("voices.duration_s >= ?")
        params.append(min_dur)

    if max_dur is not None:
        where.append("voices.duration_s <= ?")
        params.append(max_dur)

    if downloaded_only:
        where.append("voices.downloaded = 1")

    clean_styles = [s.strip().lower() for s in (styles or []) if s.strip()]
    if clean_styles:
        placeholders = ",".join("?" for _ in clean_styles)
        if match_any_style:
            where.append(
                f"voices.id IN (SELECT voice_id FROM voice_styles WHERE style IN ({placeholders}))"
            )
            params.extend(clean_styles)
        else:
            where.append(
                f"""voices.id IN (
                    SELECT voice_id FROM voice_styles
                    WHERE style IN ({placeholders})
                    GROUP BY voice_id
                    HAVING COUNT(DISTINCT style) = ?
                )"""
            )
            params.extend(clean_styles)
            params.append(len(set(clean_styles)))

    where_sql = " AND ".join(where)

    order_map = {
        "pitch_asc": "voices.pitch_hz ASC, voices.id ASC",
        "pitch_desc": "voices.pitch_hz DESC, voices.id ASC",
        "duration_asc": "voices.duration_s ASC, voices.id ASC",
        "duration_desc": "voices.duration_s DESC, voices.id ASC",
        "book": "COALESCE(voices.book, 'zzz') ASC, COALESCE(voices.character, 'zzz') ASC",
        "character": "COALESCE(voices.character, 'zzz') ASC, voices.id ASC",
        "random": "RANDOM()",
    }
    if sort == "relevance" and fts_expr:
        order_sql = "bm25(voices_fts) ASC, voices.id ASC"
    else:
        order_sql = order_map.get(sort, "COALESCE(voices.book, 'zzz') ASC, voices.id ASC")

    count_sql = f"SELECT COUNT(*) FROM voices {join_fts} WHERE {where_sql}"
    total = conn.execute(count_sql, params).fetchone()[0]

    limit_clause = "" if limit <= 0 else "LIMIT ? OFFSET ?"
    data_params = list(params)
    if limit > 0:
        data_params.extend([limit, offset])

    sql = f"""
        SELECT voices.*
        FROM voices
        {join_fts}
        WHERE {where_sql}
        ORDER BY {order_sql}
        {limit_clause}
    """
    conn.row_factory = sqlite3.Row
    items = [dict(r) for r in conn.execute(sql, data_params).fetchall()]
    for it in items:
        it["styles"] = json.loads(it.pop("styles_json", "[]"))
        it["accents"] = json.loads(it.pop("accents_json", "[]"))
        it["wav_info"] = json.loads(it["wav_info"]) if it.get("wav_info") else None
    return total, items


def download_voice(conn: sqlite3.Connection, row: dict) -> Path:
    dest = BASE_DIR / row["file_name"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists() or dest.stat().st_size <= 44:
        tmp = dest.with_suffix(".wav.part")
        req = urllib.request.Request(
            row["hf_url"], headers={"User-Agent": "LibriVox-Catalogue/1.0"}
        )
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        tmp.replace(dest)

    winfo = inspect_wav(dest)
    conn.execute(
        """
        UPDATE voices
        SET downloaded = 1, file_size = ?, sample_rate = ?, channels = ?, bits_per_sample = ?, wav_info = ?
        WHERE id = ?
        """,
        (
            winfo["file_size"],
            winfo["sample_rate"],
            winfo["channels"],
            winfo["bits_per_sample"],
            json.dumps(winfo["riff_info"], ensure_ascii=False),
            row["id"],
        ),
    )
    conn.commit()
    return dest


def print_stats(conn: sqlite3.Connection):
    total = conn.execute("SELECT COUNT(*) FROM voices").fetchone()[0]
    dl = conn.execute("SELECT COUNT(*) FROM voices WHERE downloaded = 1").fetchone()[0]
    print(f"Total voices: {total} | Downloaded locally: {dl}")
    for col in ("gender", "age", "delivery", "source", "license"):
        rows = conn.execute(
            f"SELECT COALESCE({col}, 'unknown') AS k, COUNT(*) AS c FROM voices GROUP BY k ORDER BY c DESC"
        ).fetchall()
        print(f"  {col}: " + ", ".join(f"{k}={c}" for k, c in rows))
    accents = conn.execute(
        "SELECT accent, COUNT(*) AS c FROM voice_accents GROUP BY accent ORDER BY c DESC"
    ).fetchall()
    print("  accents: " + ", ".join(f"{a}({c})" for a, c in accents))
    top_styles = conn.execute(
        "SELECT style, COUNT(*) AS c FROM voice_styles GROUP BY style ORDER BY c DESC LIMIT 20"
    ).fetchall()
    print("  top styles: " + ", ".join(f"{s}({c})" for s, c in top_styles))


def main():
    p = argparse.ArgumentParser(description="Search LibriVox Character Voices catalogue")
    p.add_argument("-q", "--query", default="", help="Full-text search query")
    p.add_argument("--gender", default="", help="male | female")
    p.add_argument("--age", default="", help="child | young | adult | old | unknown")
    p.add_argument("--delivery", default="", help="acted | read")
    p.add_argument("--accent", default="", help="British, American, Scottish, Cockney, Irish, Indian, French, etc.")
    p.add_argument("--style", action="append", default=[], help="Style tag (repeatable)")
    p.add_argument("--any-style", action="store_true", help="Match any listed style instead of all")
    p.add_argument("--min-pitch", type=int, default=None)
    p.add_argument("--max-pitch", type=int, default=None)
    p.add_argument("--min-duration", type=float, default=None)
    p.add_argument("--max-duration", type=float, default=None)
    p.add_argument("--source", default="", help="LibriVox drama | LibriTTS-R | VCTK")
    p.add_argument("--license", dest="license_", default="", help="cc0-1.0 | cc-by-4.0")
    p.add_argument("--book", default="", help="Book title substring")
    p.add_argument("--reader", default="", help="Reader name substring")
    p.add_argument("--downloaded", action="store_true", help="Only locally downloaded clips")
    p.add_argument(
        "--sort",
        default="relevance",
        choices=["relevance", "pitch_asc", "pitch_desc", "duration_asc", "duration_desc", "book", "character", "random"],
    )
    p.add_argument("--limit", type=int, default=20, help="Max results (0 = all)")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--download", action="store_true", help="Download matching WAV files into data/")
    p.add_argument("--json", action="store_true", help="Output JSON")
    p.add_argument("--csv", action="store_true", help="Output CSV")
    p.add_argument("--stats", action="store_true", help="Show dataset summary stats")
    args = p.parse_args()

    if not DB_PATH.exists():
        print("catalogue.db not found. Run build_catalogue.py first.", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    if args.stats:
        print_stats(conn)
        conn.close()
        return

    styles = []
    for s in args.style:
        styles.extend(part.strip() for part in s.split(",") if part.strip())

    total, items = query_voices(
        conn,
        q=args.query,
        gender=args.gender,
        age=args.age,
        delivery=args.delivery,
        accent=args.accent,
        styles=styles,
        match_any_style=args.any_style,
        min_pitch=args.min_pitch,
        max_pitch=args.max_pitch,
        min_dur=args.min_duration,
        max_dur=args.max_duration,
        source=args.source,
        license_=args.license_,
        book=args.book,
        reader=args.reader,
        downloaded_only=args.downloaded,
        sort=args.sort,
        limit=args.limit,
        offset=args.offset,
    )

    if args.download and items:
        for idx, it in enumerate(items, 1):
            path = download_voice(conn, it)
            it["downloaded"] = 1
            print(f"[{idx}/{len(items)}] Ready: {path}", file=sys.stderr)

    if args.json:
        print(json.dumps({"total": total, "items": items}, indent=2, ensure_ascii=False))
    elif args.csv:
        cols = ["id", "file_name", "character", "gender", "age", "delivery", "pitch_hz", "accents_text", "styles_text", "duration_s", "book", "reader", "source", "license", "downloaded", "description", "transcript", "hf_url"]
        w = csv.DictWriter(sys.stdout, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for it in items:
            w.writerow(it)
    else:
        print(f"Found {total} matching voices (showing {len(items)}):\n")
        for it in items:
            char = it["character"] or "(unnamed)"
            age = it["age"] or "unlabelled"
            book = it["book"] or it["source"]
            dl_tag = "[LOCAL]" if it["downloaded"] else "[REMOTE]"
            print(f"{dl_tag} {it['id']} | {char} — {it['gender']}, {age}, {it['delivery']}, {it['pitch_hz']} Hz, {it['duration_s']}s")
            print(f"    File: {it['file_name']} | Book/Source: {book} | License: {it['license']}")
            if it["accents"]:
                print(f"    Accents: {', '.join(it['accents'])}")
            if it["styles"]:
                print(f"    Styles: {', '.join(it['styles'])}")
            print(f"    Desc: {it['description']}")
            print(f"    Text: {it['transcript'][:180]}{'...' if len(it['transcript']) > 180 else ''}\n")

    conn.close()


if __name__ == "__main__":
    main()
