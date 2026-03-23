"""
Classify accessions in petadex_nr.csv (or any accessions CSV) into:
  - uniprot.csv   : UniProt accessions
  - ncbi.csv      : NCBI Entrez accessions

UniProt pattern (per UniProt docs):
  - Legacy 6-char: [OPQ][0-9][A-Z0-9]{3}[0-9]  or  [A-NR-Z][0-9][A-Z][A-Z0-9]{2}[0-9]
  - TrEMBL long:   A0A[A-Z0-9]+  (typically 10 chars)

Usage:
  python classify_accessions.py [input_csv] [output_dir]

Defaults:
  input_csv  = petadex_nr.csv  (in same directory as this script)
  output_dir = .               (same directory)
"""

import csv
import re
import sys
from pathlib import Path

UNIPROT_RE = re.compile(
    r'^(?:[OPQ][0-9][A-Z0-9]{3}[0-9]'       # legacy P/Q/O 6-char
    r'|[A-NR-Z][0-9][A-Z][A-Z0-9]{2}[0-9]'  # legacy A-Z 6-char
    r'|A0A[A-Z0-9]+)$'                        # TrEMBL extended (A0A...)
)

def classify(input_path: Path, output_dir: Path):
    output_dir.mkdir(parents=True, exist_ok=True)
    uniprot_path = output_dir / "uniprot.csv"
    ncbi_path    = output_dir / "ncbi.csv"

    counts = {"uniprot": 0, "ncbi": 0, "total": 0}

    with (
        open(input_path, newline="") as fin,
        open(uniprot_path, "w", newline="") as f_up,
        open(ncbi_path,    "w", newline="") as f_ncbi,
    ):
        reader = csv.DictReader(fin)
        fieldnames = reader.fieldnames

        w_up   = csv.DictWriter(f_up,   fieldnames=fieldnames)
        w_ncbi = csv.DictWriter(f_ncbi, fieldnames=fieldnames)
        w_up.writeheader()
        w_ncbi.writeheader()

        for row in reader:
            acc = row["genbank_accession_id"].strip()
            counts["total"] += 1

            if UNIPROT_RE.match(acc):
                w_up.writerow(row)
                counts["uniprot"] += 1
            else:
                w_ncbi.writerow(row)
                counts["ncbi"] += 1

            if counts["total"] % 500_000 == 0:
                print(f"  processed {counts['total']:,} rows …")

    print(f"\nDone.")
    print(f"  Total   : {counts['total']:>10,}")
    print(f"  UniProt : {counts['uniprot']:>10,}  → {uniprot_path}")
    print(f"  NCBI    : {counts['ncbi']:>10,}  → {ncbi_path}")


if __name__ == "__main__":
    script_dir = Path(__file__).parent

    input_csv  = Path(sys.argv[1]) if len(sys.argv) > 1 else script_dir / "petadex_nr.csv"
    output_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else script_dir

    print(f"Input  : {input_csv}")
    print(f"Output : {output_dir}")
    classify(input_csv, output_dir)
