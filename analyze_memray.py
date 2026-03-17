"""Analyze a memray .bin file and report memory growth heuristic.

Prints a single CSV line: peak_mb,mid_rss_mb,final_rss_mb,growth_ratio,verdict
- growth_ratio = final_rss / mid_rss
- verdict = "growing" if ratio > 1.1, else "stable"
"""

import sys
from memray._memray import FileReader


def analyze(bin_path: str) -> dict:
    reader = FileReader(bin_path)
    snaps = list(reader.get_memory_snapshots())
    reader.close()

    if len(snaps) < 2:
        return {"peak_mb": 0, "mid_rss_mb": 0, "final_rss_mb": 0, "growth_ratio": 0, "verdict": "too_few_snapshots"}

    peak_rss = max(s.rss for s in snaps)
    mid_idx = len(snaps) // 2
    mid_rss = snaps[mid_idx].rss
    final_rss = snaps[-1].rss

    if mid_rss == 0:
        ratio = float("inf")
    else:
        ratio = final_rss / mid_rss

    verdict = "growing" if ratio > 1.1 else "stable"

    return {
        "peak_mb": round(peak_rss / 1e6, 1),
        "mid_rss_mb": round(mid_rss / 1e6, 1),
        "final_rss_mb": round(final_rss / 1e6, 1),
        "growth_ratio": round(ratio, 3),
        "verdict": verdict,
    }


if __name__ == "__main__":
    result = analyze(sys.argv[1])
    print(f"{result['peak_mb']},{result['mid_rss_mb']},{result['final_rss_mb']},{result['growth_ratio']},{result['verdict']}")
