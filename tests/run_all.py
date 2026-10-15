"""Run every tests/test_*.py in its own process; exit non-zero if any file fails."""
import pathlib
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
print("ALL PASSED" if not bad else f"FAILED: {', '.join(bad)}")
sys.exit(1 if bad else 0)
