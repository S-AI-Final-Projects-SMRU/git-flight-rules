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


def test_branch_and_remote_behavior():
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary)
        remote = base / "remote.git"
        repo = base / "repo"
        repo.mkdir()

        env = os.environ.copy()
        env.update({
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Course Student",
            "GIT_AUTHOR_EMAIL": "student@example.invalid",
            "GIT_COMMITTER_NAME": "Course Student",
            "GIT_COMMITTER_EMAIL": "student@example.invalid",
        })

        git(base, "init", "--bare", str(remote), env=env)
        git(repo, "init", "-b", "main", env=env)
        git(repo, "config", "user.name", "Course Student", env=env)
        git(repo, "config", "user.email", "student@example.invalid", env=env)

        # Commits A, B (with branch topic at B), and C
        create_commit(repo, "A: create notes.txt", {"notes.txt": "alpha\n"}, env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        create_commit(repo, "B: append beta to notes.txt", {"notes.txt": "alpha\nbeta\n"}, env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        create_commit(repo, "C: add todo.txt", {"todo.txt": "one\n"}, env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        # Publish both branches to temporary local bare remote via file:// URL
        git(repo, "remote", "add", "origin", f"file://{remote}", env=env)
        git(repo, "push", "-u", "origin", "main", env=env)
        git(repo, "push", "-u", "origin", "topic", env=env)
        git(repo, "checkout", "topic", env=env)

        # Verify guide's literal HEAD~4 fails when topic only has 2 commits (A <- B)
        head4 = git(repo, "rebase", "-i", "HEAD~4", env=env, check=False)
        assert head4.returncode != 0
        assert "HEAD~4" in head4.stderr

        # Edit commit A on topic using interactive rebase + commit --amend + rebase --continue
        seq_editor = (
            f"{sys.executable} -c "
            "\"import sys; p=sys.argv[1]; "
            "lines=open(p).read().splitlines(); "
            "out=[l.replace('pick ', 'edit ', 1) if 'A: create notes.txt' in l else l for l in lines]; "
            "open(p, 'w').write('\\n'.join(out) + '\\n')\""
        )
        rebase_env = env.copy()
        rebase_env["GIT_SEQUENCE_EDITOR"] = seq_editor
        git(repo, "rebase", "-i", "--root", env=rebase_env)

        (repo / "extra.txt").write_text("missed-in-A\n")
        git(repo, "add", "extra.txt", env=env)
        git(repo, "commit", "--amend", "--no-edit", env=env)
        git(repo, "rebase", "--continue", env=env)

        new_topic = git(repo, "rev-parse", "refs/heads/topic", env=env).stdout.strip()
        new_a = git(repo, "rev-parse", f"{new_topic}^", env=env).stdout.strip()
        main_ref = git(repo, "rev-parse", "refs/heads/main", env=env).stdout.strip()
        tracking_topic = git(repo, "rev-parse", "refs/remotes/origin/topic", env=env).stdout.strip()
        tracking_main = git(repo, "rev-parse", "refs/remotes/origin/main", env=env).stdout.strip()
        remote_topic = git(repo, "ls-remote", "origin", "refs/heads/topic", env=env).stdout.split()[0]
        remote_main = git(repo, "ls-remote", "origin", "refs/heads/main", env=env).stdout.split()[0]

        # 1. Intended ref (refs/heads/topic) changed and contains amended A' + replayed B'
        assert new_topic != commit_b
        assert new_a != commit_a
        assert (repo / "extra.txt").read_text() == "missed-in-A\n"
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\n"
        assert git(repo, "show", f"{new_a}:extra.txt", env=env).stdout == "missed-in-A\n"

        # 2. Unrelated local default branch (refs/heads/main) stayed fixed at C -> B -> A
        assert main_ref == commit_c
        assert git(repo, "rev-parse", "main^", env=env).stdout.strip() == commit_b
        assert git(repo, "rev-parse", "main^^", env=env).stdout.strip() == commit_a
        assert git(repo, "cat-file", "-e", "main:extra.txt", env=env, check=False).returncode != 0

        # 3. Remote & remote-tracking refs stayed fixed at pre-rebase B and C
        assert tracking_topic == commit_b
        assert remote_topic == commit_b
        assert tracking_main == commit_c
        assert remote_main == commit_c

        # 4. Working tree & index are clean, and status shows topic diverged from origin/topic
        assert git(repo, "status", "--porcelain", env=env).stdout == ""
        git(repo, "diff", "--cached", "--quiet", env=env)
        status_output = git(repo, "status", env=env).stdout.strip()
        assert "On branch topic" in status_output
        assert "Your branch and 'origin/topic' have diverged" in status_output
        assert "have 2 and 2 different commits each" in status_output

        show_ref = git(repo, "show-ref", env=env).stdout.strip()
        log_all = git(
            repo, "log", "--oneline", "--graph", "--decorate", "--all", env=env
        ).stdout.strip()

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "new_a": new_a,
            "new_topic": new_topic,
            "main_ref": main_ref,
            "remote_topic": remote_topic,
            "remote_main": remote_main,
            "status_output": status_output,
            "show_ref": show_ref,
            "log_all": log_all,
        }


def main():
    first = test_branch_and_remote_behavior()
    second = test_branch_and_remote_behavior()

    assert first["main_ref"] == first["commit_c"] == first["remote_main"]
    assert second["main_ref"] == second["commit_c"] == second["remote_main"]
    assert first["remote_topic"] == first["commit_b"]
    assert second["remote_topic"] == second["commit_b"]
    assert first["new_topic"] != first["commit_b"]
    assert second["new_topic"] != second["commit_b"]

    inputs = """Input history:
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n" on main
Remote: local bare repo (file://) with origin/main and origin/topic pushed before switching to topic
Operations:
- Check git rebase -i HEAD~4 failure on 2-commit topic
- git rebase -i --root (edit A) -> git commit --amend (add extra.txt) -> git rebase --continue
"""

    expected = """Expected:
- git rebase -i HEAD~4 fails on 2-commit topic (fatal: invalid upstream 'HEAD~4')
- refs/heads/topic is rewritten (new_topic != commit_b, new_a != commit_a, extra.txt present)
- refs/heads/main remains fixed at commit C -> B -> A without extra.txt
- refs/remotes/origin/topic remains at commit B and refs/remotes/origin/main remains at commit C
- git status reports topic and origin/topic diverged (2 and 2 commits) with clean working tree and index
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "new_a",
        "new_topic",
        "main_ref",
        "remote_topic",
        "remote_main",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\n\nshow-ref:\n"
        + first["show_ref"]
        + "\n\nstatus:\n"
        + first["status_output"]
        + "\n\nlog --all:\n"
        + first["log_all"]
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll branch and remote semantics assertions passed across both runs.\n"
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

    print("PASS: R12-T004 branch and remote behavior checks succeeded across two independent runs.")
    print("Evidence saved in work/R12-T004/")


if __name__ == "__main__":
    main()
