import os
import subprocess
import tempfile
import unittest
from pathlib import Path


def run(command, cwd, env=None):
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )


def git(repo, *args, env=None):
    return run(["git", *args], repo, env=env)


def run_guide_check(omit_filter=False):
    """Execute the author/committer guide scenario in an isolated temporary repo."""
    temp_path = None
    with tempfile.TemporaryDirectory() as temporary:
        temp_path = Path(temporary)
        repo = temp_path / "repo"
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

        (repo / "notes.txt").write_text("alpha\n")
        git(repo, "add", "notes.txt", env=env)
        git(repo, "commit", "-m", "A: create notes.txt", env=env)
        commit_a = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        (repo / "notes.txt").write_text("alpha\nbeta\n")
        git(repo, "add", "notes.txt", env=env)
        git(repo, "commit", "-m", "B: append beta to notes.txt", env=env)
        commit_b = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()
        git(repo, "branch", "topic", commit_b, env=env)

        reviewer_env = env.copy()
        reviewer_env["GIT_COMMITTER_NAME"] = "Reviewer Bot"
        reviewer_env["GIT_COMMITTER_EMAIL"] = "reviewer@example.invalid"
        (repo / "todo.txt").write_text("one\n")
        git(repo, "add", "todo.txt", env=env)
        git(repo, "commit", "-m", "C: add todo.txt", env=reviewer_env)
        commit_c = git(repo, "rev-parse", "HEAD", env=env).stdout.strip()

        author_by_name = git(
            repo, "log", "--format=%H", "--author=Course Student", env=env
        ).stdout.strip().splitlines()
        author_by_email = git(
            repo, "log", "--format=%H", "--author=student@example.invalid", env=env
        ).stdout.strip().splitlines()
        committer_student = git(
            repo, "log", "--format=%H", "--committer=Course Student", env=env
        ).stdout.strip().splitlines()

        if omit_filter:
            # Deliberately omit --committer= so plain `git log` leaks non-matching commits.
            committer_reviewer = git(
                repo, "log", "--format=%H", env=env
            ).stdout.strip().splitlines()
        else:
            committer_reviewer = git(
                repo, "log", "--format=%H", "--committer=Reviewer Bot", env=env
            ).stdout.strip().splitlines()

        author_reviewer = git(
            repo, "log", "--format=%H", "--author=Reviewer Bot", env=env
        ).stdout.strip()
        reviewer_on_topic = git(
            repo, "log", "--format=%H", "--committer=Reviewer Bot", "topic", env=env
        ).stdout.strip()

        assert author_by_name == [commit_c, commit_b, commit_a]
        assert author_by_email == [commit_c, commit_b, commit_a]
        assert committer_student == [commit_b, commit_a]
        assert committer_reviewer == [commit_c], (
            f"Expected only commit C for Reviewer Bot, got {committer_reviewer}"
        )
        assert author_reviewer == ""
        assert reviewer_on_topic == ""
        assert (repo / "notes.txt").read_text() == "alpha\nbeta\n"
        assert (repo / "todo.txt").read_text() == "one\n"
        assert git(repo, "status", "--porcelain", env=env).stdout == ""

        return {
            "temp_dir": str(temp_path),
            "commit_a": commit_a,
            "commit_b": commit_b,
            "commit_c": commit_c,
            "author_matches": author_by_name,
            "committer_student_matches": committer_student,
            "committer_reviewer_matches": committer_reviewer,
        }


class TestFindByAuthorCommitter(unittest.TestCase):
    def test_author_and_committer_filters_and_cleanup(self):
        result = run_guide_check(omit_filter=False)
        self.assertFalse(Path(result["temp_dir"]).exists())
        self.assertEqual(
            result["author_matches"],
            [result["commit_c"], result["commit_b"], result["commit_a"]],
        )
        self.assertEqual(
            result["committer_student_matches"],
            [result["commit_b"], result["commit_a"]],
        )
        self.assertEqual(result["committer_reviewer_matches"], [result["commit_c"]])

    def test_deliberate_filter_omission_fails(self):
        with self.assertRaises(AssertionError):
            run_guide_check(omit_filter=True)

    def test_child_failure_propagates_and_cleans_tempdir(self):
        with tempfile.TemporaryDirectory() as temporary:
            temp_path = Path(temporary)
            with self.assertRaises(subprocess.CalledProcessError):
                git(temp_path, "rev-parse", "--verify", "refs/heads/does-not-exist")
        self.assertFalse(temp_path.exists())


if __name__ == "__main__":
    unittest.main()
