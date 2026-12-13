import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

EVIDENCE_DIR = Path(__file__).parent
REPO_ROOT = EVIDENCE_DIR.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tests.guides.test_find_by_author_committer import git, run_guide_check


def main():
    # 1. Execute the focused unittest suite via subprocess with check=True
    unittest_run = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "tests/guides/test_find_by_author_committer.py"],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=True,
    )

    # 2. Run the integration scenario twice in separate temporary directories
    first = run_guide_check(omit_filter=False)
    second = run_guide_check(omit_filter=False)
    assert not Path(first["temp_dir"]).exists()
    assert not Path(second["temp_dir"]).exists()

    assert len(first["author_matches"]) == len(second["author_matches"]) == 3
    assert len(first["committer_student_matches"]) == len(second["committer_student_matches"]) == 2
    assert len(first["committer_reviewer_matches"]) == len(second["committer_reviewer_matches"]) == 1

    # 3. Verify deliberate omission of --committer= fails cleanly
    omission_failed = False
    try:
        run_guide_check(omit_filter=True)
    except AssertionError:
        omission_failed = True
    assert omission_failed, "Expected AssertionError when omitting decisive filter"

    # 4. Verify child failure propagation
    child_failed = False
    try:
        git(REPO_ROOT, "rev-parse", "--verify", "refs/heads/nonexistent-r12-t008-ref")
    except subprocess.CalledProcessError as exc:
        child_failed = exc.returncode != 0
    assert child_failed, "Expected non-zero child process failure to propagate"

    inputs = """Input history:
Author on A, B, C: Course Student <student@example.invalid>
Committer on A, B: Course Student <student@example.invalid>
Committer on C: Reviewer Bot <reviewer@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n"

Checks executed:
- python3 -m unittest tests/guides/test_find_by_author_committer.py
- run_guide_check(omit_filter=False) x2 (separate temporary directories)
- run_guide_check(omit_filter=True) negative assertion (filter deliberately omitted)
- child subprocess failure propagation + temporary directory cleanup checks
"""

    expected = """Expected:
- git log --author="Course Student" and --author="student@example.invalid" match [C, B, A]
- git log --committer="Course Student" matches [B, A]
- git log --committer="Reviewer Bot" matches [C] on main and [] on topic
- git log --author="Reviewer Bot" matches []
- Temporary directories are removed after every run
- Deliberate omission of --committer= fails with AssertionError and child failures propagate non-zero
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "author_matches",
        "committer_student_matches",
        "committer_reviewer_matches",
    )
    actual = (
        "Unittest output:\n"
        + unittest_run.stderr.strip()
        + "\n\nFirst run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\nTemp dir cleaned: "
        + str(not Path(first["temp_dir"]).exists())
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nTemp dir cleaned: "
        + str(not Path(second["temp_dir"]).exists())
        + f"\n\nDeliberate filter omission raised AssertionError: {omission_failed}"
        + f"\nChild command failure propagated: {child_failed}\n"
    )

    versions = (
        "Git: "
        + subprocess.run(["git", "--version"], capture_output=True, text=True, check=True).stdout
        + "Python: "
        + subprocess.run(
            [sys.executable, "--version"], capture_output=True, text=True, check=True
        ).stdout
    )

    (EVIDENCE_DIR / "inputs.txt").write_text(inputs)
    (EVIDENCE_DIR / "expected.txt").write_text(expected)
    (EVIDENCE_DIR / "actual.txt").write_text(actual)
    (EVIDENCE_DIR / "versions.txt").write_text(versions)

    print("PASS: R12-T008 executable guide tests and negative checks succeeded.")
    print("Evidence saved in work/R12-T008/")


if __name__ == "__main__":
    main()
