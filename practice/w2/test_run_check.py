from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import venv
from zipfile import ZipFile

import pytest

import run_check as harness


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


@pytest.fixture
def target(tmp_path, monkeypatch):
    repo = tmp_path / "fixture"
    repo.mkdir()
    git(repo, "init")
    git(repo, "remote", "add", "origin", f"https://github.com/{harness.REPOSITORY}.git")
    git(repo, "config", "core.autocrlf", "false")
    (repo / ".gitignore").write_bytes(b".env\n")
    (repo / "tracked.txt").write_bytes(b"tracked\nfile\n")
    (repo / "tests").mkdir()
    (repo / "tests/test_app.py").write_text(
        "from pathlib import Path\n"
        "import os\n"
        "import pytest\n"
        "def test_root_health_response():\n"
        "    assert not Path('.env').exists()\n"
        "    assert 'SYNTHETIC_CREDENTIAL' not in os.environ\n"
        "    assert 'PYTEST_ADDOPTS' not in os.environ\n"
        "    assert 'PYTHONPATH' not in os.environ\n"
        "    assert not {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'} & os.environ.keys()\n"
        "    assert os.environ['DATABASE_URL'] == 'sqlite+pysqlite:///:memory:'\n"
        "    if Path('skip.txt').exists():\n"
        "        pytest.skip('deliberate skip')\n"
        "    assert False, 'deliberate assertion failure'\n"
    )
    git(repo, "add", ".")
    git(repo, "-c", "user.name=W2 Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgSign=false", "commit", "-m", "Create disposable fixture")
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    monkeypatch.setattr(harness, "REVISION", revision)
    return repo


def run(target, evidence):
    status, path = harness.run("starter.health", target, evidence)
    return status, path, json.loads(path.read_text(encoding="utf-8"))


def test_failed_check_preserves_reconstructable_output_and_excludes_credentials(target, tmp_path, monkeypatch):
    marker = "synthetic-w2-secret-54"
    monkeypatch.setenv("SYNTHETIC_CREDENTIAL", marker)
    monkeypatch.setenv("DATABASE_URL", f"postgresql://{marker}@database.example.invalid/app")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--w2-invalid-option")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "synthetic-modules"))
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.setenv(name, f"http://{marker}@proxy.example.invalid")
    (target / ".env").write_text(marker)
    bundles = []
    for _ in range(2):
        status, path, report = run(target, tmp_path / "evidence")
        assert status == "exited_nonzero"
        assert report["exit_code"] == 1
        expected_kind = "base" if sys.prefix == sys.base_prefix else "venv"
        assert report["environment"]["interpreter_kind"] == expected_kind
        assert report["source"]["exported_revision"] == harness.REVISION
        manifest = (path.parent / report["snapshot_manifest"]).read_bytes()
        assert report["artifact_id"] == {"type": "sha256", "value": sha256(manifest).hexdigest()}
        log = path.parent / report["observation_ref"]
        assert log.name == report["output"]["path"]
        assert harness.digest(log.read_bytes()) == report["output"]["sha256"]
        assert "deliberate assertion failure" in log.read_text(encoding="utf-8")
        assert marker not in log.read_text(encoding="utf-8")
        assert marker not in path.read_text(encoding="utf-8")
        bundles.append(report["run_id"])
    assert len(set(bundles)) == 2
    assert subprocess.check_output(
        ["git", "-C", str(target), "status", "--porcelain", "--untracked-files=all"]
    ) == b""


@pytest.mark.parametrize("change", ["wrong_revision", "unstaged", "staged", "untracked", "wrong_origin"])
def test_source_preflight_blocks_before_probe(target, tmp_path, monkeypatch, change):
    if change == "wrong_revision":
        monkeypatch.setattr(harness, "REVISION", "0" * 40)
    elif change == "wrong_origin":
        git(target, "remote", "set-url", "origin", "https://example.invalid/other.git")
    elif change == "untracked":
        (target / "extra.txt").touch()
    else:
        (target / ".gitignore").write_text(".env\nnew-pattern\n")
        if change == "staged":
            git(target, "add", ".gitignore")

    def unwanted(*args):
        pytest.fail("Python preflight started for a disallowed source")

    monkeypatch.setattr(harness, "probe_environment", unwanted)
    status, path, report = run(target, tmp_path / "evidence")
    assert status == "blocked"
    assert report["exit_code"] is None
    assert report["source"]["exported_revision"] is None
    assert report["observation_ref"] == path.name
    assert not (path.parent / "output.txt").exists()


def test_unknown_cli_check_is_rejected(tmp_path):
    result = subprocess.run(
        [sys.executable, harness.__file__, "unregistered", "--repo", str(tmp_path),
         "--evidence-dir", str(tmp_path / "evidence")], capture_output=True,
    )
    assert result.returncode == 2
    assert b"invalid choice" in result.stderr
    assert not (tmp_path / "evidence").exists()


def test_missing_git_is_reported(target, tmp_path, monkeypatch):
    monkeypatch.setattr(harness.shutil, "which", lambda name: None)
    status, _, report = run(target, tmp_path / "evidence")
    assert status == "blocked"
    assert report["exit_code"] is None
    assert "Git is required" in report["reason"]


@pytest.mark.parametrize(("installation", "reason"), [
    ("no_metadata", "Required distribution metadata is missing: httpx."),
    ("metadata_only", "Required module failed to import or initialize: httpx."),
    ("namespace", "Required callable is unavailable: httpx.Client."),
    ("missing_entry_point", "Required callable is unavailable: httpx.Response."),
    ("import_error", "Required module failed to import or initialize: httpx."),
    ("runtime_error", "Required module failed to import or initialize: httpx."),
    ("pythonpath", "Required module failed to import or initialize: httpx."),
])
def test_invalid_dependency_blocks_before_execution(target, tmp_path, monkeypatch, installation, reason):
    environment = tmp_path / "dependency-venv"
    builder = venv.EnvBuilder(with_pip=False)
    builder.create(environment)
    interpreter = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    site_packages = Path(subprocess.check_output(
        [str(interpreter), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    ).strip())
    if installation != "no_metadata":
        metadata = site_packages / "httpx-1.0.dist-info"
        metadata.mkdir()
        (metadata / "METADATA").write_text("Name: httpx\nVersion: 1.0\n", encoding="ascii")

    if installation == "namespace":
        (site_packages / "httpx").mkdir()
    elif installation == "missing_entry_point":
        (site_packages / "httpx.py").write_text(
            "class Client: pass\nclass Request: pass\n", encoding="ascii",
        )
    elif installation in ("import_error", "runtime_error"):
        exception = "ImportError" if installation == "import_error" else "RuntimeError"
        (site_packages / "httpx.py").write_text(
            f"raise {exception}('synthetic exception payload')\n", encoding="ascii",
        )
    elif installation == "pythonpath":
        injected = tmp_path / "inject"
        injected.mkdir()
        (injected / "httpx.py").write_text(
            "class Client: pass\nclass Request: pass\nclass Response: pass\n", encoding="ascii",
        )
        monkeypatch.setenv("PYTHONPATH", str(injected))

    def unexpected_execution(*args):
        pytest.fail("Pytest was launched for an invalid dependency")

    monkeypatch.setattr(harness.sys, "executable", str(interpreter))
    monkeypatch.setattr(harness, "execute", unexpected_execution)
    status, path, report = run(target, tmp_path / "evidence")

    assert status == "blocked"
    assert report["reason"] == reason
    assert report["exit_code"] is None
    assert report["observation_ref"] == path.name
    assert report["output"] is None
    assert not (path.parent / "output.txt").exists()
    assert "synthetic exception payload" not in path.read_text(encoding="utf-8")


def test_real_child_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(harness, "TIMEOUT", 1)
    report = {"exit_code": None, "observation_ref": "report.json"}
    command = [sys.executable, "-I", "-c", "import time; time.sleep(60)"]
    harness.execute(command, tmp_path, {}, tmp_path, report)
    assert report["status"] == "timed_out"
    assert report["exit_code"] is None
    assert report["observation_ref"] == "output.txt"


def test_launch_error(tmp_path):
    report = {"exit_code": None, "observation_ref": "report.json"}
    harness.execute([str(tmp_path / "missing-python")], tmp_path, {}, tmp_path, report)
    assert report["status"] == "runner_error"
    assert report["exit_code"] is None
    assert not (tmp_path / "output.txt").exists()


def test_interrupted_publication_has_no_completed_report(target, tmp_path, monkeypatch):
    monkeypatch.setattr(harness.shutil, "which", lambda name: None)

    def fail_replace(*args):
        raise OSError("publication interrupted")

    monkeypatch.setattr(Path, "replace", fail_replace)
    evidence = tmp_path / "evidence"
    with pytest.raises(OSError, match="publication interrupted"):
        run(target, evidence)
    assert list(evidence.glob("*/report.json")) == []
    assert len(list(evidence.glob("*/report.json.tmp"))) == 1


def test_evidence_path_in_worktree_is_rejected(target):
    with pytest.raises(ValueError, match="outside Git worktrees"):
        run(target, target / "reports")



def test_line_ending_settings_keep_raw_blob_snapshot(target, tmp_path):
    artifacts = []
    for setting, ending in (("false", b"\n"), ("true", b"\r\n")):
        git(target, "config", "core.autocrlf", setting)
        checkout = tmp_path / setting
        git(target, "checkout-index", "--all", f"--prefix={checkout.as_posix()}/")
        assert (checkout / "tracked.txt").read_bytes() == ending.join((b"tracked", b"file", b""))
        status, path, report = run(target, tmp_path / "evidence")
        assert status == "exited_nonzero"
        manifest = json.loads((path.parent / report["snapshot_manifest"]).read_bytes())
        assert {"path": "tracked.txt", "type": "file",
                "sha256": sha256(b"tracked\nfile\n").hexdigest()} in manifest
        artifacts.append(report["artifact_id"])
    assert artifacts[0] == artifacts[1]


def test_local_archive_omission_cannot_change_snapshot(target, tmp_path):
    status, _, before = run(target, tmp_path / "evidence")
    assert status == "exited_nonzero"
    (target / ".git/info/attributes").write_bytes(b"tracked.txt export-ignore\n")
    with ZipFile(BytesIO(git(target, "archive", "--format=zip", "HEAD"))) as legacy:
        assert "tracked.txt" not in legacy.namelist()
    status, path, after = run(target, tmp_path / "evidence")
    assert status == "exited_nonzero"
    manifest = json.loads((path.parent / after["snapshot_manifest"]).read_bytes())
    assert {file["path"] for file in manifest} == {".gitignore", "tests/test_app.py", "tracked.txt"}
    assert after["artifact_id"] == before["artifact_id"]


def test_manifest_rejects_missing_extra_or_modified_files(tmp_path):
    content = b"original"
    expected = [{"path": "tracked.txt", "type": "file", "sha256": sha256(content).hexdigest()}]
    with pytest.raises(harness.Blocked, match="differs"):
        harness.snapshot_manifest(tmp_path, expected)
    tracked = tmp_path / "tracked.txt"
    tracked.write_bytes(b"changed")
    with pytest.raises(harness.Blocked, match="differs"):
        harness.snapshot_manifest(tmp_path, expected)
    tracked.write_bytes(content)
    (tmp_path / "extra.txt").touch()
    with pytest.raises(harness.Blocked, match="differs"):
        harness.snapshot_manifest(tmp_path, expected)


def test_skipped_test_is_visible_in_raw_observation(target, tmp_path, monkeypatch):
    (target / "skip.txt").touch()
    git(target, "add", "skip.txt")
    git(target, "-c", "user.name=W2 Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgSign=false", "commit", "-m", "Exercise a skipped test")
    monkeypatch.setattr(harness, "REVISION", git(target, "rev-parse", "HEAD").decode().strip())
    status, path, report = run(target, tmp_path / "evidence")
    assert status == "exited_zero"
    assert report["exit_code"] == 0
    assert "1 skipped" in (path.parent / report["observation_ref"]).read_text(encoding="utf-8")
