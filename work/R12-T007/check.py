import os
import subprocess
import tempfile
from pathlib import Path

EVIDENCE_DIR = Path(__file__).parent


def run(command, cwd, env=None, check=True):
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"Command {' '.join(command)} failed ({result.returncode}): {result.stderr}"
        )
    return result


def git(repo, *args, env=None, check=True):
    return run(["git", *args], repo, env=env, check=check)


def create_commit(repo, message, files, env):
    for filename, content in files.items():
        (repo / filename).write_text(content)
    git(repo, "add", *files.keys(), env=env)
    git(repo, "commit", "-m", message, env=env)


def test_stash_failure_and_fix():
    with tempfile.TemporaryDirectory() as temporary:
        repo = Path(temporary) / "repo"
        repo.mkdir()

        env = os.environ.copy()
        env.update({
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Course Student",
            "GIT_AUTHOR_EMAIL": "student@example.invalid",
            "GIT_COMMITTER_NAME": "Course Student",
            "GIT_COMMITTER_EMAIL": "student@example.invalid",
        })

        git(repo, "init", "-b", "main", env=env)
        git(repo, "config", "user.name", "Course Student", env=env)
        git(repo, "config", "user.email", "student@example.invalid", env=env)

        create_commit(repo, "A: create notes.txt", {"notes.txt": "alpha\n"}, env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        create_commit(repo, "B: append beta to notes.txt", {"notes.txt": "alpha\nbeta\n"}, env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        create_commit(repo, "C: add todo.txt", {"todo.txt": "one\n"}, env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        # Bad case: clean tracked worktree/index (with only an untracked file)
        scratch = repo / "scratch.txt"
        scratch.write_text("untracked\n")
        empty_create = git(repo, "stash", "create", env=env)
        created_empty = empty_create.stdout.strip()
        assert created_empty == ""

        bad_store = git(
            repo, "stash", "store", "-m", "wip notes", created_empty, env=env, check=False
        )
        assert bad_store.returncode != 0
        assert git(repo, "stash", "list", env=env).stdout == ""
        assert git(repo, "rev-parse", "--verify", "refs/stash", env=env, check=False).returncode != 0

        scratch.unlink()

        # Repaired case: introduce an unstaged edit on tracked notes.txt
        (repo / "notes.txt").write_text("alpha\nbeta\ngamma\n")
        good_create = git(repo, "stash", "create", env=env)
        stash_sha = good_create.stdout.strip()
        assert len(stash_sha) == 40

        git(repo, "stash", "store", "-m", "wip notes", stash_sha, env=env)

        # Verify refs/stash, stash contents, preserved unstaged worktree edit, and fixed branches
        assert git(repo, "rev-parse", "refs/stash", env=env).stdout.strip() == stash_sha
        stash_list = git(repo, "stash", "list", env=env).stdout.strip()
        assert "stash@{0}: wip notes" in stash_list
        assert git(repo, "show", "stash@{0}:notes.txt", env=env).stdout == "alpha\nbeta\ngamma\n"

        # Working tree keeps unstaged edit; index stays clean; main/topic unchanged
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\ngamma\n"
        assert git(repo, "status", "--porcelain", env=env).stdout == " M notes.txt\n"
        git(repo, "diff", "--cached", "--quiet", env=env)
        assert git(repo, "rev-parse", "main", env=env).stdout.strip() == commit_c
        assert git(repo, "rev-parse", "topic", env=env).stdout.strip() == commit_b
        assert git(repo, "rev-parse", "main^^", env=env).stdout.strip() == commit_a

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "bad_returncode": bad_store.returncode,
            "bad_stderr": bad_store.stderr.strip(),
            "stash_sha": stash_sha,
            "stash_list": stash_list,
            "status_porcelain": git(repo, "status", "--porcelain", env=env).stdout.strip(),
        }


def main():
    first = test_stash_failure_and_fix()
    second = test_stash_failure_and_fix()

    assert first["bad_returncode"] != 0
    assert second["bad_returncode"] != 0
    assert first["stash_list"] == second["stash_list"]
    assert first["status_porcelain"] == second["status_porcelain"] == "M notes.txt"

    inputs = """Input history:
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n"

Bad case (violated precondition):
- Clean tracked worktree/index (untracked scratch.txt only)
- CREATED_SHA1=$(git stash create) -> empty string ""
- git stash store -m "wip notes" "$CREATED_SHA1"

Repaired case (smallest correction):
- Append "gamma\\n" to tracked notes.txt (unstaged edit)
- CREATED_SHA1=$(git stash create) -> valid 40-char stash SHA1
- git stash store -m "wip notes" "$CREATED_SHA1"
"""

    expected = """Expected:
- Bad case: git stash store exits non-zero, refs/stash does not exist, git stash list is empty
- Repaired case: git stash store exits 0, refs/stash == CREATED_SHA1, stash@{0}: wip notes contains "alpha\\nbeta\\ngamma\\n", and M notes.txt remains unstaged in working tree
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "bad_returncode",
        "stash_sha",
        "stash_list",
        "status_porcelain",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\nBad-case stderr:\n"
        + first["bad_stderr"]
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll failure-and-recovery assertions passed across both runs.\n"
    )

    versions = (
        "Git: "
        + run(["git", "--version"], EVIDENCE_DIR).stdout
        + "Python: "
        + run(["python3", "--version"], EVIDENCE_DIR).stdout
    )

    (EVIDENCE_DIR / "inputs.txt").write_text(inputs)
    (EVIDENCE_DIR / "expected.txt").write_text(expected)
    (EVIDENCE_DIR / "actual.txt").write_text(actual)
    (EVIDENCE_DIR / "versions.txt").write_text(versions)

    print("PASS: R12-T007 failure and correction checks succeeded across two independent runs.")
    print("Evidence saved in work/R12-T007/")


if __name__ == "__main__":
    main()
