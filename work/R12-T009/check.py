import os
import subprocess
import tempfile
from pathlib import Path

EVIDENCE_DIR = Path(__file__).parent


def run(command, cwd, env=None, stdin_text=None, check=True):
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        input=stdin_text,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"Command {' '.join(command)} failed ({result.returncode}): {result.stderr}"
        )
    return result


def git(repo, *args, env=None, stdin_text=None, check=True):
    return run(["git", *args], repo, env=env, stdin_text=stdin_text, check=check)


def create_commit(repo, message, files, env):
    for filename, content in files.items():
        (repo / filename).write_text(content)
    git(repo, "add", *files.keys(), env=env)
    git(repo, "commit", "-m", message, env=env)


def test_prerequisites_and_checkout_patch():
    global_gitconfig = Path.home() / ".gitconfig"
    before_global_bytes = global_gitconfig.read_bytes() if global_gitconfig.exists() else None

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

        # Prerequisite 1 & 4: non-bare Git repo with repo-local config only
        git(repo, "init", "-b", "main", env=env)
        git(repo, "config", "--local", "user.name", "Course Student", env=env)
        git(repo, "config", "--local", "user.email", "student@example.invalid", env=env)
        git(repo, "config", "--local", "interactive.singleKey", "false", env=env)

        assert git(repo, "rev-parse", "--is-inside-work-tree", env=env).stdout.strip() == "true"
        assert git(repo, "rev-parse", "--is-bare-repository", env=env).stdout.strip() == "false"
        assert git(repo, "config", "--local", "user.name", env=env).stdout.strip() == "Course Student"
        assert git(repo, "config", "--local", "interactive.singleKey", env=env).stdout.strip() == "false"

        # Fixture commits A, B (topic at B), and C
        create_commit(repo, "A: create notes.txt", {"notes.txt": "alpha\n"}, env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        create_commit(repo, "B: append beta to notes.txt", {"notes.txt": "alpha\nbeta\n"}, env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        create_commit(repo, "C: add todo.txt", {"todo.txt": "one\n"}, env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        # Prerequisite 2: confirm current branch is main
        assert git(repo, "symbolic-ref", "HEAD", env=env).stdout.strip() == "refs/heads/main"

        # Prerequisite 1 (negative/clean-tree check): untracked file alone gives No changes.
        scratch = repo / "scratch.txt"
        scratch.write_text("untracked\n")
        clean_out = git(repo, "checkout", "-p", env=env).stdout.strip()
        assert clean_out == "No changes."
        scratch.unlink()

        # Prerequisite 3: staged edit + unstaged edits to discard selectively
        (repo / "todo.txt").write_text("one\nstaged-line\n")
        git(repo, "add", "todo.txt", env=env)
        (repo / "todo.txt").write_text("one\nstaged-line\nunstaged-drop\n")
        (repo / "notes.txt").write_text("alpha\nbeta\nunstaged-keep\n")

        before_status = git(repo, "status", "--short", env=env).stdout
        assert before_status.splitlines() == [" M notes.txt", "MM todo.txt"]

        # Keep notes.txt hunk (n), discard todo.txt unstaged hunk (y)
        patch_result = git(repo, "checkout", "-p", env=env, stdin_text="n\ny\n")
        assert "(1/1) Discard this hunk from worktree" in patch_result.stdout

        after_status = git(repo, "status", "--short", env=env).stdout
        assert after_status.splitlines() == [" M notes.txt", "M  todo.txt"]
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\nunstaged-keep\n"
        assert (repo / "todo.txt").read_text() == "one\nstaged-line\n"
        assert "+staged-line" in git(repo, "diff", "--cached", env=env).stdout
        assert git(repo, "rev-parse", "main", env=env).stdout.strip() == commit_c
        assert git(repo, "rev-parse", "topic", env=env).stdout.strip() == commit_b

        after_global_bytes = global_gitconfig.read_bytes() if global_gitconfig.exists() else None
        assert before_global_bytes == after_global_bytes, "~/.gitconfig was unexpectedly modified!"

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "clean_output": clean_out,
            "before_status": before_status.strip(),
            "after_status": after_status.strip(),
            "notes_after": (repo / "notes.txt").read_text().strip(),
            "todo_after": (repo / "todo.txt").read_text().strip(),
            "global_untouched": before_global_bytes == after_global_bytes,
        }


def main():
    first = test_prerequisites_and_checkout_patch()
    second = test_prerequisites_and_checkout_patch()

    assert first["clean_output"] == second["clean_output"] == "No changes."
    assert first["before_status"] == second["before_status"]
    assert first["after_status"] == second["after_status"]
    assert first["notes_after"] == second["notes_after"]
    assert first["todo_after"] == second["todo_after"]
    assert first["global_untouched"] and second["global_untouched"]

    inputs = """Input history & prerequisites:
Author: Course Student <student@example.invalid> (local config only; GIT_CONFIG_GLOBAL=/dev/null)
Repo config: user.name, user.email, interactive.singleKey=false stored locally (--local)
Branch: checked out on main (topic at B)
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (topic branch created at B)
C: add todo.txt with "one\\n"

Precondition cases:
1. Clean tracked worktree with untracked scratch.txt -> `git checkout -p`
2. Staged "+staged-line" in todo.txt + unstaged "+unstaged-drop" in todo.txt + unstaged "+unstaged-keep" in notes.txt -> `printf 'n\\ny\\n' | git checkout -p`
"""

    expected = """Expected:
- Clean tracked tree outputs "No changes."
- Before `git checkout -p`: ` M notes.txt` and `MM todo.txt`
- After `n\\ny\\n`: ` M notes.txt` (keeps "unstaged-keep"), `M  todo.txt` (discards "unstaged-drop", preserves staged "staged-line")
- main remains at C, topic remains at B, and ~/.gitconfig remains untouched
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "clean_output",
        "before_status",
        "after_status",
        "global_untouched",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\nnotes.txt after:\n"
        + first["notes_after"]
        + "\ntodo.txt after:\n"
        + first["todo_after"]
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll prerequisite and selective discard assertions passed across both runs.\n"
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

    print("PASS: R12-T009 prerequisite and git checkout -p checks succeeded across two runs.")
    print("Evidence saved in work/R12-T009/")


if __name__ == "__main__":
    main()
