import os
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from datetime import date, timedelta
import time

import xarray as xr
from obstore.store import GCSStore

from virtualizarr import open_virtual_dataset, open_virtual_mfdataset
from virtualizarr.parsers import ZarrParser
from obspec_utils.registry import ObjectStoreRegistry

BUCKET = "gs://weathernext"

PARALLEL_MAP = {
    "threadpool": ThreadPoolExecutor,
    "processpool": ProcessPoolExecutor,
}


def parse_parallel(x):
    if isinstance(x, bool):
        return x
    if isinstance(x, str):
        if x.lower() == "false":
            return False
        if x.lower() in PARALLEL_MAP:
            return PARALLEL_MAP[x.lower()]
        return x  # 'dask' or 'lithops'
    return x


def get_urls(n: int = 32) -> list[str]:
    paths = [
        f"weathernext_2_0_0/zarr/2025_to_present/{d:%Y%m%d}_{h:02d}hr_01_preds/predictions.zarr"
        for d in (date(2025, 1, 1) + timedelta(days=i) for i in range((date.today() - date(2025, 1, 1)).days))
        for h in (0, 6, 12, 18)
    ]
    return [f"{BUCKET}/{path}" for path in paths][:n]


def run_test(mode: str, parallel):
    parallel = parse_parallel(parallel)

    gcs_store = GCSStore(
        bucket=BUCKET.replace("gs://", ""),
        service_account_key=os.environ["GOOGLE_SERVICE_ACCOUNT_KEY"],
    )
    registry = ObjectStoreRegistry({BUCKET: gcs_store})
    parser = ZarrParser()
    urls = get_urls()

    if mode == "parse":
        for i, url in enumerate(urls):
            print(f"{i}th url")
            t0 = time.perf_counter()
            parser(url, registry=registry)
            print(f"  [refs]   {time.perf_counter() - t0:.2f}s")

    elif mode == "open_virtual_dataset":
        for i, url in enumerate(urls):
            print(f"{i}th url")
            t0 = time.perf_counter()
            open_virtual_dataset(url, parser=parser, registry=registry)
            print(f"  [refs]   {time.perf_counter() - t0:.2f}s")

    elif mode == "open_virtual_mfdataset":
        import contextlib
        import dask

        # When parallel="dask", force a local threaded scheduler so dask.compute()
        # never escapes to a remote distributed cluster (e.g. the Coiled cluster
        # this task is running on).
        dask_ctx = (
            dask.config.set(scheduler="threads")
            if parallel == "dask"
            else contextlib.nullcontext()
        )
        batchsize = 4
        n_batches = -(-len(urls) // batchsize)
        for i in range(0, len(urls), batchsize):
            batch = urls[i : i + batchsize]
            batch_name = f"batch_{i // batchsize + 1:03d}_of_{n_batches:03d}"
            print(batch_name)
            t0 = time.perf_counter()
            with dask_ctx:
                open_virtual_mfdataset(
                    urls=batch,
                    parser=parser,
                    parallel=parallel,
                    loadable_variables=["time", "lat", "lon", "level", "sample", "datetime", "init_time"],
                    registry=registry,
                    combine="nested",
                    concat_dim="init_time",
                    coords="minimal",
                    compat="override",
                    join="override",
                )
            print(f"  [refs]   {time.perf_counter() - t0:.2f}s")


if __name__ == "__main__":
    import argparse

    arg_parser = argparse.ArgumentParser()
    arg_parser.add_argument("--parallel", type=parse_parallel, default=False)
    arg_parser.add_argument(
        "--mode",
        choices=["parse", "open_virtual_dataset", "open_virtual_mfdataset"],
        default="open_virtual_dataset",
    )
    args = arg_parser.parse_args()
    run_test(args.mode, args.parallel)
