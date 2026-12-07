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


def setup_equivalent_fixture(base, env):
    remote = base / "remote.git"
    repo = base / "repo"
    repo.mkdir()

    git(base, "init", "--bare", str(remote), env=env)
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

    git(repo, "remote", "add", "origin", f"file://{remote}", env=env)
    git(repo, "push", "-u", "origin", "main", env=env)
    git(repo, "push", "-u", "origin", "topic", env=env)

    before_tree = git(repo, "rev-parse", "HEAD^{tree}", env=env).stdout.strip()
    return repo, commit_a, commit_b, commit_c, before_tree


def run_workflow_edit_in_place(env):
    with tempfile.TemporaryDirectory() as temporary:
        repo, commit_a, commit_b, commit_c, before_tree = setup_equivalent_fixture(
            Path(temporary), env
        )

        # Workflow 1: redact file in place and amend
        (repo / "todo.txt").write_text("redacted\n")
        git(repo, "add", "todo.txt", env=env)
        git(repo, "commit", "--amend", "--no-edit", env=env)
        git(repo, "push", "--force-with-lease", "origin", "main", env=env)

        new_main = git(repo, "rev-parse", "main", env=env).stdout.strip()
        remote_main = git(repo, "ls-remote", "origin", "refs/heads/main", env=env).stdout.split()[0]
        remote_topic = git(repo, "ls-remote", "origin", "refs/heads/topic", env=env).stdout.split()[0]

        assert new_main != commit_c
        assert git(repo, "rev-parse", "main^", env=env).stdout.strip() == commit_b
        assert git(repo, "merge-base", "--is-ancestor", commit_c, "main", env=env, check=False).returncode == 1
        assert git(repo, "rev-parse", "topic", env=env).stdout.strip() == commit_b
        assert remote_main == new_main
        assert remote_topic == commit_b

        tree_files = git(repo, "ls-tree", "--name-only", "HEAD", env=env).stdout.strip().splitlines()
        index_files = git(repo, "ls-files", env=env).stdout.strip().splitlines()
        assert tree_files == ["notes.txt", "todo.txt"]
        assert index_files == ["notes.txt", "todo.txt"]
        assert git(repo, "show", "HEAD:todo.txt", env=env).stdout == "redacted\n"
        assert (repo / "todo.txt").read_text() == "redacted\n"
        assert git(repo, "status", "--porcelain", env=env).stdout == ""
        git(repo, "diff", "--cached", "--quiet", env=env)

        return {
            "before_tree": before_tree,
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "new_main": new_main,
            "tree_files": tree_files,
            "index_files": index_files,
            "worktree_todo": (repo / "todo.txt").read_text().strip(),
            "status": git(repo, "status", env=env).stdout.strip(),
        }


def run_workflow_rm_cached(env):
    with tempfile.TemporaryDirectory() as temporary:
        repo, commit_a, commit_b, commit_c, before_tree = setup_equivalent_fixture(
            Path(temporary), env
        )

        # Workflow 2: untrack sensitive file via `git rm --cached` + `.gitignore` and amend
        git(repo, "rm", "--cached", "todo.txt", env=env)
        (repo / ".gitignore").write_text("todo.txt\n")
        git(repo, "add", ".gitignore", env=env)
        git(repo, "commit", "--amend", "--no-edit", env=env)
        git(repo, "push", "--force-with-lease", "origin", "main", env=env)

        new_main = git(repo, "rev-parse", "main", env=env).stdout.strip()
        remote_main = git(repo, "ls-remote", "origin", "refs/heads/main", env=env).stdout.split()[0]
        remote_topic = git(repo, "ls-remote", "origin", "refs/heads/topic", env=env).stdout.split()[0]

        assert new_main != commit_c
        assert git(repo, "rev-parse", "main^", env=env).stdout.strip() == commit_b
        assert git(repo, "merge-base", "--is-ancestor", commit_c, "main", env=env, check=False).returncode == 1
        assert git(repo, "rev-parse", "topic", env=env).stdout.strip() == commit_b
        assert remote_main == new_main
        assert remote_topic == commit_b

        tree_files = git(repo, "ls-tree", "--name-only", "HEAD", env=env).stdout.strip().splitlines()
        index_files = git(repo, "ls-files", env=env).stdout.strip().splitlines()
        assert tree_files == [".gitignore", "notes.txt"]
        assert index_files == [".gitignore", "notes.txt"]
        assert git(repo, "cat-file", "-e", "HEAD:todo.txt", env=env, check=False).returncode != 0
        assert (repo / "todo.txt").read_text() == "one\n"
        assert git(repo, "check-ignore", "todo.txt", env=env).stdout.strip() == "todo.txt"
        assert git(repo, "status", "--porcelain", env=env).stdout == ""
        git(repo, "diff", "--cached", "--quiet", env=env)

        return {
            "before_tree": before_tree,
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "new_main": new_main,
            "tree_files": tree_files,
            "index_files": index_files,
            "worktree_todo": (repo / "todo.txt").read_text().strip(),
            "status": git(repo, "status", env=env).stdout.strip(),
        }


def main():
    env = os.environ.copy()
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Course Student",
        "GIT_AUTHOR_EMAIL": "student@example.invalid",
        "GIT_COMMITTER_NAME": "Course Student",
        "GIT_COMMITTER_EMAIL": "student@example.invalid",
    })

    w1 = run_workflow_edit_in_place(env)
    w2 = run_workflow_rm_cached(env)

    # Verify equivalent starting fixture and observable differences
    assert w1["before_tree"] == w2["before_tree"]
    assert w1["tree_files"] != w2["tree_files"]
    assert w1["index_files"] != w2["index_files"]
    assert w1["worktree_todo"] == "redacted"
    assert w2["worktree_todo"] == "one"

    inputs = """Equivalent starting fixture (two separate temp repos + local file:// bare remotes):
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n" (pushed to origin/main alongside origin/topic)

Workflow 1: edit todo.txt -> "redacted\\n", git add todo.txt, git commit --amend --no-edit, git push --force-with-lease origin main
Workflow 2: git rm --cached todo.txt, add .gitignore ignoring todo.txt, git commit --amend --no-edit, git push --force-with-lease origin main
"""

    expected = """Expected:
- Both start with identical before_tree and rewrite C off main and origin/main (topic stays at B)
- Workflow 1 keeps todo.txt in HEAD^{tree} and index (["notes.txt", "todo.txt"]) with worktree content "redacted"
- Workflow 2 drops todo.txt from HEAD^{tree} and index ([".gitignore", "notes.txt"]) while keeping local worktree todo.txt == "one" (ignored cleanly)
"""

    summary_keys = ("before_tree", "new_main", "tree_files", "index_files", "worktree_todo")
    actual = (
        "Workflow 1 (git add + commit --amend --no-edit + push --force-with-lease):\n"
        + str({key: w1[key] for key in summary_keys})
        + "\nStatus:\n"
        + w1["status"]
        + "\n\nWorkflow 2 (git rm --cached + .gitignore + commit --amend --no-edit + push --force-with-lease):\n"
        + str({key: w2[key] for key in summary_keys})
        + "\nStatus:\n"
        + w2["status"]
        + "\nAll comparison assertions passed across equivalent fixtures.\n"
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

    print("PASS: R12-T006 comparison checks succeeded across both equivalent fixtures.")
    print("Evidence saved in work/R12-T006/")


if __name__ == "__main__":
    main()
