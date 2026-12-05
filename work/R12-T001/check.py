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
        capture_output=True
    )

    if check and result.returncode != 0:
        raise RuntimeError(result.stderr)

    return result


def git(repo, *args, env=None, check=True):
    return run(["git", *args], repo, env=env, check=check)


def create_commit(repo, message, files, env):
    for filename, content in files.items():
        (repo / filename).write_text(content)

    git(repo, "add", ".", env=env)
    git(repo, "commit", "-m", message, env=env)


def test_removal():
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

        # Commit A
        create_commit(repo, "A: create notes.txt", {
            "notes.txt": "alpha\n"
        }, env)

        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        # Commit B
        create_commit(repo, "B: append beta to notes.txt", {
            "notes.txt": "alpha\nbeta\n"
        }, env)

        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        # Create topic at B
        git(repo, "branch", "topic", commit_b, env=env)

        # Commit C
        create_commit(repo, "C: add todo.txt", {
            "todo.txt": "one\n"
        }, env)

        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        # Create a local bare remote and publish the original history
        remote = Path(temporary) / "remote.git"
        git(repo, "init", "--bare", str(remote), env=env)
        remote_url = f"file://{remote}"

        git(repo, "remote", "add", "origin", remote_url, env=env)
        git(repo, "push", "-u", "origin", "main", env=env)
        git(repo, "push", "origin", "topic", env=env)

        # Remove B from main while checked out on main, preserving later commit C
        git(
            repo,
            "rebase",
            "--onto",
            f"{commit_b}^",
            commit_b,
            env=env
        )

        # Publish rewritten main history
        git(
            repo,
            "push",
            "--force-with-lease",
            "origin",
            "main",
            env=env
        )

        new_main = git(repo, "rev-parse", "main", env=env).stdout.strip()
        topic = git(repo, "rev-parse", "topic", env=env).stdout.strip()

        # Verify main file contents
        notes_text = (repo / "notes.txt").read_text()
        todo_text = (repo / "todo.txt").read_text()
        assert notes_text == "alpha\n", f"unexpected notes.txt: {notes_text!r}"
        assert todo_text == "one\n", f"unexpected todo.txt: {todo_text!r}"

        # Verify topic still points to B locally and on origin
        assert topic == commit_b
        remote_topic = git(
            repo,
            "ls-remote",
            "origin",
            "refs/heads/topic",
            env=env
        ).stdout.split()[0]
        assert remote_topic == commit_b

        # Verify B is not an ancestor of main
        ancestry = git(
            repo,
            "merge-base",
            "--is-ancestor",
            commit_b,
            "main",
            env=env,
            check=False
        )
        assert ancestry.returncode == 1

        # Verify main has exactly [C, A] and rewritten C's parent is A
        main_subjects = git(
            repo, "log", "--format=%s", "main", env=env
        ).stdout.strip().splitlines()
        assert main_subjects == ["C: add todo.txt", "A: create notes.txt"], (
            f"unexpected main history: {main_subjects}"
        )
        assert git(repo, "rev-parse", f"{new_main}^", env=env).stdout.strip() == commit_a

        # Verify remote main matches local main
        remote_main = git(
            repo,
            "ls-remote",
            "origin",
            "refs/heads/main",
            env=env
        ).stdout.split()[0]
        assert remote_main == new_main

        # Verify clean working tree and clean index
        porcelain_status = git(repo, "status", "--porcelain", env=env).stdout
        assert porcelain_status == ""
        git(repo, "diff", "--cached", "--quiet", env=env)
        full_status = git(repo, "status", env=env).stdout
        assert "On branch main" in full_status
        assert "nothing to commit, working tree clean" in full_status

        log = git(
            repo,
            "log",
            "--oneline",
            "--decorate",
            "--graph",
            "--all",
            env=env
        ).stdout

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "new_main": new_main,
            "topic": topic,
            "main_subjects": main_subjects,
            "notes": notes_text,
            "todo": todo_text,
            "remote_main": remote_main,
            "remote_topic": remote_topic,
            "working_tree": "clean",
            "status_output": full_status.strip(),
            "log": log,
        }


def main():
    first = test_removal()
    second = test_removal()

    assert first["notes"] == second["notes"]
    assert first["todo"] == second["todo"]
    assert first["main_subjects"] == second["main_subjects"]
    assert first["working_tree"] == second["working_tree"]
    assert first["topic"] == first["commit_b"]
    assert second["topic"] == second["commit_b"]
    assert first["remote_main"] == first["new_main"]
    assert second["remote_main"] == second["new_main"]

    expected = """Expected:
- main notes.txt = "alpha\\n"
- main todo.txt = "one\\n"
- main commit subjects = ["C: add todo.txt", "A: create notes.txt"]
- topic and origin/topic remain at original commit B
- B is not an ancestor of main
- remote origin/main matches rewritten local main
- working tree and index are clean
- test succeeds identically across two separate temporary directories
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "new_main",
        "topic",
        "main_subjects",
        "remote_main",
        "remote_topic",
        "working_tree",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\n\nGit status:\n"
        + first["status_output"]
        + "\n\nGit log:\n"
        + first["log"]
        + "\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll cross-run invariants matched.\n"
    )

    inputs = """Input history:
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (topic branch created at B)
C: add todo.txt with "one\\n"
Operations:
- git rebase --onto "$BAD_COMMIT^" "$BAD_COMMIT"
- git push --force-with-lease origin main
Remote: temporary local bare repository via file:// URL
"""

    versions = (
        "Git: "
        + subprocess.run(
            ["git", "--version"], capture_output=True, text=True, check=True
        ).stdout
        + "Python: "
        + subprocess.run(
            ["python3", "--version"], capture_output=True, text=True, check=True
        ).stdout
    )

    (EVIDENCE_DIR / "inputs.txt").write_text(inputs)
    (EVIDENCE_DIR / "expected.txt").write_text(expected)
    (EVIDENCE_DIR / "actual.txt").write_text(actual)
    (EVIDENCE_DIR / "versions.txt").write_text(versions)

    print("PASS: both independent Git repository tests succeeded.")
    print("PASS: all assertions passed.")
    print("Evidence saved in work/R12-T001/")


if __name__ == "__main__":
    main()


