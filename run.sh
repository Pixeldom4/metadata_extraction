#!/bin/bash
while true; do
    python3 fetch_ncbi_metadata.py --input family-representatives-ncbi.csv --output family-representatives-metadata.csv
    EXIT_CODE=$?
    if [ $EXIT_CODE -eq 0 ]; then
        echo "Completed successfully"
        break
    fi
    echo "Script exited with code $EXIT_CODE, restarting in 60s..."
    sleep 60
done