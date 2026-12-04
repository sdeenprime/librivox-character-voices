# LibriVox Character Voices Catalogue

Searchable catalogue, CLI tool, and web browser for the [RPGForgeAI/librivox-character-voices](https://huggingface.co/datasets/RPGForgeAI/librivox-character-voices) dataset (**3,713 clean character voice clips**).

## Two Ways to Run

### 1. Static Website on GitHub Pages (`docs/`)
Because Hugging Face serves the WAV files with CORS enabled, `docs/` works **100% statically** on GitHub Pages with no backend:
1. Push this repo to GitHub.
2. Open **Settings → Pages**.
3. Set Source to **Deploy from a branch**, select **`main`** and folder **`/docs`**, and save.

It loads `docs/metadata.jsonl` directly in the browser, lets you filter by gender, age, delivery, style tags, pitch, duration, book, license, or text, and streams/downloads `.wav` clips straight from Hugging Face.

### 2. Local SQLite + Python Server & CLI
```bash
pip install -r requirements.txt
python3 build_catalogue.py   # builds catalogue.db & catalogue.csv from metadata.jsonl
python3 server.py            # starts web UI on http://0.0.0.0:8000 (caches fetched WAVs in data/)
```

Or search and download clips from the command line:
```bash
python3 search.py --stats
python3 search.py --gender female --age old --delivery acted --style british --style raspy --limit 10
python3 search.py -q "detective" --gender male --min-pitch 90 --max-pitch 150 --limit 5 --download
```

## Files
- `metadata.jsonl` — Source metadata for all 3,713 voice clips
- `catalogue.db` — Indexed SQLite database (with FTS5 full-text search)
- `catalogue.csv` — Flat CSV export of the full catalogue
- `build_catalogue.py` — Rebuilds `catalogue.db` and `catalogue.csv`
- `search.py` — Python CLI search & WAV downloader
- `server.py` + `static/index.html` — Moderate local web server with on-demand Hugging Face fetching & local WAV cache
- `docs/index.html` + `docs/metadata.jsonl` — Zero-backend static build for GitHub Pages
- `DATASET_CARD.md` — Original Hugging Face dataset card & licensing details (CC0 1.0 for LibriVox drama clips; CC BY 4.0 for LibriTTS-R and VCTK clips)
