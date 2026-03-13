
import argparse
import os
from datetime import date, timedelta
import time

import xarray as xr
from obstore.store import GCSStore

from virtualizarr import open_virtual_dataset, open_virtual_mfdataset
from virtualizarr.parsers import ZarrParser
from obspec_utils.registry import ObjectStoreRegistry

bucket = "gs://weathernext"

paths = [
    f"weathernext_2_0_0/zarr/2025_to_present/{d:%Y%m%d}_{h:02d}hr_01_preds/predictions.zarr"
    for d in (date(2025, 1, 1) + timedelta(days=i) for i in range((date.today() - date(2025, 1, 1)).days)) # exclude today
    for h in (0, 6, 12, 18)
]
urls = [f"{bucket}/{path}" for path in paths]

urls = urls

gcs_store = GCSStore(
    bucket=bucket.replace('gs://',''),
    service_account_key=os.environ["GOOGLE_SERVICE_ACCOUNT_KEY"],
)

arg_parser = argparse.ArgumentParser()
def parse_parallel(x):
    if x.lower() == 'false':
        return False
    return x  # 'dask' or 'lithops'

arg_parser.add_argument('--parallel', type=parse_parallel, default=False)
arg_parser.add_argument('--mode', choices=['parse', 'open_virtual_dataset', 'open_virtual_mfdataset'], default='open_virtual_dataset')
args = arg_parser.parse_args()

registry = ObjectStoreRegistry({bucket: gcs_store})
parser = ZarrParser()

if args.mode == 'parse':
    for i, url in enumerate(urls):
        print(f"{i}th url")
        t0 = time.perf_counter()
        parsed = parser(url, registry=registry)
        t1 = time.perf_counter()
        print(f"  [refs]   {t1 - t0:.2f}s")

elif args.mode == 'open_virtual_dataset':
    for i, url in enumerate(urls):
        print(f"{i}th url")
        t0 = time.perf_counter()
        vds = open_virtual_dataset(url, parser=parser, registry=registry)
        t1 = time.perf_counter()
        print(f"  [refs]   {t1 - t0:.2f}s")

elif args.mode == 'open_virtual_mfdataset':
    batchsize = 32
    for i in range(0, len(urls), batchsize):
        batch = urls[i:i + batchsize]
        batch_name = f"batch_{i // batchsize + 1:03d}_of_{-(-len(urls) // batchsize):03d}"
        print(batch_name)

        t0 = time.perf_counter()
        vds = open_virtual_mfdataset(
            urls=batch, 
            parser=parser,
            parallel=args.parallel,
            # bypass_combine=True,
            loadable_variables=['time', 'lat', 'lon', 'level','sample', 'datetime', 'init_time'],
            registry=registry,
            combine='nested',
            concat_dim='init_time',
            coords='minimal',
            compat='override',
            join='override',
        )
        # vds.close()
        # del vds
        # gc.collect()
        t1 = time.perf_counter()
        print(f"  [refs]   {t1 - t0:.2f}s")