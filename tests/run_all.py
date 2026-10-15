"""Run every tests/test_*.py in its own process; exit non-zero if any file fails."""
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

bad = []
for f in sorted((ROOT / "tests").glob("test_*.py")):
    r = subprocess.run([sys.executable, str(f)], cwd=ROOT, capture_output=True, text=True)
    last = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
    print(f"{f.name}: {last}")
    if r.returncode:
        bad.append(f.name)
        print(r.stdout[-3000:], r.stderr[-3000:], sep="\n")
node = shutil.which("node")
js = sorted(str(p) for p in (ROOT / "tests" / "ext").glob("*.test.cjs"))
if node and js:                                       # the extension's logic (address parser, box text)
    r = subprocess.run([node, "--test", "--test-reporter=tap", *js], cwd=ROOT, capture_output=True, text=True)
    summary = [l for l in r.stdout.splitlines() if l.startswith(("# pass", "# fail"))]
    print(f"extension (node --test): {' '.join(summary) or r.stdout[-300:]}")
    if r.returncode:
        bad.append("extension")
        print(r.stdout[-3000:], r.stderr[-3000:], sep="\n")
print("ALL PASSED" if not bad else f"FAILED: {', '.join(bad)}")
sys.exit(1 if bad else 0)
