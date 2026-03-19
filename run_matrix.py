"""Orchestrate the dependency test matrix on Coiled.

Phase 1: Create all named Coiled software environments in parallel.
         Each combo gets a deterministic name (hash of dep revs) so envs
         are reused across runs if nothing changed.
         Environments are built as conda envs with all deps (including git+
         URLs) in the pip: section, which bypasses Coiled's client-side
         filtering of git+ specs.

Phase 2: For each combo, submit all (mode, parallel) test cases via .map().
         Tasks run in parallel on Coiled workers within each combo.

Usage:
    op run --env-file .env -- uv run python run_matrix.py

Output layout:
    results/
      {combo_id}/
        metadata.json          # dep labels + revs
        run_log.csv            # timing + memory metrics
        {mode}__{parallel}.html  # memray flamegraphs
"""

import csv
import hashlib
import itertools
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import coiled
import yaml


# ---------------------------------------------------------------------------
# Matrix helpers
# ---------------------------------------------------------------------------

def load_matrix(path: str = "deps_matrix.yaml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def iter_dep_combos(matrix: dict):
    """Cartesian product over non-hidden deps only."""
    deps = {k: v for k, v in matrix["dependencies"].items() if not v.get("hidden", False)}
    pkgs = list(deps.keys())
    for combo in itertools.product(*[deps[p]["revisions"] for p in pkgs]):
        yield dict(zip(pkgs, combo))


def combo_id(combo: dict) -> str:
    key = json.dumps({k: v["rev"] for k, v in sorted(combo.items())})
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def combo_label(combo: dict) -> str:
    return " | ".join(f"{k}:{v['label']}" for k, v in combo.items())


def valid_test_cases(modes: list[str], parallel_modes: list[str]) -> list[dict]:
    """Only open_virtual_mfdataset supports --parallel; others always use false."""
    return [
        {"mode": m, "parallel": p}
        for m in modes for p in parallel_modes
        if m == "open_virtual_mfdataset" or p == "false"
    ]


def all_pip_specs(combo: dict, matrix: dict) -> list[str]:
    """Build the full pip install list for a combo from the matrix.

    Varied deps use the combo's chosen revision; hidden (fixed) deps use their
    single pinned revision. The pip template in the matrix uses {rev} as a
    placeholder for the revision/version string.
    """
    specs = []
    deps = matrix["dependencies"]
    for pkg, revision in combo.items():
        specs.append(deps[pkg]["pip"].format(rev=revision["rev"]))
    for pkg, cfg in deps.items():
        if cfg.get("hidden", False):
            specs.append(cfg["pip"].format(rev=cfg["revisions"][0]["rev"]))
    return specs


# ---------------------------------------------------------------------------
# Coiled: env creation (phase 1) + task runner (phase 2)
# ---------------------------------------------------------------------------

def create_env(env_name: str, specs: list[str]) -> None:
    """Create (or verify) a named Coiled software environment.

    Uses a conda env with all deps in the pip section. This bypasses Coiled's
    client-side filtering of git+ URLs (which parse_pip drops as "local paths"),
    since parse_conda sends pip-section entries directly to raw_pip without
    calling parse_pip.

    Safe to call concurrently from threads (pure HTTP, no asyncio).
    """
    import platform
    # Coiled's scheduler/workers need `distributed` (and `coiled`) to start.
    # With pip= Coiled injects these automatically; with conda= we must add them.
    coiled_version = coiled.__version__
    conda_env = {
        "channels": ["conda-forge"],
        "dependencies": [
            f"python={platform.python_version()}",
            "pip",
            {"pip": [f"coiled=={coiled_version}", "distributed"] + specs},
        ],
    }
    print(f"  [{env_name}] building with {len(specs)} packages...")
    coiled.create_software_environment(
        name=env_name,
        workspace="earthmover-devs-gcp",
        conda=conda_env,
        use_uv_installer=False,
        force_rebuild=True,
    )
    print(f"  [{env_name}] ready")


def make_map_fn(environ: dict, env_name: str):
    """Return run_task.map bound to a pre-built named env.

    test_src and analyze_src are captured in the closure and serialized once
    by cloudpickle — not passed per task.
    """
    test_src = Path("test_script.py").read_text()
    analyze_src = Path("analyze_memray.py").read_text()

    @coiled.function(
        software=env_name,
        workspace="earthmover-devs-gcp",
        environ=environ,
        cpu=4,
        memory="16 GiB",
        idle_timeout="30 minutes",
        spot_policy="on-demand",
    )
    def run_task(params: dict) -> dict:
        import importlib.metadata
        import importlib.util
        import json
        import subprocess
        import sys
        import time
        from pathlib import Path as P

        import memray

        def _load_module(name, src):
            P(f"{name}.py").write_text(src)
            spec = importlib.util.spec_from_file_location(name, f"{name}.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        test_mod = _load_module("test_script", test_src)
        analyze_mod = _load_module("analyze_memray", analyze_src)

        mode, parallel = params["mode"], params["parallel"]
        bin_path = f"/tmp/{mode}__{parallel}.bin"
        html_path = f"/tmp/{mode}__{parallel}.html"

        def _installed_versions():
            out = {}
            for dist in importlib.metadata.distributions():
                name = dist.metadata["Name"]
                if not name:
                    continue
                entry = {"version": dist.metadata["Version"]}
                raw = dist.read_text("direct_url.json")
                if raw:
                    info = json.loads(raw)
                    vcs = info.get("vcs_info", {})
                    entry.update(
                        url=info.get("url"),
                        requested_revision=vcs.get("requested_revision"),
                        commit_id=vcs.get("commit_id"),
                    )
                out[name] = entry
            return out

        installed_versions = _installed_versions()

        import threading
        import traceback as tb

        import psutil

        SAMPLE_INTERVAL = 0.5

        def _monitor(stop_event, cpu_samples, recv_rate_samples):
            psutil.cpu_percent(interval=None)  # discard first (always 0.0)
            prev_recv = psutil.net_io_counters().bytes_recv
            prev_t = time.perf_counter()
            while not stop_event.is_set():
                stop_event.wait(SAMPLE_INTERVAL)
                now = time.perf_counter()
                cur_recv = psutil.net_io_counters().bytes_recv
                dt = now - prev_t
                cpu_samples.append(psutil.cpu_percent(interval=None))
                recv_rate_samples.append((cur_recv - prev_recv) / dt / 1e6)  # MB/s
                prev_recv = cur_recv
                prev_t = now

        # Bare run for wall-clock timing, success status, CPU and network metrics
        error_tb = ""
        cpu_samples: list[float] = []
        recv_rate_samples: list[float] = []
        stop_evt = threading.Event()
        monitor_thread = threading.Thread(
            target=_monitor, args=(stop_evt, cpu_samples, recv_rate_samples), daemon=True
        )
        monitor_thread.start()
        t0 = time.perf_counter()
        try:
            test_mod.run_test(mode, parallel)
            status = "success"
        except Exception:
            status = "failed"
            error_tb = tb.format_exc()
            print(f"[FAILED] {mode}/{parallel}:\n{error_tb}")
        t_bare = round(time.perf_counter() - t0, 1)
        stop_evt.set()
        monitor_thread.join()

        peak_cpu_pct = round(max(cpu_samples, default=0.0), 1)
        avg_cpu_pct = round(sum(cpu_samples) / len(cpu_samples), 1) if cpu_samples else 0.0
        peak_recv_mb_s = round(max(recv_rate_samples, default=0.0), 2)
        avg_recv_mb_s = round(sum(recv_rate_samples) / len(recv_rate_samples), 2) if recv_rate_samples else 0.0

        # memray.Tracker instruments the in-process call rather than spawning a
        # fresh interpreter. RSS includes the Coiled worker baseline, but that
        # baseline is identical across all tasks so cross-combo comparisons remain
        # valid. Absolute RSS will be slightly higher than a clean subprocess would
        # show.
        t0 = time.perf_counter()
        try:
            with memray.Tracker(bin_path):
                test_mod.run_test(mode, parallel)
        except Exception:
            pass
        t_memray = round(time.perf_counter() - t0, 1)

        # Flamegraph HTML (still needs CLI)
        subprocess.run(
            [sys.executable, "-m", "memray", "flamegraph", bin_path, "--output", html_path, "--force"],
            capture_output=True,
        )

        return {
            "mode": mode,
            "parallel": parallel,
            "status": status,
            "error": error_tb,
            "duration_bare_s": t_bare,
            "duration_memray_s": t_memray,
            "peak_cpu_pct": peak_cpu_pct,
            "avg_cpu_pct": avg_cpu_pct,
            "peak_recv_mb_s": peak_recv_mb_s,
            "avg_recv_mb_s": avg_recv_mb_s,
            **analyze_mod.analyze(bin_path),
            "flamegraph_html": P(html_path).read_text() if P(html_path).exists() else "",
            "installed_versions": installed_versions,
        }

    return run_task.map


# ---------------------------------------------------------------------------
# Save results locally
# ---------------------------------------------------------------------------

CSV_FIELDS = [
    "mode", "parallel", "status", "error",
    "duration_bare_s", "duration_memray_s",
    "peak_cpu_pct", "avg_cpu_pct",
    "peak_recv_mb_s", "avg_recv_mb_s",
    "peak_mb", "mid_rss_mb", "final_rss_mb",
]


def save_results(out_dir: Path, combo: dict, cid: str, results: list[dict]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    installed_versions = results[0].get("installed_versions", {}) if results else {}
    (out_dir / "metadata.json").write_text(
        json.dumps(
            {"id": cid, "label": combo_label(combo), "deps": combo, "installed_versions": installed_versions},
            indent=2,
        )
    )
    with open(out_dir / "run_log.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows({k: r[k] for k in CSV_FIELDS} for r in results)
    for r in results:
        if html := r.get("flamegraph_html", ""):
            (out_dir / f"{r['mode']}__{r['parallel']}.html").write_text(html)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--modes", nargs="+", metavar="MODE",
        help="Restrict to these modes (default: all from matrix). "
             "E.g. --modes open_virtual_dataset open_virtual_mfdataset",
    )
    parser.add_argument(
        "--parallel", nargs="+", metavar="PARALLEL",
        help="Restrict to these parallel modes (default: all from matrix). "
             "E.g. --parallel false threadpool",
    )
    args = parser.parse_args()

    matrix = load_matrix()

    gcs_key = os.environ.get("GOOGLE_SERVICE_ACCOUNT_KEY")
    if not gcs_key:
        raise EnvironmentError(
            "GOOGLE_SERVICE_ACCOUNT_KEY not set. "
            "Try: op run --env-file .env -- uv run python run_matrix.py"
        )
    environ = {"GOOGLE_SERVICE_ACCOUNT_KEY": gcs_key}

    modes = matrix["test_axes"]["modes"]
    if args.modes:
        unknown = set(args.modes) - set(modes)
        if unknown:
            raise ValueError(f"Unknown mode(s): {unknown}. Valid: {modes}")
        modes = args.modes
    parallel_modes = matrix["test_axes"]["parallel_modes"]
    if args.parallel:
        unknown = set(args.parallel) - set(parallel_modes)
        if unknown:
            raise ValueError(f"Unknown parallel mode(s): {unknown}. Valid: {parallel_modes}")
        parallel_modes = args.parallel
    test_cases = valid_test_cases(modes, parallel_modes)

    combos = list(iter_dep_combos(matrix))
    combo_data = []
    for combo in combos:
        cid = combo_id(combo)
        env_name = f"memray-bench-{cid}"
        specs = all_pip_specs(combo, matrix)
        combo_data.append((combo, cid, env_name, specs))

    print(f"Dep combos: {len(combos)}  ×  test cases: {len(test_cases)}  = {len(combos) * len(test_cases)} total tasks\n")

    # Phase 1: build all environments in parallel (pure HTTP — safe to thread)
    print(f"Building {len(combos)} environment(s) in parallel...")
    with ThreadPoolExecutor(max_workers=len(combos)) as ex:
        futs = {ex.submit(create_env, env_name, specs): env_name
                for _, _, env_name, specs in combo_data}
        for f in as_completed(futs):
            f.result()  # re-raise any build errors immediately
    print()

    # Phase 2: submit tasks against pre-built envs — all combos in parallel
    def run_combo(combo, cid, env_name):
        print(f"{'=' * 60}\n{combo_label(combo)}\n{'=' * 60}")
        map_fn = make_map_fn(environ, env_name)
        print(f"  Submitting {len(test_cases)} tasks...")
        results = list(map_fn(test_cases))
        save_results(Path("results") / cid, combo, cid, results)
        print(f"  → saved to results/{cid}/\n")

    with ThreadPoolExecutor(max_workers=len(combos)) as ex:
        futs = {ex.submit(run_combo, combo, cid, env_name): combo_label(combo)
                for combo, cid, env_name, _ in combo_data}
        for f in as_completed(futs):
            f.result()

    print("All done. Build the report with: python build_report.py")


if __name__ == "__main__":
    main()
