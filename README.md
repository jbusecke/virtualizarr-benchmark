# Increasing memory issue
In the 'full' notebook to ingest data we noticed that ram was rapidly increasing for each generate refs/write/commit batch. This should not be the case and will prevent a 'set it and forget it' ingestion of large amounts of native zarr stores.

**I diagnosed memory useage mainly from the coiled metrics dashboard**. Locally it was harder to try this due low ram and a bunch of other things going on.

## Steps in the project
- The memory increase observed is (at least not entirely) a problem with IC, we can reproduce this entirely without it and this repo focuses on the VZ related memory increase.
- It is not a notebook specific thing we can reproduce with a script
- It is not the parser in a script (run the test script with `--mode parse`) to confirm
- It is not to first order an issue with `open_virtual_mfdataset` but mostly an issue with the lithops executor (see https://github.com/zarr-developers/VirtualiZarr/pull/925 and related)
  - I am still seeing a subtle increase in RAM when using ``--mode open_virtual_mfdataset` + `--parallel false`! See [](./screenshots/open_mf_serial.png) which might need some more attention in the future


## How to use

`test_script.py` is the central source of truth here. I run it with uv specifying different 'modes' and 'parallel' implementations via CLI. 

I also use uv script dependencies to test things with different commits.

We need to pass the key for a service account here in order to allow access to gcs. I stored the json key in 1PW and am injecting it into the environment in the following ways:

### Locally 
Prepend `op run --env-file=.env <your command>` to replace the 1PW pointer with the secret at runtime (this only works if you have a valid Json key in your PW with the same ID!)

```
op run --env-file=.env -- uv run test_script.py
```

### Coiled
I am injecting the key as env variable when I start a coiled nb: 
```
uv run coiled notebook start \
  --sync \
  --cpu=16 \
  --workspace earthmover-devs-gcp \
  --env GOOGLE_SERVICE_ACCOUNT_KEY="$(op read 'op://DeepMind/api/long-lived-key')"
```
`--sync` does not work in the co-working space

If run with uv script dependencies or using a nested pyproject.yaml uv configuration you need to set
```
export UV_PROJECT_ENVIRONMENT=/scratch/synced/.venv
```
and then you can run the script 
```
uv run test_script.py
```
Or the full suite of tests with 
```
uv run ./run_memray.sh
```

> ![WARNING]
> Make sure to properly shut down the juyperlab terminal (in the running kernels and terminals) at the end of every test run, not doing that somehow does not release memory? **which also explains my mixed interpretations of results earlier 🤬

### Complex reproducer
The case observed in the original data ingestion notebook seems to be reproducible with 

```
uv run test_script.py --parallel 'lithops' --mode open_virtual_mfdataset
```
> Use a commit hash earlier than https://github.com/zarr-developers/VirtualiZarr/pull/925/commits to reproduce going forward

### Narrowing the problem down
Ok so my suspicion is that there is something wrong with open_mfdataset (even when using parallel=False?)
- [x] Testing this right now with `uv run test_script.py --parallel false --mode open_virtual_mfdataset`. This takes forever, but if the ram increases to similar levels parallel has nothing to do with it, it just accelerates the problem. **Oh yeah wow, this actually increases the memory FASTER than with parallel. That is soo weird!** Timing was ok, took around 250 s per 32 store batch -> ~ 7s per file (this includes a small overhead for the concatenation), my previous statement about this taking longer was wrongly based on ingesting all files in each batch.
- [x] Last test is to confirm that this does not happen when just opening all files with `open_virtual_dataset`. This will take long again. Yeah after 200+ stores the memory is flattttt!


## Other ideas
- [x] Test out the influence of loaded variables. Does the problem go away with less loaded variables? Nope.
- [x] But what about if I totally drop it? Tom suspected something like this being the issue: https://github.com/zarr-developers/VirtualiZarr/issues/468. This seemed to have solved the non parallel case (i just coded up a bypass and returned the datasets)
- [x] Now I **have a solution** that includes the closer logic + lithops cleanup fix. BUT was this just a lithops issue after all?
- [ ] **DOES THIS WORK WITH open_mfdataset and the serial executor?
    - [ ] test before our fix
    - [x] Test after our fix (using 
    `216fb0989a88b916f6ca7f3a2e744d35ca59deaf` as VZ hash)
      - very slight increase, see above.
