"""Local adapter. Only the orchestrator can promote an immutable commit to main."""
import fcntl
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]


def git(path: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(path), *args], text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout.rstrip("\n")


class VersionControl(Protocol):
    def workspace(self, run: str) -> tuple[Path, str]: ...
    def candidate(self, path: Path, feature: str) -> tuple[str, str]: ...
    def merge(self, target: str, revision: str) -> bool: ...
    def diff(self, path: Path, target: str, revision: str) -> str: ...


class Conflict(Exception):
    pass


class LocalGit:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.repo = self.root / "orders"
        self.root.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def locked(self):
        with (self.root / "git.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def workspace(self, run: str) -> tuple[Path, str]:
        UUID(run)
        path = self.root / "runs" / run
        with self.locked():
            if not (self.repo / ".git").exists():
                shutil.copytree(ROOT / "sample_application", self.repo, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("__pycache__"))
                git(self.repo, "init", "-b", "seed")
                git(self.repo, "config", "user.email", "demo@local.invalid")
                git(self.repo, "config", "user.name", "Local demonstrator")
                git(self.repo, "add", ".")
                git(self.repo, "commit", "-m", "Seed order service")
                git(self.repo, "branch", "main")
            if not path.exists():
                git(self.repo, "worktree", "add", "-b", f"run/{run}", str(path), "main")
            return path, git(path, "merge-base", "HEAD", "main")

    def candidate(self, path: Path, feature: str) -> tuple[str, str]:
        with self.locked():
            marker = path / ".acceptance" / feature
            marker.parent.mkdir(exist_ok=True)
            marker.touch()
            git(path, "add", "--all")
            if git(path, "diff", "--cached", "--name-only"):
                git(path, "commit", "-m", f"Implement {feature}")
            target = git(path, "rev-parse", "main")
            # Worktree merge updates only this run branch. Conflicts are escalated.
            try:
                git(path, "merge", "--no-edit", target)
            except RuntimeError as exc:
                git(path, "merge", "--abort")
                raise Conflict(str(exc)) from exc
            return target, git(path, "rev-parse", "HEAD")

    def diff(self, path: Path, target: str, revision: str) -> str:
        return git(path, "diff", target, revision)

    def release(self, path: Path):
        """Remove a clean, finished checkout while retaining its branch and commit evidence."""
        with self.locked():
            if path.is_dir() and path.parent == self.root / "runs":
                git(self.repo, "worktree", "remove", str(path))

    def merge(self, target: str, revision: str) -> bool:
        with self.locked():
            current = git(self.repo, "rev-parse", "main")
            if current != target:
                # A worker can die after updating main. A later merge may already
                # have advanced it again before the original job is redelivered.
                present = subprocess.run(["git", "-C", str(self.repo), "merge-base",
                                          "--is-ancestor", revision, current], check=False)
                return present.returncode == 0
            git(self.repo, "merge-base", "--is-ancestor", target, revision)
            git(self.repo, "update-ref", "refs/heads/main", revision, target)
            return True
