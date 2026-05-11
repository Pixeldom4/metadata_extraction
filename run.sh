#!/bin/bash
# run.sh — drive the petadex_blastnr_orfs metadata fetch with auto-restart on crash.
# Assumes petadex_blastnr_orfs.csv has been produced via:
#   awk -F'|' 'BEGIN{print "protein_id,genbank_accession_id"} /^>/ {sub(/^>/,"",$1); print $1","$2}' \
#       petadex_blastnr_orfs.fa > petadex_blastnr_orfs.csv

while true; do
    python3 fetch_ncbi_metadata.py --input petadex_blastnr_orfs.csv --output petadex_blastnr_metadata.csv
    EXIT_CODE=$?
    if [ $EXIT_CODE -eq 0 ]; then
        echo "Completed successfully"
        break
    fi
    echo "Script exited with code $EXIT_CODE, restarting in 60s..."
    sleep 60
done