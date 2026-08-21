#!/bin/bash

# --- Reset flag ---
if [[ "$1" == "--reset" ]]; then
    echo "Resetting pipeline state..."
    rm -f petadex_blastnr_metadata.csv
    rm -f petadex_blastnr_metadata.checkpoint
    rm -f fetch_ncbi_metadata.log
    rm -f run.out
    rm -rf xml_dump/
    echo "Done. Run without --reset to start fresh."
    exit 0
fi

# --- Original loop ---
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