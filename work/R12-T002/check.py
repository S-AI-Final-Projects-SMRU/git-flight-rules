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


def assert_repo_baseline(repo, commit_a, commit_b, commit_c, stage_before, env):
    assert git(repo, "symbolic-ref", "HEAD", env=env).stdout.strip() == "refs/heads/topic"
    assert git(repo, "rev-parse", "HEAD", env=env).stdout.strip() == commit_b
    assert git(repo, "rev-parse", "topic", env=env).stdout.strip() == commit_b
    assert git(repo, "rev-parse", "main", env=env).stdout.strip() == commit_c
    assert git(repo, "rev-parse", "topic^", env=env).stdout.strip() == commit_a
    assert git(repo, "rev-parse", "main^", env=env).stdout.strip() == commit_b
    assert git(repo, "ls-files", "--stage", env=env).stdout == stage_before
    assert git(repo, "status", "--porcelain", env=env).stdout == ""
    git(repo, "diff", "--cached", "--quiet", env=env)
    assert (repo / "notes.txt").read_text() == "alpha\nbeta\n"
    assert not (repo / "todo.txt").exists()


def test_state_transition():
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary)
        repo = base / "repo"
        remote = base / "remote.git"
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

        # Publish only main to the bare file:// remote, then switch to topic
        git(repo, "remote", "add", "origin", f"file://{remote}", env=env)
        git(repo, "push", "-u", "origin", "main", env=env)
        git(repo, "checkout", "topic", env=env)

        stage_before = git(repo, "ls-files", "--stage", env=env).stdout
        assert_repo_baseline(repo, commit_a, commit_b, commit_c, stage_before, env)

        # Verify BEFORE state: origin/topic does not exist and topic has no upstream
        before_remote = git(repo, "ls-remote", "origin", "refs/heads/topic", env=env).stdout.strip()
        assert before_remote == ""
        before_tracking = git(repo, "rev-parse", "refs/remotes/origin/topic", env=env, check=False)
        assert before_tracking.returncode != 0
        before_upstream = git(repo, "rev-parse", "--abbrev-ref", "topic@{u}", env=env, check=False)
        assert before_upstream.returncode != 0
        before_status = git(repo, "status", env=env).stdout.strip()

        # Transition 1: git push origin HEAD (creates remote branch, no upstream tracking)
        git(repo, "push", "origin", "HEAD", env=env)
        assert_repo_baseline(repo, commit_a, commit_b, commit_c, stage_before, env)

        remote_topic_1 = git(repo, "ls-remote", "origin", "refs/heads/topic", env=env).stdout.split()[0]
        assert remote_topic_1 == commit_b
        assert git(repo, "rev-parse", "refs/remotes/origin/topic", env=env).stdout.strip() == commit_b
        upstream_after_push_head = git(
            repo, "rev-parse", "--abbrev-ref", "topic@{u}", env=env, check=False
        )
        assert upstream_after_push_head.returncode != 0

        # Plain git push must still fail before -u configures upstream
        bare_push_before_u = git(repo, "push", env=env, check=False)
        assert bare_push_before_u.returncode != 0

        # Transition 2: git push -u origin HEAD (sets upstream tracking to origin/topic)
        git(repo, "push", "-u", "origin", "HEAD", env=env)
        assert_repo_baseline(repo, commit_a, commit_b, commit_c, stage_before, env)

        upstream_after_u = git(repo, "rev-parse", "--abbrev-ref", "topic@{u}", env=env).stdout.strip()
        assert upstream_after_u == "origin/topic"
        branches_vv = git(repo, "branch", "-vv", env=env).stdout
        assert "[origin/topic]" in branches_vv

        # Transition 3: git push (uses configured upstream without arguments)
        git(repo, "push", env=env)
        assert_repo_baseline(repo, commit_a, commit_b, commit_c, stage_before, env)

        remote_topic_final = git(repo, "ls-remote", "origin", "refs/heads/topic", env=env).stdout.split()[0]
        remote_main_final = git(repo, "ls-remote", "origin", "refs/heads/main", env=env).stdout.split()[0]
        assert remote_topic_final == commit_b
        assert remote_main_final == commit_c

        after_status = git(repo, "status", env=env).stdout.strip()
        assert "On branch topic" in after_status
        assert "Your branch is up to date with 'origin/topic'." in after_status
        assert "nothing to commit, working tree clean" in after_status

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "remote_topic": remote_topic_final,
            "remote_main": remote_main_final,
            "upstream": upstream_after_u,
            "stage": stage_before.strip(),
            "before_status": before_status,
            "after_status": after_status,
            "branches_vv": branches_vv.strip(),
        }


def main():
    first = test_state_transition()
    second = test_state_transition()

    assert first["upstream"] == second["upstream"] == "origin/topic"
    assert first["stage"] == second["stage"]
    assert first["before_status"] == second["before_status"]
    assert first["after_status"] == second["after_status"]

    inputs = """Input history:
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n" on main
Initial remote state: only main pushed to temporary bare remote (file://); checked out on topic
Operations:
1. git push origin HEAD
2. git push -u origin HEAD
3. git push
"""

    expected = """Expected:
- Before: HEAD -> refs/heads/topic (B), no origin/topic, no upstream tracking
- After git push origin HEAD: origin/topic created at B; upstream still unset; HEAD, ancestry, index, working tree unchanged
- After git push -u origin HEAD: topic tracks origin/topic; HEAD, ancestry, index, working tree unchanged
- After git push: succeeds using upstream origin/topic; all refs, ancestry, index, and working tree unchanged
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "remote_topic",
        "remote_main",
        "upstream",
        "stage",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\n\nBefore status:\n"
        + first["before_status"]
        + "\n\nAfter branch -vv:\n"
        + first["branches_vv"]
        + "\n\nAfter status:\n"
        + first["after_status"]
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll assertions passed across both independent runs.\n"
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

    print("PASS: R12-T002 state transition checks succeeded across two independent runs.")
    print("Evidence saved in work/R12-T002/")


if __name__ == "__main__":
    main()
