import os
import subprocess
import tempfile
from pathlib import Path

EVIDENCE_DIR = Path(__file__).parent

DAY_ALIAS_LITERAL = (
    'log --reverse --no-merges --branches=* --date=local --since=midnight '
    '--author="$(git config --get user.name)"'
)
DAY_ALIAS_SHELL = (
    '!git log --reverse --no-merges --branches=* --date=local --since=midnight '
    '--author="$(git config --get user.name)"'
)
DELETE_MERGED_ALIAS = (
    "!f() { git checkout --quiet main && git branch --merged | "
    "grep --invert-match '\\*' | xargs -n 1 git branch --delete; "
    "git checkout --quiet @{-1}; }; f"
)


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


def test_aliases_exercise():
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

        git(repo, "init", "-b", "main", env=env)
        git(repo, "config", "--local", "user.name", "Course Student", env=env)
        git(repo, "config", "--local", "user.email", "student@example.invalid", env=env)
        git(repo, "config", "--local", "alias.day", DAY_ALIAS_LITERAL, env=env)
        git(repo, "config", "--local", "alias.day-shell", DAY_ALIAS_SHELL, env=env)
        git(repo, "config", "--local", "alias.delete-merged-branches", DELETE_MERGED_ALIAS, env=env)

        create_commit(repo, "A: create notes.txt", {"notes.txt": "alpha\n"}, env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        create_commit(repo, "B: append beta to notes.txt", {"notes.txt": "alpha\nbeta\n"}, env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        create_commit(repo, "C: add todo.txt", {"todo.txt": "one\n"}, env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        before_refs = git(repo, "show-ref", env=env).stdout.strip().splitlines()
        stage_before = git(repo, "ls-files", "--stage", env=env).stdout
        assert len(before_refs) == 2

        # Verify Prediction 1: non-shell `day` yields empty output; `!` shell prefix matches [A, B, C]
        day_literal_out = git(repo, "day", "--oneline", env=env).stdout.strip()
        assert day_literal_out == ""

        day_shell_ids = git(repo, "day-shell", "--format=%H", env=env).stdout.strip().splitlines()
        assert day_shell_ids == [commit_a, commit_b, commit_c]

        # Read-only alias must not modify refs, index, or worktree
        assert git(repo, "show-ref", env=env).stdout.strip().splitlines() == before_refs
        assert git(repo, "ls-files", "--stage", env=env).stdout == stage_before
        assert git(repo, "status", "--porcelain", env=env).stdout == ""

        # Verify Prediction 2: `delete-merged-branches` removes only `refs/heads/topic`
        delete_result = git(repo, "delete-merged-branches", env=env)
        short_b = git(repo, "rev-parse", "--short", commit_b, env=env).stdout.strip()
        assert f"Deleted branch topic (was {short_b})." in delete_result.stdout

        # Assert resulting ref/index/worktree state
        assert (
            git(repo, "show-ref", "--verify", "refs/heads/topic", env=env, check=False).returncode
            != 0
        )
        after_refs = git(repo, "show-ref", env=env).stdout.strip().splitlines()
        assert after_refs == [f"{commit_c} refs/heads/main"]
        assert git(repo, "symbolic-ref", "HEAD", env=env).stdout.strip() == "refs/heads/main"
        assert git(repo, "rev-parse", "main^", env=env).stdout.strip() == commit_b
        assert git(repo, "ls-files", "--stage", env=env).stdout == stage_before
        git(repo, "diff", "--cached", "--quiet", env=env)
        assert git(repo, "status", "--porcelain", env=env).stdout == ""
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\n"
        assert (repo / "todo.txt").read_text() == "one\n"

        after_global_bytes = global_gitconfig.read_bytes() if global_gitconfig.exists() else None
        assert before_global_bytes == after_global_bytes

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "day_literal_out": day_literal_out,
            "day_shell_ids": day_shell_ids,
            "delete_stdout": delete_result.stdout.strip(),
            "before_refs": before_refs,
            "after_refs": after_refs,
            "main_parent": git(repo, "rev-parse", "main^", env=env).stdout.strip(),
            "global_untouched": before_global_bytes == after_global_bytes,
        }


def main():
    first = test_aliases_exercise()
    second = test_aliases_exercise()

    assert first["day_literal_out"] == second["day_literal_out"] == ""
    assert len(first["day_shell_ids"]) == len(second["day_shell_ids"]) == 3
    assert first["main_parent"] == first["commit_b"]
    assert second["main_parent"] == second["commit_b"]
    assert first["global_untouched"] and second["global_untouched"]

    inputs = """Input history & local aliases:
Author: Course Student <student@example.invalid> (--local config only; GIT_CONFIG_GLOBAL=/dev/null)
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n"

Aliases tested:
- alias.day (literal, no `!`): log --reverse --no-merges --branches=* --date=local --since=midnight --author="$(git config --get user.name)"
- alias.day-shell (`!` prefix): !git log --reverse --no-merges --branches=* --date=local --since=midnight --author="$(git config --get user.name)"
- alias.delete-merged-branches: "!f() { git checkout --quiet main && git branch --merged | grep --invert-match '\\\\*' | xargs -n 1 git branch --delete; git checkout --quiet @{-1}; }; f"
"""

    expected = """Expected:
- git day prints empty string "" because $(git config --get user.name) is not shell-expanded without `!`
- git day-shell prints [A, B, C] in chronological order with no ref, index, or worktree changes
- git delete-merged-branches deletes only refs/heads/topic (reporting Deleted branch topic (was <B_SHORT_SHA>).)
- refs/heads/main remains at C, main^ still resolves to commit B, index and worktree remain clean and unchanged, and ~/.gitconfig is untouched
"""

    summary_keys = (
        "commit_a",
        "commit_b",
        "commit_c",
        "day_literal_out",
        "day_shell_ids",
        "delete_stdout",
        "before_refs",
        "after_refs",
        "global_untouched",
    )
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll prediction-and-verification assertions passed across both runs.\n"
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

    print("PASS: R12-T010 alias prediction-and-verification checks succeeded across two runs.")
    print("Evidence saved in work/R12-T010/")


if __name__ == "__main__":
    main()
