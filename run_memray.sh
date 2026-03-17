#!/usr/bin/env bash
#
# Usage:
#   With 1Password (local): op run --env-file=.env -- ./run_memray.sh
#   With env var set:        GOOGLE_SERVICE_ACCOUNT_KEY=... ./run_memray.sh
#
set -uo pipefail

OUTDIR="memray_results"
mkdir -p "$OUTDIR"
LOGFILE="${OUTDIR}/run_log.csv"

MODES=("parse" "open_virtual_dataset" "open_virtual_mfdataset")
PARALLELS=("false" "dask" "lithops" "threadpool" "processpool")

echo "mode,parallel,status,duration_bare_s,duration_memray_s,peak_mb,mid_rss_mb,final_rss_mb,growth_ratio,verdict" > "$LOGFILE"

for mode in "${MODES[@]}"; do
    if [ "$mode" = "open_virtual_mfdataset" ]; then
        parallel_opts=("${PARALLELS[@]}")
    else
        parallel_opts=("false")
    fi

    for parallel in "${parallel_opts[@]}"; do
        name="${mode}__parallel_${parallel}"
        binfile="${OUTDIR}/${name}.bin"
        htmlfile="${OUTDIR}/${name}.html"

        # --- Run WITHOUT memray (baseline timing) ---
        echo "============================================"
        echo "Running (no profiler): mode=${mode}  parallel=${parallel}"
        echo "============================================"

        start_time=$(python3 -c "import time; print(time.time())")

        if uv run python test_script.py --mode "$mode" --parallel "$parallel"; then
            bare_status="success"
        else
            echo "FAILED (bare): mode=${mode}  parallel=${parallel}"
            bare_status="failed"
        fi

        end_time=$(python3 -c "import time; print(time.time())")
        duration_bare=$(python3 -c "print(f'{$end_time - $start_time:.1f}')")

        echo ""

        # --- Run WITH memray ---
        echo "============================================"
        echo "Running (memray): mode=${mode}  parallel=${parallel}"
        echo "  bin:  ${binfile}"
        echo "  html: ${htmlfile}"
        echo "============================================"

        start_time=$(python3 -c "import time; print(time.time())")

        if uv run memray run --aggregate -o "$binfile" --force \
            test_script.py --mode "$mode" --parallel "$parallel"; then
            uv run memray flamegraph -o "$htmlfile" --force "$binfile"
            memray_status="success"
            mem_stats=$(uv run python analyze_memray.py "$binfile" 2>/dev/null)
        else
            echo "FAILED (memray): mode=${mode}  parallel=${parallel} — skipping flamegraph"
            memray_status="failed"
            mem_stats=",,,,error"
        fi

        end_time=$(python3 -c "import time; print(time.time())")
        duration_memray=$(python3 -c "print(f'{$end_time - $start_time:.1f}')")

        # Combine status
        if [ "$bare_status" = "success" ] && [ "$memray_status" = "success" ]; then
            status="success"
        elif [ "$bare_status" = "failed" ] && [ "$memray_status" = "failed" ]; then
            status="failed"
        else
            status="${bare_status}/${memray_status}"
        fi

        echo "${mode},${parallel},${status},${duration_bare},${duration_memray},${mem_stats}" >> "$LOGFILE"

        echo ""
    done
done

echo "Done. Results in ${OUTDIR}/"
echo ""
echo "Summary:"
column -t -s',' "$LOGFILE"
