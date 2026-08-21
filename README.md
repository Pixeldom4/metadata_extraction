# metadata_extraction

Utilities for pulling protein metadata for the PETadex / plasticome work. Two
separate pipelines live here:

1. **NCBI metadata extraction** — complete and used in production.
2. **PAZy pipeline** — orchestrator only; the stage modules are missing. See below.

---

## 1. NCBI metadata extraction (working)

Batch-fetches GenBank protein metadata via Entrez efetch, with checkpointing so
runs resume after interruption.

| File | Role |
|---|---|
| `classify_accessions.py` | Splits an accessions CSV into `uniprot.csv` / `ncbi.csv` by regex |
| `fetch_ncbi_metadata.py` | Batch efetch → metadata CSV, with checkpoint + raw XML archive |
| `run.sh` | Restart loop around the fetcher; `--reset` clears all run state |

### Usage

```bash
python classify_accessions.py [input_csv] [output_dir]

python fetch_ncbi_metadata.py --input ncbi.csv --output ncbi_metadata.csv \
                              [--batch-size 500] [--xml-dump-dir xml_dump] [--reset]

./run.sh            # loop until the fetcher exits 0
./run.sh --reset    # delete output CSV, checkpoint, logs and xml_dump/
```

Set `ENTREZ_API_KEY` in a `.env` file (gitignored). Without it the script still
runs but is capped at the unauthenticated 3 req/s.

### Fields extracted

`protein_id`, `genbank_accession_id`, `definition`, `organism`, `taxonomy`,
`journal`, `collection_date`, `country`.

### Raw XML archive

Each batch's efetch response is archived to `xml_dump/batch_NNNNNNN.xml.gz`,
numbered by absolute starting row so filenames stay stable across resumes. This
lets you add fields later by reparsing locally instead of re-hitting NCBI.
Budget roughly 20–50 GB compressed for a few million records. Pass
`--xml-dump-dir ""` to disable.

### Run artifacts are gitignored

`*.csv`, `*.fa`, `*.log`, `*.checkpoint`, `run.out` and `xml_dump/` are excluded.
A completed full run leaves several GB in the working directory; none of it is
tracked and none of it is backed up by this repository.

---

## 2. PAZy pipeline (incomplete)

`run_pipeline.py` orchestrates a three-stage pipeline that scraped
[PAZy](https://pazy.eu), enriched the records against public APIs, and
normalized them to a clean schema.

> **The three stage modules are not in this repository and are not on disk.**
> Only the orchestrator survives. It is committed for provenance, and running it
> exits with an error naming the missing module. Everything below is the
> contract a rebuild has to satisfy; it is reconstructed from the orchestrator
> itself, so treat field-level details as unverified.

### Expected layout

```
run_pipeline.py
scraper/
  __init__.py
  pazy_scraper.py     run() -> None
enrichment/
  __init__.py
  enrich.py           run() -> None
  normalize.py        run() -> None
output/
  pazy_clean.json     final deliverable
  pazy_clean.csv      final deliverable
```

`run_pipeline.py` inserts its own directory at the front of `sys.path`, so both
packages resolve relative to the repository root. Each module must expose a
module-level `run()` that takes **no arguments** and whose return value is
ignored — stages communicate through files on disk, not return values. That is
what makes `--stage N` work: any stage can start cold provided the previous
stage's output files exist.

### Stage contract

| Stage | Module | Inputs | Outputs |
|---|---|---|---|
| 1 | `scraper/pazy_scraper.py` | PAZy website (Playwright, headless) | `pazy_pet_enzymes.json`, `pazy_proteins_page.json` |
| 2 | `enrichment/enrich.py` | stage 1 JSON + UniProt, Europe PMC, CrossRef APIs | `pazy_enriched.json`, `pazy_enriched.csv` |
| 3 | `enrichment/normalize.py` | stage 2 JSON | `output/pazy_clean.json`, `output/pazy_clean.csv` |

**Stage 1 — scrape.** Drove a headless Playwright browser over PAZy. Two outputs
suggest two different page shapes were captured: a PET-enzyme listing
(`pazy_pet_enzymes.json`) and a general proteins page (`pazy_proteins_page.json`).

**Stage 2 — enrich.** Joined scraped records against UniProt (sequence and
accession metadata), Europe PMC and CrossRef (literature resolution from DOIs or
citations). Emitted both JSON and CSV.

**Stage 3 — normalize.** Applied a clean output schema and parsed numeric fields
out of the scraped strings. Emitted the final `pazy_clean.*` deliverables.

### Rebuilding: use the API, not the scraper

**PAZy now exposes a REST API, which did not factor into this pipeline (written
2026-03).** A rebuild should almost certainly skip Playwright entirely:

```
GET https://api.pazy.eu/api/proteins/json/   # bulk, all proteins, all substrates
GET https://api.pazy.eu/api/filters/         # current substrate-abbreviation vocabulary
```

This removes stage 1's browser dependency and its scrape-fragility, and returns
the fields stage 2 was reconstructing. A field-level pull schema — the API field
names, their types, and how they map onto the `plasticome.v1` columns — is
documented separately in the lab notes as *PAZy Pull Schema (PETadex v2)*, along
with two things worth knowing before you start:

- **Recompute `sequence_md5` yourself on both sides of any union.** Normalizing
  differently from the API inflates the apparent "novel" set.
- **Some fields are not in PAZy at all** (`component`, `cath`, `gene`, `kingdom`,
  `EC`) — they are assigned downstream by curation or component recomputation,
  and must be left null on pull.

If you only need current PAZy data, prefer that API route. Rebuild the scraper
only if you specifically need to reproduce the March 2026 snapshot as it was
scraped.
