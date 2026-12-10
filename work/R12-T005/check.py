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
    for rel_path, content in files.items():
        target = repo / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        git(repo, "add", "--", rel_path, env=env)
    git(repo, "commit", "-m", message, env=env)


def test_paths_and_quoting():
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

        # Standard A, B (topic at B), C history plus D with "sample data/release notes.txt"
        create_commit(repo, "A: create notes.txt", {"notes.txt": "alpha\n"}, env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        create_commit(repo, "B: append beta to notes.txt", {"notes.txt": "alpha\nbeta\n"}, env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        create_commit(repo, "C: add todo.txt", {"todo.txt": "one\n"}, env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        rel_file = "sample data/release notes.txt"
        create_commit(
            repo,
            "D: add sample data/release notes.txt",
            {rel_file: "v1 summary\n"},
            env,
        )
        commit_d = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        blob_sha = git(repo, "rev-parse", f"{commit_d}:{rel_file}", env=env).stdout.strip()

        # 1. Unquoted shell call splits on spaces and fails
        unquoted = run(
            ["sh", "-c", f'git show "{commit_d}":sample data/release notes.txt'],
            repo,
            env=env,
            check=False,
        )
        assert unquoted.returncode != 0
        assert "fatal: path 'sample' does not exist" in unquoted.stderr

        # 2. Properly quoted <commit>:<path> resolves exact file contents without --
        quoted_object = git(repo, "show", f"{commit_d}:{rel_file}", env=env).stdout
        assert quoted_object == "v1 summary\n"

        # Putting -- before <commit>:<path> misinterprets it as a pathspec (no blob output)
        dashed_object = git(repo, "show", "--", f"{commit_d}:{rel_file}", env=env).stdout
        assert "v1 summary" not in dashed_object

        # 3. Quoted pathspecs with -- filter git show and git log -n1 -p on main
        show_filtered = git(repo, "show", "--", rel_file, env=env).stdout
        assert f"diff --git a/{rel_file} b/{rel_file}" in show_filtered
        assert "+v1 summary" in show_filtered

        log_dir = git(repo, "log", "-n1", "-p", "--", "sample data", env=env).stdout
        assert commit_d in log_dir
        assert f"diff --git a/{rel_file} b/{rel_file}" in log_dir
        assert "+v1 summary" in log_dir

        # 4. On topic (where "sample data" does not exist in working tree),
        # omitting -- triggers filename vs revision ambiguity
        git(repo, "checkout", "topic", env=env)
        assert not (repo / "sample data").exists()

        ambiguous = git(repo, "log", "-n1", "-p", rel_file, env=env, check=False)
        assert ambiguous.returncode != 0
        assert "ambiguous argument 'sample data/release notes.txt'" in ambiguous.stderr

        # With revision + -- + quoted path, git log resolves the intended file on main
        disambiguated = git(repo, "log", "-n1", "-p", "main", "--", rel_file, env=env).stdout
        assert commit_d in disambiguated
        assert f"diff --git a/{rel_file} b/{rel_file}" in disambiguated
        assert "+v1 summary" in disambiguated

        # 5. Clean working tree and index on topic
        assert git(repo, "status", "--porcelain", env=env).stdout == ""
        git(repo, "diff", "--cached", "--quiet", env=env)

        return {
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "commit_d": commit_d,
            "blob_sha": blob_sha,
            "unquoted_error": unquoted.stderr.strip(),
            "ambiguous_error": ambiguous.stderr.strip(),
            "disambiguated_log": disambiguated.strip(),
        }


def main():
    first = test_paths_and_quoting()
    second = test_paths_and_quoting()

    assert first["blob_sha"] == second["blob_sha"]
    assert "fatal: path 'sample' does not exist" in first["unquoted_error"]
    assert "fatal: path 'sample' does not exist" in second["unquoted_error"]
    assert "ambiguous argument 'sample data/release notes.txt'" in first["ambiguous_error"]
    assert "ambiguous argument 'sample data/release notes.txt'" in second["ambiguous_error"]

    inputs = """Input history:
Author: Course Student <student@example.invalid>
A: create notes.txt with "alpha\\n"
B: append "beta\\n" to notes.txt (branch topic created at B)
C: add todo.txt with "one\\n"
D: add "sample data/release notes.txt" with "v1 summary\\n"
Commands tested:
- unquoted: git show <commit>:sample data/release notes.txt
- quoted object: git show "<commit>:sample data/release notes.txt"
- object with --: git show -- "<commit>:sample data/release notes.txt"
- path filter on main: git show -- "sample data/release notes.txt" & git log -n1 -p -- "sample data"
- ambiguity on topic without/with --: git log -n1 -p "sample data/release notes.txt" vs git log -n1 -p main -- "sample data/release notes.txt"
"""

    expected = """Expected:
- Unquoted space path fails with: fatal: path 'sample' does not exist
- Quoted <commit>:"sample data/release notes.txt" prints "v1 summary\\n" and resolves exact blob hash
- Placing -- before <commit>:<path> treats it as a pathspec rather than an object lookup
- Quoted pathspecs after -- match "sample data/release notes.txt" and "sample data"
- From topic (absent working-tree file), omitting -- fails with ambiguous argument; adding main -- resolves it cleanly
"""

    summary_keys = ("commit_a", "commit_b", "commit_c", "commit_d", "blob_sha")
    actual = (
        "First run:\n"
        + str({key: first[key] for key in summary_keys})
        + "\n\nUnquoted error:\n"
        + first["unquoted_error"]
        + "\n\nAmbiguity error on topic (without --):\n"
        + first["ambiguous_error"]
        + "\n\nDisambiguated git log -n1 -p main -- \"sample data/release notes.txt\":\n"
        + first["disambiguated_log"]
        + "\n\nSecond run:\n"
        + str({key: second[key] for key in summary_keys})
        + "\nAll path quoting and disambiguation assertions passed across both runs.\n"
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

    print("PASS: R12-T005 path quoting and -- checks succeeded across two independent runs.")
    print("Evidence saved in work/R12-T005/")


if __name__ == "__main__":
    main()
