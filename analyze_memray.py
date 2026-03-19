"""Analyze a memray .bin file and report memory stats.

Prints a single CSV line: peak_mb,mid_rss_mb,final_rss_mb
"""

import sys
from memray._memray import FileReader


def analyze(bin_path: str) -> dict:
    reader = FileReader(bin_path)
    snaps = list(reader.get_memory_snapshots())
    reader.close()

    if len(snaps) < 2:
        return {"peak_mb": 0, "mid_rss_mb": 0, "final_rss_mb": 0}

    peak_rss = max(s.rss for s in snaps)
    mid_rss = snaps[len(snaps) // 2].rss
    final_rss = snaps[-1].rss

    return {
        "peak_mb": round(peak_rss / 1e6, 1),
        "mid_rss_mb": round(mid_rss / 1e6, 1),
        "final_rss_mb": round(final_rss / 1e6, 1),
    }


if __name__ == "__main__":
    result = analyze(sys.argv[1])
    print(f"{result['peak_mb']},{result['mid_rss_mb']},{result['final_rss_mb']}")
