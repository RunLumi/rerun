"""Write the minimal M0 status page: no findings and no web app.

usage: python3 scripts/build_status_page.py <output-dir>
"""
import html
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "https://runlumi.app/rerun/"


def sitemap(page):
    """List the page only when it allows indexing, so M1 needs no second edit."""
    listed = '<meta name="robots" content="noindex">' not in page
    entry = (f"<url><loc>{URL}</loc></url>" if listed
             else "<!-- Empty on purpose: the only page is noindex until M1. -->")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entry}</urlset>\n')


def render(guide):
    guide = html.escape(guide)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="robots" content="noindex">
  <link rel="canonical" href="https://runlumi.app/rerun/">
  <meta name="description" content="Development status of Rerun, a tool that checks the numbers in published meta-analyses of randomized trials. No findings published.">
  <title>Rerun — M0 Status (CLI-Only)</title>
  <style>
    body{{font:16px/1.6 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:#f7f7f5;color:#1b2421;max-width:44rem;margin:2rem auto;padding:0 1.25rem}}
    h1{{font-size:1.5rem;margin-bottom:.25rem}}
    .tag{{display:inline-block;font-size:.78rem;padding:.2rem .55rem;background:#fcf2df;color:#7a480e;border:1px solid #e6cba3;border-radius:3px}}
    pre{{background:#fff;border:1px solid #d5ddd5;padding:1rem;overflow-x:auto;border-radius:4px}}
    a{{color:#1e523f}}
    ul{{padding-left:1.2rem}}
  </style>
</head>
<body>
  <span class="tag">⚠ M0: Development — No verified findings</span>
  <h1>Rerun</h1>
  <p>Fail-closed numerical reproducibility auditing for published RCT meta-analyses. Currently CLI-only; no real-paper benchmark completed and no findings published.</p>
  <pre>{guide}</pre>
  <ul>
    <li><a href="https://github.com/RunLumi/rerun">GitHub Repository</a></li>
    <li><a href="https://github.com/RunLumi/rerun/blob/main/docs/METHODOLOGY.md">Methodology</a></li>
    <li><a href="https://github.com/RunLumi/rerun/blob/main/docs/CLI_UX.md">CLI UX Guide</a></li>
    <li><a href="https://github.com/RunLumi/rerun/blob/main/DESIGN.md">Design System</a></li>
    <li><a href="https://github.com/RunLumi/rerun/blob/main/SECURITY.md">Security &amp; Privacy Boundary</a></li>
  </ul>
</body>
</html>
"""


def main(output):
    guide = subprocess.run(
        [sys.executable, "-m", "rerun", "guide", "--format", "compact"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout.rstrip("\n")
    output.mkdir(parents=True, exist_ok=True)
    page = render(guide)
    (output / "index.html").write_text(page, encoding="utf-8")
    (output / "sitemap.xml").write_text(sitemap(page), encoding="utf-8")
    for key in (ROOT / "site").glob("*.txt"):
        shutil.copy(key, output / key.name)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
