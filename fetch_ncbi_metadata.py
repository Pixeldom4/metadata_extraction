#!/usr/bin/env python3
"""
fetch_ncbi_metadata.py

Batch-fetches GenBank protein metadata for accessions in ncbi.csv via Entrez efetch.
Writes results to ncbi_metadata.csv with checkpoint support for resumable runs.

Also archives each batch's raw efetch XML response to xml_dump/batch_NNNNNNN.xml.gz
(numbered by absolute starting row index), so future field additions can reparse
from local files without re-hitting NCBI. Estimate: ~20-50 GB compressed for 2.7M
records. Pass --xml-dump-dir "" to disable.

Fields extracted per accession:
  protein_id, genbank_accession_id, definition, organism, taxonomy,
  journal, collection_date, country

Usage:
  python fetch_ncbi_metadata.py [--input ncbi.csv] [--output ncbi_metadata.csv]
                                [--batch-size 500] [--xml-dump-dir xml_dump]

Rate limit: 10 req/s with API key → ~9 min theoretical for 2.7M rows (5,400 batches).
Realistically 1-2 hours with network latency and retries.
"""

import argparse
import csv
import gzip
import logging
import os
import random
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
from dotenv import load_dotenv

# ── constants ─────────────────────────────────────────────────────────────────
SCRIPT_DIR       = Path(__file__).parent
EFETCH_URL       = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
BATCH_SIZE       = 500
RATE_LIMIT       = 3        # req/s — unauthenticated NCBI limit
MIN_INTERVAL     = 1.0 / RATE_LIMIT
JITTER_MAX       = 0.1      # seconds of random jitter added per request
MAX_RETRIES      = 10
BACKOFF_BASE     = 2        # seconds — doubles each retry
DNS_OUTAGE_WAIT  = 300      # seconds to wait when DNS/network is unreachable

OUTPUT_FIELDS = [
    "protein_id",
    "genbank_accession_id",
    "definition",
    "organism",
    "taxonomy",
    "journal",
    "collection_date",
    "country",
]

# ── logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(SCRIPT_DIR / "fetch_ncbi_metadata.log"),
    ],
)
log = logging.getLogger(__name__)


# ── XML parsing ───────────────────────────────────────────────────────────────
NS = ""  # GenBank efetch XML uses no namespace prefix


def _text(elem, tag: str) -> str:
    """Return stripped text of first matching child tag, or empty string."""
    child = elem.find(tag)
    return child.text.strip() if child is not None and child.text else ""


def _source_qualifier(feature_table, name: str) -> str:
    """Extract a named qualifier from the source feature in a GBSeq feature table."""
    for feature in feature_table.findall("GBFeature"):
        if _text(feature, "GBFeature_key") != "source":
            continue
        for qual in feature.findall("GBFeature_quals/GBQualifier"):
            if _text(qual, "GBQualifier_name") == name:
                return _text(qual, "GBQualifier_value")
    return ""


def parse_gbseq(seq_elem) -> dict:
    """Parse a <GBSeq> element into a flat metadata dict."""
    # Primary reference journal (first reference only)
    journal = ""
    refs = seq_elem.find("GBSeq_references")
    if refs is not None:
        first_ref = refs.find("GBReference")
        if first_ref is not None:
            journal = _text(first_ref, "GBReference_journal")

    # collection_date and country live in the source feature qualifiers
    feature_table = seq_elem.find("GBSeq_feature-table")
    collection_date = ""
    country = ""
    if feature_table is not None:
        collection_date = _source_qualifier(feature_table, "collection_date")
        country         = _source_qualifier(feature_table, "country")

    return {
        "genbank_accession_id": _text(seq_elem, "GBSeq_accession-version"),
        "definition":           _text(seq_elem, "GBSeq_definition"),
        "organism":             _text(seq_elem, "GBSeq_organism"),
        "taxonomy":             _text(seq_elem, "GBSeq_taxonomy"),
        "journal":              journal,
        "collection_date":      collection_date,
        "country":              country,
    }


def parse_response(xml_bytes: bytes) -> list[dict]:
    """Parse raw efetch XML bytes into a list of metadata dicts."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        log.warning(f"XML parse error: {e}")
        return []
    return [parse_gbseq(seq) for seq in root.findall("GBSeq")]


# ── Entrez fetch ──────────────────────────────────────────────────────────────
def write_xml_dump(xml_path: Path, xml_bytes: bytes) -> None:
    """Atomically write raw efetch XML to a gzipped file. Logs (does not raise) on failure."""
    tmp_path = xml_path.with_suffix(xml_path.suffix + ".tmp")
    try:
        with gzip.open(tmp_path, "wb") as f:
            f.write(xml_bytes)
        os.replace(tmp_path, xml_path)
    except OSError as e:
        log.warning(f"Failed to write XML dump to {xml_path}: {e}")
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def efetch_batch(
    accessions: list[str],
    api_key: str,
    session: requests.Session,
    xml_path: Path | None = None,
) -> list[dict]:
    """POST one batch to efetch; retries with exponential backoff on failure.

    If xml_path is provided, archives the raw XML response (gzipped) on first success
    so future re-parses can read from disk instead of re-fetching."""
    params = {"db": "protein", "rettype": "gb", "retmode": "xml"}
    if api_key:
        params["api_key"] = api_key
    # Raw string avoids requests URL-encoding commas as %2C, which NCBI rejects
    data = "id=" + ",".join(accessions)

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.post(
                EFETCH_URL, params=params, data=data, timeout=60,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if resp.status_code == 200:
                if xml_path is not None:
                    write_xml_dump(xml_path, resp.content)
                return parse_response(resp.content)
            elif resp.status_code == 429 or resp.status_code >= 500:
                # Rate-limited or server error — back off and retry
                wait = BACKOFF_BASE ** attempt
                log.warning(
                    f"HTTP {resp.status_code} on attempt {attempt}/{MAX_RETRIES}; "
                    f"retrying in {wait}s"
                )
                time.sleep(wait)
            else:
                log.error(f"Unrecoverable HTTP {resp.status_code}: {resp.text[:200]}")
                return []
        except requests.ConnectionError as e:
            err_str = str(e)
            if "NameResolutionError" in err_str or "Network is unreachable" in err_str:
                log.warning(
                    f"DNS/network outage on attempt {attempt}/{MAX_RETRIES}: {e}; "
                    f"waiting {DNS_OUTAGE_WAIT}s before retry"
                )
                time.sleep(DNS_OUTAGE_WAIT)
            else:
                wait = BACKOFF_BASE ** attempt
                log.warning(f"Connection error on attempt {attempt}/{MAX_RETRIES}: {e}; retrying in {wait}s")
                time.sleep(wait)
        except requests.RequestException as e:
            wait = BACKOFF_BASE ** attempt
            log.warning(f"Request error on attempt {attempt}/{MAX_RETRIES}: {e}; retrying in {wait}s")
            time.sleep(wait)

    log.error(f"All {MAX_RETRIES} attempts failed for batch starting with {accessions[0]}")
    return []


# ── checkpoint helpers ────────────────────────────────────────────────────────
def load_checkpoint(path: Path) -> int:
    """Return the last successfully written row index (0 = start fresh)."""
    if path.exists():
        try:
            return int(path.read_text().strip())
        except ValueError:
            pass
    return 0


def save_checkpoint(path: Path, row_index: int):
    path.write_text(str(row_index))


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    load_dotenv(SCRIPT_DIR / ".env")
    api_key = os.environ.get("ENTREZ_API_KEY", "")
    if not api_key:
        log.warning("ENTREZ_API_KEY not set — running without key (max 3 req/s)")
    else:
        log.info("ENTREZ_API_KEY loaded")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",      default=str(SCRIPT_DIR / "ncbi.csv"))
    parser.add_argument("--output",     default=str(SCRIPT_DIR / "ncbi_metadata.csv"))
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--xml-dump-dir", default=str(SCRIPT_DIR / "xml_dump"),
                        help='Directory to write gzipped raw XML per batch (pass "" to disable)')
    parser.add_argument("--reset",      action="store_true",
                        help="Ignore checkpoint and start from the beginning")
    args = parser.parse_args()

    input_path      = Path(args.input)
    output_path     = Path(args.output)
    checkpoint_path = output_path.with_suffix(".checkpoint")
    batch_size      = args.batch_size
    xml_dump_dir    = Path(args.xml_dump_dir) if args.xml_dump_dir else None
    if xml_dump_dir is not None:
        xml_dump_dir.mkdir(parents=True, exist_ok=True)
        log.info(f"Archiving raw XML to {xml_dump_dir}/batch_NNNNNNN.xml.gz")

    # ── load input ────────────────────────────────────────────────────────────
    log.info(f"Reading accessions from {input_path}")
    with open(input_path, newline="") as f:
        rows = list(csv.DictReader(f))
    total = len(rows)
    log.info(f"  {total:,} accessions loaded")

    # ── resume logic ──────────────────────────────────────────────────────────
    start_row = 0 if args.reset else load_checkpoint(checkpoint_path)
    if start_row > 0:
        log.info(f"  Resuming from row {start_row:,} ({start_row/total*100:.1f}% complete)")

    # ── open output (append if resuming, write+header if fresh) ──────────────
    write_header = (start_row == 0) or (not output_path.exists())
    out_file = open(output_path, "a" if start_row > 0 else "w", newline="")
    writer = csv.DictWriter(out_file, fieldnames=OUTPUT_FIELDS, extrasaction="ignore")
    if write_header:
        writer.writeheader()

    # ── build an id→protein_id lookup for merging ─────────────────────────────
    # Accession in ncbi.csv may have version suffix (e.g. BAS44780.1);
    # efetch returns GBSeq_accession-version. We match on the full versioned id.
    id_map = {row["genbank_accession_id"]: row["protein_id"] for row in rows}

    # ── HTTP session with connection pooling ──────────────────────────────────
    session = requests.Session()
    adapter = requests.adapters.HTTPAdapter(max_retries=0)  # we handle retries manually
    session.mount("https://", adapter)

    # ── batch loop ────────────────────────────────────────────────────────────
    remaining_rows = rows[start_row:]
    total_batches  = (len(remaining_rows) + batch_size - 1) // batch_size
    processed      = start_row
    t_last_request = 0.0

    log.info(f"Starting fetch: {total_batches:,} batches of {batch_size}")

    for batch_num, batch_start in enumerate(range(0, len(remaining_rows), batch_size), start=1):
        batch = remaining_rows[batch_start : batch_start + batch_size]
        accessions = [r["genbank_accession_id"] for r in batch]

        # ── rate limiting with jitter ─────────────────────────────────────────
        elapsed = time.monotonic() - t_last_request
        target  = MIN_INTERVAL + random.uniform(0, JITTER_MAX)
        if elapsed < target:
            time.sleep(target - elapsed)

        # Filename keyed on absolute starting row so names stay stable across resumes
        abs_start = start_row + batch_start
        xml_path = xml_dump_dir / f"batch_{abs_start:07d}.xml.gz" if xml_dump_dir else None

        t_last_request = time.monotonic()
        results = efetch_batch(accessions, api_key, session, xml_path=xml_path)

        # ── write results ─────────────────────────────────────────────────────
        # Index by versioned accession id for O(1) lookup
        result_map = {r["genbank_accession_id"]: r for r in results}

        for row in batch:
            acc = row["genbank_accession_id"]
            meta = result_map.get(acc, {})
            writer.writerow({
                "protein_id":           row["protein_id"],
                "genbank_accession_id": acc,
                "definition":           meta.get("definition", ""),
                "organism":             meta.get("organism", ""),
                "taxonomy":             meta.get("taxonomy", ""),
                "journal":              meta.get("journal", ""),
                "collection_date":      meta.get("collection_date", ""),
                "country":              meta.get("country", ""),
            })

        processed += len(batch)
        save_checkpoint(checkpoint_path, processed)

        if batch_num % 50 == 0 or batch_num == total_batches:
            pct = processed / total * 100
            log.info(
                f"  Batch {batch_num:>5}/{total_batches} | "
                f"{processed:>9,}/{total:,} rows ({pct:.1f}%)"
            )

    out_file.close()
    log.info(f"Done. Output written to {output_path}")
    log.info(f"To clean up checkpoint: rm {checkpoint_path}")


if __name__ == "__main__":
    main()
