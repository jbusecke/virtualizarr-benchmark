# virtualizarr-benchmark
I built this to diagnose specific issues with certain executors within Virtualizarr, but I think this could be potentially extended to diagnose end to end performance (runtime + memory behavior) for arbitrary combinations of dependencies.

## Quickstart (matrix benchmark)

Install dependencies (includes `coiled` and dev tools):
```bash
uv sync --extra dev
```

Run the full benchmark matrix on Coiled:
```bash
op run --env-file .env -- uv run python run_matrix.py
```

Build and serve the HTML report locally:
```bash
uv run python build_report.py
uv run python -m http.server --directory results 8080
```

Run `test_script.py` locally for a single case:
```bash
op run --env-file .env -- uv run python test_script.py --mode open_virtual_mfdataset --parallel false
```
In the 'full' notebook to ingest data we noticed that ram was rapidly increasing for each generate refs/write/commit batch. This should not be the case and will prevent a 'set it and forget it' ingestion of large amounts of native zarr stores.

## Requirements
- Access to a GCS service account to access the native zarr stores used in this example
- uv
- Recommended: coiled (you can run the script locally if necessary)

## Roadmap to generalization
- Replace the dataset with another large native zarr store that is available with anon access.
- Add options to add writing to icechunk to the benchmarks
- Add options for different parsers and example datasets