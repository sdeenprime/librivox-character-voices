#!/usr/bin/env python3
"""Moderate web server for LibriVox Character Voices catalogue.
Serves a searchable UI backed by SQLite (catalogue.db) and fetches WAV clips
on demand from Hugging Face into data/."""

import asyncio
import csv
import io
import json
import sqlite3
from pathlib import Path

import aiohttp
from aiohttp import web

from build_catalogue import inspect_wav
from search import query_voices

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "catalogue.db"
STATIC_DIR = BASE_DIR / "static"

_download_locks: dict[str, asyncio.Lock] = {}


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def get_cache_stats(conn: sqlite3.Connection) -> dict:
    row = conn.execute(
        "SELECT COUNT(*) AS cnt, COALESCE(SUM(file_size), 0) AS total_bytes FROM voices WHERE downloaded = 1"
    ).fetchone()
    return {
        "cached_count": row["cnt"],
        "cached_bytes": row["total_bytes"],
        "cached_mb": round(row["total_bytes"] / (1024 * 1024), 2),
    }


async def handle_index(request: web.Request) -> web.Response:
    return web.FileResponse(STATIC_DIR / "index.html")


async def handle_facets(request: web.Request) -> web.Response:
    conn = get_conn()
    try:
        total = conn.execute("SELECT COUNT(*) FROM voices").fetchone()[0]
        genders = [
            dict(r)
            for r in conn.execute(
                "SELECT gender AS value, COUNT(*) AS count FROM voices GROUP BY gender ORDER BY count DESC"
            ).fetchall()
        ]
        ages = [
            dict(r)
            for r in conn.execute(
                "SELECT COALESCE(age, 'unknown') AS value, COUNT(*) AS count FROM voices GROUP BY value ORDER BY count DESC"
            ).fetchall()
        ]
        deliveries = [
            dict(r)
            for r in conn.execute(
                "SELECT delivery AS value, COUNT(*) AS count FROM voices GROUP BY delivery ORDER BY count DESC"
            ).fetchall()
        ]
        accents = [
            dict(r)
            for r in conn.execute(
                "SELECT accent AS value, COUNT(*) AS count FROM voice_accents GROUP BY accent ORDER BY count DESC"
            ).fetchall()
        ]
        unlabelled_accents = conn.execute(
            "SELECT COUNT(*) FROM voices WHERE id NOT IN (SELECT DISTINCT voice_id FROM voice_accents)"
        ).fetchone()[0]
        if unlabelled_accents:
            accents.append({"value": "unlabelled", "count": unlabelled_accents})
        sources = [
            dict(r)
            for r in conn.execute(
                "SELECT source AS value, COUNT(*) AS count FROM voices GROUP BY source ORDER BY count DESC"
            ).fetchall()
        ]
        licenses = [
            dict(r)
            for r in conn.execute(
                "SELECT license AS value, COUNT(*) AS count FROM voices GROUP BY license ORDER BY count DESC"
            ).fetchall()
        ]
        styles = [
            dict(r)
            for r in conn.execute(
                "SELECT style AS value, COUNT(*) AS count FROM voice_styles GROUP BY style ORDER BY count DESC"
            ).fetchall()
        ]
        bounds = dict(
            conn.execute(
                "SELECT MIN(pitch_hz) AS min_pitch, MAX(pitch_hz) AS max_pitch, MIN(duration_s) AS min_dur, MAX(duration_s) AS max_dur FROM voices"
            ).fetchone()
        )
        cache = get_cache_stats(conn)
        return web.json_response(
            {
                "total": total,
                "genders": genders,
                "ages": ages,
                "deliveries": deliveries,
                "accents": accents,
                "sources": sources,
                "licenses": licenses,
                "styles": styles,
                "bounds": bounds,
                "cache": cache,
            }
        )
    finally:
        conn.close()


def parse_search_params(qparams) -> dict:
    def opt_int(name):
        v = qparams.get(name, "").strip()
        return int(v) if v else None

    def opt_float(name):
        v = qparams.get(name, "").strip()
        return float(v) if v else None

    styles = [s.strip() for s in qparams.get("styles", "").split(",") if s.strip()]
    return {
        "q": qparams.get("q", ""),
        "gender": qparams.get("gender", ""),
        "age": qparams.get("age", ""),
        "delivery": qparams.get("delivery", ""),
        "accent": qparams.get("accent", ""),
        "styles": styles,
        "match_any_style": qparams.get("style_mode", "all") == "any",
        "min_pitch": opt_int("min_pitch"),
        "max_pitch": opt_int("max_pitch"),
        "min_dur": opt_float("min_dur"),
        "max_dur": opt_float("max_dur"),
        "source": qparams.get("source", ""),
        "license_": qparams.get("license", ""),
        "book": qparams.get("book", ""),
        "reader": qparams.get("reader", ""),
        "downloaded_only": qparams.get("downloaded_only", "") in ("1", "true"),
        "sort": qparams.get("sort", "relevance"),
        "limit": min(max(int(qparams.get("limit", "24") or 24), 1), 100),
        "offset": max(int(qparams.get("offset", "0") or 0), 0),
    }


async def handle_search(request: web.Request) -> web.Response:
    try:
        kwargs = parse_search_params(request.query)
    except ValueError as e:
        return web.json_response({"error": f"Invalid parameter: {e}"}, status=400)

    conn = get_conn()
    try:
        total, items = query_voices(conn, **kwargs)
        cache = get_cache_stats(conn)
        return web.json_response(
            {
                "total": total,
                "limit": kwargs["limit"],
                "offset": kwargs["offset"],
                "items": items,
                "cache": cache,
            }
        )
    finally:
        conn.close()


async def handle_export_csv(request: web.Request) -> web.Response:
    try:
        kwargs = parse_search_params(request.query)
    except ValueError as e:
        return web.json_response({"error": f"Invalid parameter: {e}"}, status=400)

    kwargs["limit"] = 0
    kwargs["offset"] = 0

    conn = get_conn()
    try:
        _, items = query_voices(conn, **kwargs)
    finally:
        conn.close()

    buf = io.StringIO()
    cols = [
        "id",
        "file_name",
        "character",
        "gender",
        "age",
        "delivery",
        "pitch_hz",
        "accents_text",
        "styles_text",
        "duration_s",
        "book",
        "reader",
        "source",
        "license",
        "speaker",
        "downloaded",
        "description",
        "transcript",
        "hf_url",
    ]
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for it in items:
        writer.writerow(it)

    return web.Response(
        text=buf.getvalue(),
        headers={
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="librivox_filtered_catalogue.csv"',
        },
    )


async def ensure_wav_downloaded(voice_id: str) -> tuple[Path, dict]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM voices WHERE id = ?", (voice_id,)).fetchone()
        if not row:
            raise web.HTTPNotFound(text="Voice ID not found")
        row_dict = dict(row)
    finally:
        conn.close()

    dest = BASE_DIR / row_dict["file_name"]
    dest.parent.mkdir(parents=True, exist_ok=True)

    lock = _download_locks.setdefault(voice_id, asyncio.Lock())
    async with lock:
        if not dest.exists() or dest.stat().st_size <= 44:
            tmp = dest.with_suffix(".wav.part")
            timeout = aiohttp.ClientTimeout(total=120)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(row_dict["hf_url"]) as resp:
                    if resp.status != 200:
                        raise web.HTTPBadGateway(
                            text=f"Failed to fetch from Hugging Face (HTTP {resp.status})"
                        )
                    with open(tmp, "wb") as f:
                        async for chunk in resp.content.iter_chunked(65536):
                            f.write(chunk)
            tmp.replace(dest)

        winfo = inspect_wav(dest)
        conn = get_conn()
        try:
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
                    voice_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    return dest, row_dict


async def handle_audio(request: web.Request) -> web.StreamResponse:
    voice_id = request.match_info["id"]
    dest, row_dict = await ensure_wav_downloaded(voice_id)

    headers = {"Accept-Ranges": "bytes"}
    if request.query.get("download") in ("1", "true"):
        safe_char = "".join(
            c if c.isalnum() or c in "-_" else "_"
            for c in (row_dict.get("character") or voice_id)[:40]
        ).strip("_")
        fname = f"{safe_char or voice_id}_{voice_id}.wav"
        headers["Content-Disposition"] = f'attachment; filename="{fname}"'

    return web.FileResponse(dest, headers=headers)


async def handle_voice_info(request: web.Request) -> web.Response:
    voice_id = request.match_info["id"]
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM voices WHERE id = ?", (voice_id,)).fetchone()
        if not row:
            return web.json_response({"error": "Not found"}, status=404)
        it = dict(row)
        it["styles"] = json.loads(it.pop("styles_json", "[]"))
        it["accents"] = json.loads(it.pop("accents_json", "[]"))
        it["wav_info"] = json.loads(it["wav_info"]) if it.get("wav_info") else None
        it["cache"] = get_cache_stats(conn)
        return web.json_response(it)
    finally:
        conn.close()


async def handle_cache_clear(request: web.Request) -> web.Response:
    data_dir = BASE_DIR / "data"
    removed = 0
    if data_dir.exists():
        for p in data_dir.glob("*.wav"):
            p.unlink(missing_ok=True)
            removed += 1
        for p in data_dir.glob("*.part"):
            p.unlink(missing_ok=True)

    conn = get_conn()
    try:
        conn.execute(
            "UPDATE voices SET downloaded = 0, file_size = NULL, sample_rate = NULL, channels = NULL, bits_per_sample = NULL, wav_info = NULL"
        )
        conn.commit()
        cache = get_cache_stats(conn)
    finally:
        conn.close()

    return web.json_response({"removed": removed, "cache": cache})


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/facets", handle_facets)
    app.router.add_get("/api/search", handle_search)
    app.router.add_get("/api/export", handle_export_csv)
    app.router.add_get("/api/voice/{id}", handle_voice_info)
    app.router.add_get("/api/audio/{id}", handle_audio)
    app.router.add_post("/api/cache/clear", handle_cache_clear)
    return app


if __name__ == "__main__":
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    web.run_app(create_app(), host="0.0.0.0", port=8000)
