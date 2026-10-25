"""Apply the self-tuner patch to the live repo -- ONLY after the owner's OK (built 24 Oct, not deployed).

    python research\\callouts\\self_tune\\apply_self_tune.py           check only (changes nothing)
    python research\\callouts\\self_tune\\apply_self_tune.py --apply   apply, then run every tests/test_discord_*.py

Refuses unless each file the patch touches is exactly as in commit 704a968 (the Good/OK/Weak commit the patch was made
on), so nothing newer is overwritten. Never commits, pushes, deploys or restarts anything. Next steps: DEPLOY.md."""
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parents[2]
PATCH = HERE / "self_tune.patch"
BASE = "704a968"
TOUCHED = ["discord_bot/app.py", "discord_bot/cards.py", "discord_bot/core.py", "discord_bot/sources.py",
           "discord_bot/texts.py", "tests/test_discord_cards.py"]
NEW = ["discord_bot/tuner.py", "tests/test_discord_tuner.py"]


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)


def main():
    bad = [f for f in TOUCHED if git("diff", "--quiet", BASE, "--", f).returncode != 0]
    bad += [f for f in NEW if (ROOT / f).exists()]
    if bad:
        sys.exit(f"refused: differ from {BASE} (or already exist): {bad}")
    chk = git("apply", "--check", "--whitespace=nowarn", str(PATCH))
    if chk.returncode:
        sys.exit("refused: git apply --check failed:\n" + chk.stderr)
    if "--apply" not in sys.argv:
        print(f"ok: the patch applies cleanly on {BASE}; run again with --apply")
        return
    r = git("apply", "--whitespace=nowarn", str(PATCH))
    if r.returncode:
        sys.exit("git apply failed:\n" + r.stderr)
    print("applied:", ", ".join(TOUCHED + NEW))
    failed = []
    for t in sorted((ROOT / "tests").glob("test_discord_*.py")):
        out = subprocess.run([sys.executable, str(t)], cwd=ROOT, capture_output=True, text=True,
                             env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        last = (out.stdout.strip().splitlines() or ["?"])[-1]
        print(f"  {t.name}: {last}")
        if out.returncode:
            failed.append(t.name)
    if failed:
        sys.exit(f"TESTS FAILED: {failed} -- undo with: git checkout -- {' '.join(TOUCHED)} && del the new files")
    print("all Discord tests pass. Next: DEPLOY.md step 2 (commit).")


if __name__ == "__main__":
    main()
