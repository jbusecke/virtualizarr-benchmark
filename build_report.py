"""Generate a static HTML report from results/.

Usage:
    python build_report.py
    python -m http.server --directory results 8080
    # then open http://localhost:8080
"""

import csv
import json
from pathlib import Path



def read_combos(results_dir: Path) -> list[dict]:
    combos = []
    for meta_path in sorted(results_dir.glob("*/metadata.json")):
        combo_dir = meta_path.parent
        meta = json.loads(meta_path.read_text())

        rows = []
        csv_path = combo_dir / "run_log.csv"
        if csv_path.exists():
            with open(csv_path) as f:
                rows = list(csv.DictReader(f))

        flamegraphs = sorted(
            p.name for p in combo_dir.glob("*.html")
        )

        combos.append(
            {
                "id": meta["id"],
                "label": meta["label"],
                "deps": meta.get("deps", {}),
                "installed_versions": meta.get("installed_versions", {}),
                "rows": rows,
                "flamegraphs": flamegraphs,
            }
        )
    return combos


def render_table(rows: list[dict]) -> str:
    if not rows:
        return '<p class="text-gray-500 italic">No results.</p>'

    headers = list(rows[0].keys())

    def th(h):
        return f'<th class="px-3 py-2 text-left bg-gray-100 font-semibold text-xs uppercase tracking-wide">{h}</th>'

    def td(k, v):
        if k == "status":
            colour = "text-green-700" if v == "success" else "text-red-600"
            return f"<td class='px-3 py-2 {colour} font-medium'>{v}</td>"
        return f"<td class='px-3 py-2 text-right tabular-nums'>{v}</td>"

    header_row = "".join(th(h) for h in headers)
    body_rows = "".join(
        "<tr class='border-t border-gray-100 hover:bg-blue-50'>"
        + "".join(td(k, row.get(k, "")) for k in headers)
        + "</tr>"
        for row in rows
    )
    return f"""
    <div class="overflow-x-auto rounded border border-gray-200">
      <table class="min-w-full text-sm">
        <thead><tr>{header_row}</tr></thead>
        <tbody>{body_rows}</tbody>
      </table>
    </div>"""


def render_flamegraphs(combo_id: str, flamegraphs: list[str]) -> str:
    if not flamegraphs:
        return ""

    items = []
    for name in flamegraphs:
        label = name.replace(".html", "").replace("__", " / ").replace("_", " ")
        rel_path = f"{combo_id}/{name}"
        items.append(
            f"""
        <div class="border border-gray-200 rounded overflow-hidden">
          <button
            class="w-full text-left px-4 py-2 bg-gray-50 hover:bg-gray-100 font-mono text-sm flex justify-between items-center"
            onclick="toggleFlamegraph(this)"
            data-src="{rel_path}"
          >
            <span>{label}</span>
            <span class="text-gray-400 text-xs">▶ load</span>
          </button>
          <div class="flamegraph-target"></div>
        </div>"""
        )

    return (
        "<div class='mt-8'>"
        "<h3 class='text-base font-semibold mb-3 text-gray-700'>Flamegraphs</h3>"
        "<div class='flex flex-col gap-3'>" + "".join(items) + "</div>"
        "</div>"
    )


def _rev_match_badge(requested: str, actual: str | None) -> str:
    if not actual:
        return '<span class="text-gray-400 text-xs">—</span>'
    # actual commit_id may be the full hash; requested may be a short prefix
    match = actual.startswith(requested) or requested.startswith(actual[:len(requested)])
    if match:
        return (
            f'<span class="font-mono text-xs text-green-700" title="matches requested">'
            f'{actual[:12]} ✓</span>'
        )
    return (
        f'<span class="font-mono text-xs text-red-600 font-semibold" '
        f'title="MISMATCH — requested {requested}">'
        f'{actual[:12]} ✗</span>'
    )


def render_deps_table(deps: dict, installed: dict) -> str:
    if not deps:
        return ""

    def row(pkg, info):
        requested_rev = info.get("rev", "")
        inst = installed.get(pkg, {})
        actual_commit = inst.get("commit_id") or inst.get("version", "")
        badge = _rev_match_badge(requested_rev, inst.get("commit_id"))
        return (
            f"<tr class='border-t border-gray-100'>"
            f"<td class='px-3 py-1 font-medium text-gray-700'>{pkg}</td>"
            f"<td class='px-3 py-1'>{info.get('label', '')}</td>"
            f"<td class='px-3 py-1 font-mono text-xs text-gray-500'>{requested_rev[:12]}</td>"
            f"<td class='px-3 py-1'>{badge}</td>"
            f"</tr>"
        )

    # Varied deps table (with requested vs actual comparison)
    varied_body = "".join(row(pkg, info) for pkg, info in deps.items())
    varied_table = f"""
    <table class="text-sm border border-gray-200 rounded mb-4">
      <thead><tr>
        <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide">Package</th>
        <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide">Label</th>
        <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide">Requested rev</th>
        <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide">Installed commit</th>
      </tr></thead>
      <tbody>{varied_body}</tbody>
    </table>"""

    # Full environment — collapsible
    all_rows = "".join(
        f"<tr class='border-t border-gray-100'>"
        f"<td class='px-3 py-1 font-mono text-xs'>{pkg}</td>"
        f"<td class='px-3 py-1 font-mono text-xs'>{info.get('version', '')}</td>"
        f"<td class='px-3 py-1 font-mono text-xs text-gray-500'>"
        f"{(info.get('commit_id') or '')[:12]}</td>"
        f"</tr>"
        for pkg, info in sorted(installed.items())
    )
    full_env = f"""
    <details class="mt-2">
      <summary class="cursor-pointer text-xs text-gray-500 hover:text-gray-700 select-none">
        Full environment ({len(installed)} packages)
      </summary>
      <div class="overflow-y-auto mt-2" style="max-height:300px">
        <table class="text-sm border border-gray-200 rounded w-full">
          <thead><tr>
            <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide sticky top-0">Package</th>
            <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide sticky top-0">Version</th>
            <th class="px-3 py-1 text-left bg-gray-50 text-xs uppercase tracking-wide sticky top-0">Commit</th>
          </tr></thead>
          <tbody>{all_rows}</tbody>
        </table>
      </div>
    </details>"""

    return f'<div class="mb-6">{varied_table}{full_env}</div>'


def render_combo_section(combo: dict) -> str:
    return f"""
  <div id="combo-{combo['id']}" class="combo-section hidden">
    <h2 class="text-xl font-bold mb-1">{combo['label']}</h2>
    <p class="text-gray-400 font-mono text-xs mb-4">id: {combo['id']}</p>
    {render_deps_table(combo['deps'], combo.get('installed_versions', {}))}
    {render_table(combo['rows'])}
    {render_flamegraphs(combo['id'], combo['flamegraphs'])}
  </div>"""


def build(results_dir: Path = Path("results")) -> None:
    combos = read_combos(results_dir)
    if not combos:
        print(f"No results found in {results_dir}/")
        return

    options = "\n    ".join(
        f'<option value="{c["id"]}">{c["label"]}</option>' for c in combos
    )
    sections = "\n".join(render_combo_section(c) for c in combos)
    first_id = combos[0]["id"]

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Memory Benchmark Report</title>
  <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-gray-50 text-gray-900 font-sans min-h-screen">
  <div class="max-w-7xl mx-auto px-6 py-10">

    <header class="mb-10">
      <h1 class="text-3xl font-bold tracking-tight">Memory Benchmark Report</h1>
      <p class="text-gray-500 mt-1">VirtualiZarr dependency matrix — memray profiling</p>
    </header>

    <div class="mb-8 max-w-xl">
      <label class="block text-sm font-medium text-gray-700 mb-2">
        Dependency combo
      </label>
      <select
        id="combo-select"
        onchange="showCombo(this.value)"
        class="block w-full border border-gray-300 rounded-md px-3 py-2 text-sm bg-white shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
      >
    {options}
      </select>
    </div>

    <div id="combo-content" class="bg-white rounded-lg border border-gray-200 shadow-sm p-6">
      {sections}
    </div>

  </div>

  <script>
    function showCombo(id) {{
      document.querySelectorAll('.combo-section').forEach(el => el.classList.add('hidden'));
      const target = document.getElementById('combo-' + id);
      if (target) target.classList.remove('hidden');
    }}

    function toggleFlamegraph(btn) {{
      const container = btn.nextElementSibling;
      const indicator = btn.querySelector('span:last-child');
      const isOpen = container.dataset.loaded === '1' && container.firstChild;

      if (isOpen) {{
        container.innerHTML = '';
        container.dataset.loaded = '0';
        indicator.textContent = '▶ load';
      }} else {{
        const src = btn.dataset.src;
        container.innerHTML = '<iframe src="' + src + '" class="w-full" style="height:640px;border:none;display:block"></iframe>';
        container.dataset.loaded = '1';
        indicator.textContent = '▼ hide';
      }}
    }}

    // Show first combo on load
    showCombo('{first_id}');
    document.getElementById('combo-select').value = '{first_id}';
  </script>
</body>
</html>"""

    out_path = results_dir / "index.html"
    out_path.write_text(html)
    print(f"Report written to {out_path}")
    print(f"Serve with:  python -m http.server --directory {results_dir} 8080")
    print(f"Then open:   http://localhost:8080")


if __name__ == "__main__":
    build()
