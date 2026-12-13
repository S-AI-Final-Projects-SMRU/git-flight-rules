import os
import subprocess
import sys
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


def test_recovery():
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

        # Commits A, B (branch topic at B), and C
        create_commit(repo, "A: create notes.txt", {"notes.txt": "alpha\n"}, env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        create_commit(repo, "B: append beta to notes.txt", {"notes.txt": "alpha\nbeta\n"}, env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        create_commit(repo, "C: add todo.txt", {"todo.txt": "one\n"}, env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        before_head = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        before_tree = git(repo, "rev-parse", "HEAD^{tree}", env=env).stdout.strip()

        # Simulate accidental mistake with `git rebase -i HEAD~2` (PowerShell sq 2)
        seq_editor = (
            f"{sys.executable} -c "
            "\"import sys; p=sys.argv[1]; "
            "lines=open(p).read().splitlines(); "
            "out=[l.replace('pick ', 'drop ', 1) if 'B: append beta' in l else l for l in lines]; "
            "open(p, 'w').write('\\n'.join(out) + '\\n')\""
        )
        rebase_env = env.copy()
        rebase_env["GIT_SEQUENCE_EDITOR"] = seq_editor
        git(repo, "rebase", "-i", "HEAD~2", env=rebase_env)

        mistake_head = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        mistake_tree = git(repo, "rev-parse", "HEAD^{tree}", env=env).stdout.strip()
        orig_head = git(repo, "rev-parse", "ORIG_HEAD", env=env).stdout.strip()

        assert mistake_head != before_head
        assert mistake_tree != before_tree
        assert (repo / "notes.txt").read_text() == "alpha\n"
        assert orig_head == before_head

        mistake_subjects = git(
            repo, "log", "--format=%s", "main", env=env
        ).stdout.strip().splitlines()
        assert mistake_subjects == ["C: add todo.txt", "A: create notes.txt"]

        # Recover using documented ORIG_HEAD mechanism
        git(repo, "reset", "--hard", "ORIG_HEAD", env=env)

        recovered_head = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        recovered_tree = git(repo, "rev-parse", "HEAD^{tree}", env=env).stdout.strip()
        recovered_subjects = git(
            repo, "log", "--format=%s", "main", env=env
        ).stdout.strip().splitlines()

        assert recovered_head == before_head
        assert recovered_tree == before_tree
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\n"
        assert (repo / "todo.txt").read_text() == "one\n"
        assert recovered_subjects == [
            "C: add todo.txt",
            "B: append beta to notes.txt",
            "A: create notes.txt",
        ]
        assert git(repo, "rev-parse", "topic", env=env).stdout.strip() == commit_b
        assert git(repo, "status", "--porcelain", env=env).stdout == ""
        git(repo, "diff", "--cached", "--quiet", env=env)

        recovered_status = git(repo, "status", env=env).stdout.strip()
        recovered_log = git(repo, "log", "--oneline", "--decorate", env=env).stdout.strip()

        # Verify documented limits of `git reset --hard ORIG_HEAD`:
        # 1) A second reset overwrites ORIG_HEAD (no longer equals commit_b).
        # 2) Tracked uncommitted edits are discarded by --hard (gone from status),
        #    while untracked files are left untouched by `git reset --hard`.
        (repo / "notes.txt").write_text("alpha\nbeta\nuncommitted\n")
        untracked = repo / "untracked.txt"
        untracked.write_text("keep-me\n")
        before_reset_status = git(repo, "status", "--porcelain", env=env).stdout.splitlines()
        assert before_reset_status == [" M notes.txt", "?? untracked.txt"]

        git(repo, "reset", "--hard", "HEAD^", env=env)
        after_reset_status = git(repo, "status", "--porcelain", env=env).stdout.splitlines()
        assert after_reset_status == ["?? untracked.txt"]
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\n"
        assert untracked.read_text() == "keep-me\n"
        untracked.unlink()

        second_orig_head = git(repo, "rev-parse", "ORIG_HEAD", env=env).stdout.strip()
        assert second_orig_head == commit_c
        # Restore back to commit_c cleanly
        git(repo, "reset", "--hard", commit_c, env=env)
        assert git(repo, "rev-parse", "ORIG_HEAD", env=env).stdout.strip() == commit_b
        assert git(repo, "status", "--porcelain", env=env).stdout == ""

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "before_tree": before_tree,
            "mistake_head": mistake_head,
            "mistake_tree": mistake_tree,
            "recovered_head": recovered_head,
            "recovered_tree": recovered_tree,
            "recovered_subjects": recovered_subjects,
            "status": recovered_status,
            "log": recovered_log,
        }


def verify_readme_anchor():
    readme_text = (EVIDENCE_DIR.parent.parent / "README.md").read_text()
    assert "[I want to undo rebase/merge](#undo-rebase)" in readme_text
    assert '<a name="undo-rebase"></a>\n### I want to undo rebase/merge' in readme_text
    assert "POSIX `sh`" in readme_text
    assert "leaves **untracked** files alone" in readme_text


def main():
    verify_readme_anchor()
    first = test_recovery()
    second = test_recovery()

    assert first["before_tree"] == second["before_tree"] == first["recovered_tree"] == second["recovered_tree"]
    assert first["mistake_tree"] == second["mistake_tree"]
    assert first["recovered_subjects"] == second["recovered_subjects"]
    assert first["status"] == second["status"]

    inputs = """Input history:
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n"
Operation & mistake: git rebase -i HEAD~2 (from PowerShell Squash-Commits git rebase -i HEAD~$1) accidentally dropping commit B
Recovery: git reset --hard ORIG_HEAD
"""

    expected = """Expected:
- Mistaken rebase changes HEAD and HEAD^{tree}, dropping B from main and reverting notes.txt to "alpha\\n"
- ORIG_HEAD points to pre-rebase commit C
- git reset --hard ORIG_HEAD restores HEAD == C, HEAD^{tree} == saved before_tree, notes.txt == "alpha\\nbeta\\n", todo.txt == "one\\n", and clean status
- Limits verified: --hard discards tracked uncommitted edits (confirmed via git status --porcelain) while leaving untracked files untouched, and subsequent resets overwrite ORIG_HEAD
- Verified #undo-rebase anchor resolves to ### I want to undo rebase/merge in README.md
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "before_tree",
        "mistake_head",
        "mistake_tree",
        "recovered_head",
        "recovered_tree",
        "recovered_subjects",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\n\nRecovered status:\n"
        + first["status"]
        + "\n\nRecovered log:\n"
        + first["log"]
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll recovery assertions passed across both independent runs.\n"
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

    print("PASS: R12-T003 recovery checks succeeded across two independent runs.")
    print("Evidence saved in work/R12-T003/")


if __name__ == "__main__":
    main()
