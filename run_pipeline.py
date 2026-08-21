#!/usr/bin/env python3
"""
run_pipeline.py

Orchestrates the full PAZy scraping pipeline:

  Stage 1: scraper/pazy_scraper.py
    - Playwright headless browser -> pazy_pet_enzymes.json + pazy_proteins_page.json

  Stage 2: enrichment/enrich.py
    - UniProt + Europe PMC + CrossRef APIs -> pazy_enriched.json + pazy_enriched.csv

  Stage 3: enrichment/normalize.py
    - Clean schema, parse numerics, write pazy_clean.json + pazy_clean.csv

Usage:
  python run_pipeline.py              # run all stages
  python run_pipeline.py --stage 2   # start from stage 2 (scrape already done)
  python run_pipeline.py --stage 3   # normalise only

!! INCOMPLETE — STAGE MODULES ARE NOT IN THIS REPOSITORY !!

  This orchestrator is committed for provenance, but the three modules it
  imports (scraper/pazy_scraper.py, enrichment/enrich.py,
  enrichment/normalize.py) were never committed and are not on disk. Running
  this file exits with an error listing what is missing.

  See README.md -> "PAZy pipeline (incomplete)" for the interface contract
  each module must satisfy, the expected inputs/outputs, and a note on why a
  rebuild should target the PAZy REST API rather than re-doing the
  Playwright scrape.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

try:
    from scraper.pazy_scraper    import run as run_scraper
    from enrichment.enrich       import run as run_enrich
    from enrichment.normalize    import run as run_normalize
except ModuleNotFoundError as exc:
    raise SystemExit(
        f"run_pipeline.py: missing pipeline component '{exc.name}'.\n"
        "\n"
        "The stage modules for this pipeline are not present in this repository.\n"
        "Each must expose a module-level run() taking no arguments:\n"
        "\n"
        "  scraper/pazy_scraper.py  run() -> writes pazy_pet_enzymes.json,\n"
        "                                    pazy_proteins_page.json\n"
        "  enrichment/enrich.py     run() -> writes pazy_enriched.json, .csv\n"
        "  enrichment/normalize.py  run() -> writes pazy_clean.json, .csv\n"
        "\n"
        "See README.md -> 'PAZy pipeline (incomplete)' for the full rebuild spec."
    ) from exc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=int, default=1,
                        help="Stage to start from (1=scrape, 2=enrich, 3=normalize)")
    args = parser.parse_args()

    stages = {
        1: ("Scrape PAZy",            run_scraper),
        2: ("Enrich via APIs",        run_enrich),
        3: ("Normalize to schema",    run_normalize),
    }

    for stage_num, (label, fn) in stages.items():
        if stage_num < args.stage:
            print(f"[skip] Stage {stage_num}: {label}")
            continue
        print(f"\n{'='*60}")
        print(f"Stage {stage_num}: {label}")
        print(f"{'='*60}")
        fn()

    print("\nPipeline complete.")
    print("Final output: output/pazy_clean.json and output/pazy_clean.csv")


if __name__ == "__main__":
    main()
