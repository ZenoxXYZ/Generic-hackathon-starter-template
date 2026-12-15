"""Run one approved starter check and retain its observed process evidence."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

REVISION = "3d39667a32ab2e9aa8b8fc93feacef271ccaf93c"
REPOSITORY = "ZenoxXYZ/Generic-hackathon-starter-template"
REMOTE_URLS = {
    f"https://github.com/{REPOSITORY}{suffix}" for suffix in ("", ".git")
} | {f"git@github.com:{REPOSITORY}.git", f"ssh://git@github.com/{REPOSITORY}.git"}
PRODUCER = "hadf.w2"
TIMEOUT = 60
SQLITE_URL = "sqlite+pysqlite:///:memory:"
CHECKS = {
    "starter.health": (
        "tests/test_app.py::test_root_health_response",
        "In-process FastAPI TestClient only. Deployed availability is outside this observation.",
    ),
    "starter.sqlite-connect": (
        "tests/test_database.py::test_configured_database_engine_connects",
        "In-memory SQLite connectivity only. PostgreSQL and migrations are outside this observation.",
    ),
}
AUTHORITY = f"https://github.com/{REPOSITORY}/blob/{REVISION}/docs/starters/software-fastapi-postgres.md"
PROBE = """
from contextlib import redirect_stderr, redirect_stdout
from importlib import import_module
import importlib.metadata as metadata
import json
import os
import platform
import sys

distributions = {
    dist.metadata["Name"].lower(): dist.version
    for dist in metadata.distributions() if dist.metadata["Name"]
}
required = (
    ("httpx", "httpx", ("Client", "Request", "Response")),
    ("pytest", "pytest", ("main",)),
    ("fastapi", "fastapi", ("FastAPI",)),
    ("fastapi", "fastapi.testclient", ("TestClient",)),
    ("sqlalchemy", "sqlalchemy", ("create_engine", "text")),
    ("sqlalchemy", "sqlalchemy.orm", ("DeclarativeBase", "sessionmaker")),
)


def dependency_error():
    with open(os.devnull, "w") as quiet, redirect_stdout(quiet), redirect_stderr(quiet):
        for distribution, name, entry_points in required:
            if not distributions.get(distribution):
                return f"Required distribution metadata is missing: {distribution}."
            try:
                module = import_module(name)
                for entry_point in entry_points:
                    if not callable(getattr(module, entry_point, None)):
                        return f"Required callable is unavailable: {name}.{entry_point}."
            except Exception:
                return f"Required module failed to import or initialize: {name}."
    return None


problem = dependency_error()
if problem:
    print(json.dumps({"dependency_error": problem}))
else:
    print(json.dumps({
        "os": platform.platform(), "python": platform.python_version(),
        "pytest": distributions["pytest"], "distributions": distributions,
        "interpreter_kind": "base" if sys.prefix == sys.base_prefix else "venv",
    }))
"""


class Blocked(Exception):
    """An approved execution prerequisite was not met."""


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def child_environment(scratch):
    home = scratch / "home"
    temp = scratch / "temp"
    home.mkdir()
    temp.mkdir()
    environment = {
        key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ
    }
    environment.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "TEMP": str(temp),
        "TMP": str(temp),
        "TMPDIR": str(temp),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "DATABASE_URL": SQLITE_URL,
    })
    return environment


def git_output(git, target, environment, *args):
    try:
        return subprocess.run(
            [git, "-C", str(target), *args], env=environment, shell=False,
            check=True, capture_output=True, timeout=TIMEOUT,
        ).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise Blocked(f"Git preflight failed for {args[0]}.") from exc


def export_target(target, snapshot, environment, source):
    git = shutil.which("git")
    if git is None:
        raise Blocked("Git is required on the launcher PATH.")
    git_environment = {
        **environment, "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1",
    }
    root = git_output(git, target, git_environment, "rev-parse", "--show-toplevel")
    if Path(os.fsdecode(root.rstrip(b"\r\n"))).resolve() != target:
        raise Blocked("The target must be the repository worktree root.")
    remote = git_output(git, target, git_environment, "config", "--local", "--get", "remote.origin.url")
    if remote.decode("utf-8").strip() not in REMOTE_URLS:
        raise Blocked("Unexpected repository origin.")
    head = git_output(git, target, git_environment, "rev-parse", "HEAD").decode("ascii").strip()
    source["observed_head"] = head
    if head != REVISION:
        raise Blocked("Target HEAD differs from the approved full revision.")
    changes = git_output(
        git, target, git_environment, "status", "--porcelain=v1", "--untracked-files=all",
    )
    source["checkout_clean"] = not changes
    if changes:
        raise Blocked("Target checkout has staged, unstaged, or untracked changes.")
    expected = []
    tree = git_output(git, target, git_environment, "ls-tree", "-r", "-z", head)
    for item in tree.split(b"\0")[:-1]:
        header, raw_path = item.split(b"\t", 1)
        mode, kind, oid = header.decode("ascii").split()
        path = raw_path.decode("utf-8")
        parts = path.split("/")
        if (mode, kind) != ("100644", "blob") or any(
            part in ("", ".", "..") or part.casefold() == ".git"
            or "\\" in part or ":" in part for part in parts
        ):
            raise Blocked("The approved snapshot contains an unsupported path or file type.")
        content = git_output(git, target, git_environment, "cat-file", "blob", oid)
        destination = snapshot.joinpath(*parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as file:
            file.write(content)
        expected.append({"path": path, "type": "file", "sha256": digest(content)})

    source["exported_revision"] = head
    return sorted(expected, key=lambda entry: entry["path"])


def snapshot_manifest(snapshot, expected):
    files = []
    for path in snapshot.rglob("*"):
        if path.is_symlink() or (not path.is_dir() and not path.is_file()):
            raise Blocked("The exported snapshot contains an unexpected file type.")
        if path.is_file():
            files.append({
                "path": path.relative_to(snapshot).as_posix(),
                "type": "file",
                "sha256": digest(path.read_bytes()),
            })
    files.sort(key=lambda entry: entry["path"])
    if files != expected:
        raise Blocked("The exported snapshot differs from the approved Git tree.")
    return json.dumps(files, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def probe_environment(snapshot, environment):
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-I", "-c", PROBE], cwd=snapshot, env=environment,
            shell=False, check=True, capture_output=True, timeout=TIMEOUT,
        )
    except subprocess.CalledProcessError as exc:
        raise Blocked("Python environment probe failed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise Blocked("Python environment probe timed out.") from exc
    observed = json.loads(result.stdout)
    if problem := observed.get("dependency_error"):
        raise Blocked(problem)
    return observed


def execute(command, snapshot, environment, run_dir, report):
    output = run_dir / "output.txt"
    with output.open("xb") as log:
        try:
            process = subprocess.run(
                command, cwd=snapshot, env=environment, shell=False, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, timeout=TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            report["status"] = "timed_out"
            report["reason"] = "The check exceeded its execution timeout."
        except OSError:
            report["status"] = "runner_error"
            report["reason"] = "The check process could not be launched."
        else:
            report["exit_code"] = process.returncode
            report["status"] = "exited_zero" if process.returncode == 0 else "exited_nonzero"
    if report["status"] != "runner_error":
        report["output"] = {"path": output.name, "sha256": digest(output.read_bytes())}
        report["observation_ref"] = output.name
    else:
        output.unlink()


def run(check_id, target, evidence_dir):
    evidence_dir = evidence_dir.resolve()
    target = target.resolve()
    if evidence_dir.is_relative_to(target) or any(
        (parent / ".git").exists() for parent in (evidence_dir, *evidence_dir.parents)
    ):
        raise ValueError("Choose an evidence directory outside Git worktrees and the target.")
    run_id = uuid.uuid4().hex
    run_dir = evidence_dir / run_id
    run_dir.mkdir(parents=True)

    entry = CHECKS.get(check_id)
    report = {
        "producer": PRODUCER, "schema_version": 2, "run_id": run_id,
        "claim_ref": check_id if entry else None,
        "authority_ref": AUTHORITY if entry else None,
        "artifact_id": None, "snapshot_manifest": None,
        "observation_ref": "report.json", "check_id": check_id,
        "command": None, "working_directory": "exported_git_commit",
        "source": {
            "repository": REPOSITORY, "requested_revision": REVISION,
            "observed_head": None, "checkout_clean": None, "exported_revision": None,
        },
        "environment": None, "runner_sha256": digest(Path(__file__).read_bytes()),
        "started_at": utc_now(), "completed_at": None,
        "status": None, "exit_code": None, "reason": None, "output": None,
        "limitations": [entry[1], "Process observation only. Behavioral verification is independent."] if entry else [],
    }
    try:
        if entry is None:
            raise Blocked("Unknown check ID.")
        command = [sys.executable, "-B", "-s", "-m", "pytest", "-v", "-p", "no:cacheprovider", entry[0]]
        report["command"] = command
        with tempfile.TemporaryDirectory(prefix="hadf-w2-") as temporary:
            scratch = Path(temporary)
            snapshot = scratch / "source"
            snapshot.mkdir()
            environment = child_environment(scratch)
            expected = export_target(target, snapshot, environment, report["source"])
            report["environment"] = {
                **probe_environment(scratch, environment),
                "database_url": SQLITE_URL, "pytest_plugin_autoload": False,
                "timeout_seconds": TIMEOUT,
            }
            manifest = snapshot_manifest(snapshot, expected)
            (run_dir / "snapshot-manifest.json").write_bytes(manifest)
            report["snapshot_manifest"] = "snapshot-manifest.json"
            report["artifact_id"] = {"type": "sha256", "value": digest(manifest)}
            execute(command, snapshot, environment, run_dir, report)
    except Blocked as exc:
        report.update(status="blocked", reason=str(exc))
    except (OSError, ValueError) as exc:
        report.update(status="runner_error", reason=f"Runner operation failed ({type(exc).__name__}).")
    report["completed_at"] = utc_now()
    pending = run_dir / "report.json.tmp"
    pending.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    final = run_dir / "report.json"
    pending.replace(final)
    return report["status"], final


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("check_id", choices=tuple(CHECKS))
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--evidence-dir", required=True, type=Path)
    arguments = parser.parse_args()
    try:
        status, report = run(arguments.check_id, arguments.repo, arguments.evidence_dir)
    except (OSError, ValueError):
        print("Cannot publish evidence. Choose a writable directory outside Git worktrees.", file=sys.stderr)
        return 1
    print(f"{status}: {report}")
    return 0 if status == "exited_zero" else 1


if __name__ == "__main__":
    sys.exit(main())

