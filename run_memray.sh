#!/usr/bin/env bash
set -uo pipefail

OUTDIR="memray_results"
mkdir -p "$OUTDIR"
LOGFILE="${OUTDIR}/run_log.csv"

MODES=("parse" "open_virtual_dataset" "open_virtual_mfdataset")
PARALLELS=("false" "dask" "lithops" "threadpool" "processpool")

echo "mode,parallel,status,duration_s" > "$LOGFILE"

for mode in "${MODES[@]}"; do
    if [ "$mode" = "open_virtual_mfdataset" ]; then
        parallel_opts=("${PARALLELS[@]}")
    else
        # --parallel only applies to open_virtual_mfdataset
        parallel_opts=("false")
    fi

    for parallel in "${parallel_opts[@]}"; do
        name="${mode}__parallel_${parallel}"
        binfile="${OUTDIR}/${name}.bin"
        htmlfile="${OUTDIR}/${name}.html"

        echo "============================================"
        echo "Running: mode=${mode}  parallel=${parallel}"
        echo "============================================"

        start_time=$(python3 -c "import time; print(time.time())")

        if memray run -o "$binfile" --force \
            python test_script.py --mode "$mode" --parallel "$parallel"; then
            memray flamegraph -o "$htmlfile" --force "$binfile"
            status="success"
        else
            echo "FAILED: mode=${mode}  parallel=${parallel} — skipping flamegraph"
            status="failed"
        fi

        end_time=$(python3 -c "import time; print(time.time())")
        duration=$(python3 -c "print(f'{$end_time - $start_time:.1f}')")
        echo "${mode},${parallel},${status},${duration}" >> "$LOGFILE"

        echo ""
    done
done

echo "Done. Results in ${OUTDIR}/"
echo ""
echo "Summary:"
column -t -s',' "$LOGFILE"
