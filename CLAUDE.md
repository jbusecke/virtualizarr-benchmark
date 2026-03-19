# memory_increase

Benchmarks VirtualiZarr (+ icechunk, zarr) across dependency combos for memory profiling.

## What it does
- Defines a test matrix in `deps_matrix.yaml` (git hashes per dep, test axes)
- Runs each combo on Coiled (parallel cloud VMs) with memray
- Saves results locally under `results/{combo_id}/`
- Generates a static HTML report with metrics table + flamegraph viewer

## Key files
| File | Role |
|------|------|
| `deps_matrix.yaml` | Test matrix config — edit this to add/change dep revisions |
| `run_matrix.py` | Coiled orchestrator — reads matrix, submits jobs, saves results |
| `test_script.py` | The actual benchmark — importable `run_test(mode, parallel)` |
| `analyze_memray.py` | Reads a `.bin` file, returns peak/mid/final RSS in MB |
| `build_report.py` | Generates `results/index.html` from saved results |

## Run
```bash
op run --env-file .env -- python run_matrix.py
python build_report.py
python -m http.server --directory results 8080
```

## See `docs/architecture.md` for full design details.
