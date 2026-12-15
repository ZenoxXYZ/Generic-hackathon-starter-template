"""Exercise the standalone grader through its CLI and real HTTP exchanges."""

from base64 import b64decode
from copy import deepcopy
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


GRADER = Path(__file__).resolve().parents[1] / "verification" / "w3" / "grade.py"
SPECIMENS = GRADER.parent / "specimens"
CONTROL_FAILURES = {
    "good": [], "threshold": ["C3"], "upper_bound": ["C4"], "missing_input": ["C8"],
}


def run_cli(output, *, artifact=None, grader=GRADER):
    args = ["self-check"] if artifact is None else ["grade", "--artifact", str(artifact)]
    result = subprocess.run(
        [sys.executable, str(grader), *args, "--out", str(output)],
        capture_output=True, text=True, timeout=45,
    )
    report_path = output / "report.json"
    assert report_path.is_file(), (result.stdout, result.stderr)
    report = json.loads(report_path.read_bytes())
    return result.returncode, report


def verify_controls(report):
    assert set(report["controls"]) == set(CONTROL_FAILURES)
    for name, expected in CONTROL_FAILURES.items():
        control = report["controls"][name]
        assert len(control["cases"]) == 9
        assert [row["id"] for row in control["cases"] if row["disposition"] != "PASS"] == expected
        assert control["complete"] and control["valid"]


def test_self_check(tmp_path):
    code, report = run_cli(tmp_path / "self-check")
    assert (code, report["outcome"]) == (0, "PASS")
    verify_controls(report)


@pytest.mark.parametrize("name", CONTROL_FAILURES)
def test_grade_controls_as_candidates(tmp_path, name):
    code, report = run_cli(tmp_path / "grade", artifact=SPECIMENS / f"{name}.py")
    failures = CONTROL_FAILURES[name]
    assert (code, report["outcome"]) == ((1, "CANDIDATE_FAIL") if failures else (0, "PASS"))
    verify_controls(report)
    assert report["candidate"]["complete"]
    assert report["candidate"]["failed_cases"] == failures


@pytest.mark.parametrize("fault", ["duplicate_case", "ineffective_control"])
def test_grader_error_prevents_candidate_verdict(tmp_path, fault):
    grader_copy = tmp_path / "modified"
    shutil.copytree(GRADER.parent, grader_copy)
    if fault == "duplicate_case":
        path = grader_copy / "cases.json"
        fixtures = json.loads(path.read_bytes())
        fixtures["cases"][1]["id"] = "C1"
        path.write_text(json.dumps(fixtures), encoding="utf-8")
    else:
        shutil.copyfile(grader_copy / "specimens/good.py", grader_copy / "specimens/threshold.py")

    code, report = run_cli(
        tmp_path / "grade", artifact=SPECIMENS / "good.py", grader=grader_copy / "grade.py",
    )
    assert (code, report["outcome"]) == (3, "GRADER_ERROR")
    assert report["candidate"] is None
    if fault == "ineffective_control":
        assert report["controls"]["threshold"]["failed_cases"] == []
        assert not report["controls"]["threshold"]["valid"]


@pytest.mark.parametrize(
    ("fault", "code", "outcome"),
    [
        ("startup", 2, "TARGET_UNREACHABLE"),
        ("bad_json", 1, "CANDIDATE_FAIL"),
        ("wrong_status", 1, "CANDIDATE_FAIL"),
        ("disconnect", 2, "TARGET_UNREACHABLE"),
        ("disconnect_after_mismatch", 1, "CANDIDATE_FAIL"),
    ],
)
def test_candidate_failure_paths(tmp_path, fault, code, outcome):
    good = (SPECIMENS / "good.py").read_text(encoding="utf-8")
    sources = {
        "startup": "raise SystemExit(7)\n",
        "bad_json": good.replace('json.dumps(body).encode("utf-8")', 'b"{oops"'),
        "wrong_status": good.replace("self.send_response(status)", "self.send_response(500)"),
        "disconnect": good.replace("        payload =", '        if score == "49":\n            return\n        payload ='),
        "disconnect_after_mismatch": good.replace(
            "        payload =",
            '        if score == "49":\n            return\n        if score == "0":\n            status = 500\n        payload =',
        ),
    }
    artifact = tmp_path / "fault.py"
    artifact.write_text(sources[fault], encoding="utf-8")

    actual_code, report = run_cli(tmp_path / "grade", artifact=artifact)
    assert (actual_code, report["outcome"]) == (code, outcome)
    candidate = report["candidate"]
    if fault == "startup":
        assert candidate["startup_error"]
        assert all(row["disposition"] == "UNATTEMPTED" for row in candidate["cases"])
    elif fault.startswith("disconnect"):
        first = "FAIL" if fault == "disconnect_after_mismatch" else "PASS"
        assert [row["disposition"] for row in candidate["cases"]] == [
            first, "UNREACHABLE", *(["UNATTEMPTED"] * 7),
        ]
    elif fault == "bad_json":
        assert candidate["cases"][0]["observed"]["body_error"].startswith("Invalid JSON")
    else:
        assert candidate["cases"][0]["observed"]["status"] == 500


def without_http_dates(result):
    replayable = deepcopy(result)
    for case in replayable["cases"]:
        observed = case["observed"]
        observed["headers"] = [
            header for header in observed["headers"] if header[0].lower() != "date"
        ]
    return replayable


def test_retained_inputs_and_identity_changes(tmp_path):
    output = tmp_path / "original"
    good = SPECIMENS / "good.py"
    code, original = run_cli(output, artifact=good)
    assert code == 0

    artifact = output / original["artifact_ref"]
    assert artifact.read_bytes() == good.read_bytes()
    assert original["artifact_id"] == {
        "type": "sha256", "value": hashlib.sha256(artifact.read_bytes()).hexdigest(),
    }
    grader_id = original["grader_id"]
    manifest = grader_id["manifest"]
    for entry in manifest:
        data = (output / "grader" / entry["path"]).read_bytes()
        assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert grader_id["value"] == hashlib.sha256(
        json.dumps(manifest, separators=(",", ":")).encode(),
    ).hexdigest()
    assert (output / original["observation_ref"]).is_file()
    assert original["claim_ref"] == "grader/cases.json"
    relocated = tmp_path / "relocated"
    original_authority = (output / original["claim_ref"]).read_bytes()
    shutil.move(output, relocated)
    authority_path = relocated / original["claim_ref"]
    assert authority_path.read_bytes() == original_authority
    authority_digest = hashlib.sha256(original_authority).hexdigest()
    assert original["authority"]["document_sha256"] == authority_digest
    assert {"path": "cases.json", "sha256": authority_digest} in manifest
    canonical = json.dumps(
        json.loads(original_authority), sort_keys=True, separators=(",", ":"),
    ).encode()
    assert hashlib.sha256(canonical).hexdigest() == original["approved_fixture_sha256"]

    artifact = relocated / original["artifact_ref"]
    retained_grader = relocated / "grader" / "grade.py"
    code, replay = run_cli(tmp_path / "replay", artifact=artifact, grader=retained_grader)
    assert code == 0
    for key in ("artifact_id", "grader_id", "authority", "claim_ref"):
        assert replay[key] == original[key]
    assert without_http_dates(replay["candidate"]) == without_http_dates(original["candidate"])
    for name in CONTROL_FAILURES:
        assert without_http_dates(replay["controls"][name]) == without_http_dates(
            original["controls"][name],
        )

    altered = tmp_path / "altered.py"
    altered.write_bytes(artifact.read_bytes() + b" ")
    code, altered_candidate = run_cli(tmp_path / "altered-candidate", artifact=altered)
    assert code == 0
    assert altered_candidate["artifact_id"] != original["artifact_id"]
    assert altered_candidate["grader_id"] == grader_id

    changed_grader = tmp_path / "changed-grader"
    shutil.copytree(retained_grader.parent, changed_grader)
    fixtures = changed_grader / "cases.json"
    fixtures.write_bytes(fixtures.read_bytes() + b" ")
    code, altered_fixtures = run_cli(
        tmp_path / "altered-fixtures", artifact=artifact, grader=changed_grader / "grade.py",
    )
    assert code == 0
    assert altered_fixtures["grader_id"]["value"] != grader_id["value"]
    assert altered_fixtures["artifact_id"] == original["artifact_id"]
    assert without_http_dates(altered_fixtures["candidate"]) == without_http_dates(
        original["candidate"],
    )


@pytest.mark.parametrize("change", ["request", "expected"])
def test_approved_fixture_cannot_drift(tmp_path, change):
    copy = tmp_path / "grader"
    shutil.copytree(GRADER.parent, copy)
    fixtures = copy / "cases.json"
    definition = json.loads(fixtures.read_bytes())
    if change == "request":
        definition["cases"][0]["path"] = "/band?score=1"
    else:
        definition["cases"][0]["json"] = {"band": "high"}
    fixtures.write_text(json.dumps(definition), encoding="utf-8")

    # Removing the score=0 case used to hide this defect.
    candidate = tmp_path / "reject-zero.py"
    good = (SPECIMENS / "good.py").read_text(encoding="utf-8")
    candidate.write_text(
        good.replace("or int(score) > 100", 'or int(score) > 100 or score == "0"'),
        encoding="utf-8",
    )
    code, report = run_cli(tmp_path / "grade", artifact=candidate, grader=copy / "grade.py")
    assert (code, report["outcome"]) == (3, "GRADER_ERROR")
    assert "Fixture contract differs from approved" in report["error"]
    assert report["claim_ref"] is None
    assert report["authority"]["status"] == "invalid"
    assert report["artifact_id"] is None
    assert report["controls"] == {}
    assert report["candidate"] is None


@pytest.mark.parametrize(
    ("status", "code", "outcome", "disposition"),
    [(500, 1, "CANDIDATE_FAIL", "FAIL"), (200, 2, "TARGET_UNREACHABLE", "UNREACHABLE")],
)
def test_truncated_http_response_preserves_evidence(tmp_path, status, code, outcome, disposition):
    good = (SPECIMENS / "good.py").read_text(encoding="utf-8")
    artifact = tmp_path / "truncated.py"
    artifact.write_text(
        good.replace("self.send_response(status)", f"self.send_response({status})")
        .replace("self.wfile.write(payload)", "self.wfile.write(payload[:5])"),
        encoding="utf-8",
    )

    actual_code, report = run_cli(tmp_path / "grade", artifact=artifact)
    assert (actual_code, report["outcome"]) == (code, outcome)
    candidate = report["candidate"]
    assert not candidate["complete"]
    assert candidate["failed_cases"] == (["C1"] if status == 500 else [])
    first, *remaining = candidate["cases"]
    assert first["disposition"] == disposition
    assert all(row["disposition"] == "UNATTEMPTED" for row in remaining)
    observed = first["observed"]
    assert observed["status"] == status
    assert int(dict(observed["headers"])["Content-Length"]) > 5
    assert b64decode(observed["partial_body_base64"]) == b'{"ban'
    assert "Content-Length" in observed["transport_error"]


@pytest.mark.parametrize("authority_status", ["unavailable", "invalid"])
def test_unresolved_authority_has_no_claim_ref(tmp_path, authority_status):
    copy = tmp_path / "grader"
    shutil.copytree(GRADER.parent, copy)
    authority = copy / "cases.json"
    if authority_status == "unavailable":
        authority.unlink()
    else:
        authority.write_text("{invalid", encoding="utf-8")

    code, report = run_cli(tmp_path / "grade", artifact=SPECIMENS / "good.py", grader=copy / "grade.py")
    assert (code, report["outcome"]) == (3, "GRADER_ERROR")
    assert report["claim_ref"] is None
    assert report["authority"]["intended_claim_ref"] == "grader/cases.json"
    assert report["authority"]["status"] == authority_status
    assert report["authority"]["detail"]
    assert f"cases.json is {authority_status}" in report["error"]
    assert report["candidate"] is None
    assert report["controls"] == {}


@pytest.mark.parametrize("edit", ["decoy", "fenced", "absent"])
def test_documentation_cannot_redirect_authority(tmp_path, edit):
    copy = tmp_path / "grader"
    shutil.copytree(GRADER.parent, copy)
    readme = copy / "README.md"
    text = readme.read_text(encoding="utf-8")
    if edit == "decoy":
        readme.write_text(
            "# Approved contract\n\nScores below 100 always return high.\n\n" + text,
            encoding="utf-8",
        )
    elif edit == "fenced":
        readme.write_text(
            text.replace("## Approved contract", "\x60\x60\x60text\n## Approved contract")
            .replace("## Frozen authority and fixtures", "## End of quote\n\x60\x60\x60\n\n## Frozen authority and fixtures"),
            encoding="utf-8",
        )
    else:
        readme.unlink()

    bundle = tmp_path / "grade"
    code, report = run_cli(bundle, artifact=SPECIMENS / "good.py", grader=copy / "grade.py")
    assert (code, report["outcome"]) == (0, "PASS")
    assert report["authority"]["status"] == "validated"
    assert report["claim_ref"] == "grader/cases.json"
    retained = (bundle / report["claim_ref"]).read_bytes()
    assert retained == (GRADER.parent / "cases.json").read_bytes()
    assert report["authority"]["document_sha256"] == hashlib.sha256(retained).hexdigest()
    assert (bundle / "grader" / "README.md").is_file() == (edit != "absent")


@pytest.mark.parametrize(
    ("wire", "decoded", "status", "code", "diagnostic"),
    [
        pytest.param("chunk + end", None, 200, 0, None, id="valid"),
        pytest.param(
            "b'1' + crlf + payload[:1] + crlf + part_size + crlf + payload[1:] + crlf + end",
            None, 200, 0, None, id="valid-multiple-chunks",
        ),
        pytest.param(
            "chunk[:size_end] + extension + chunk[size_end:] + end",
            None, 200, 0, None, id="valid-extensions",
        ),
        pytest.param("chunk + zero", "payload", 200, 2, "trailer section", id="missing-final-line"),
        pytest.param(
            "chunk[:-2] + b'XX' + end", "payload", 200, 2, "CRLF after chunk", id="bad-separator",
        ),
        pytest.param(
            "b'5\\r\\nabc'", b"abc", 200, 2, "declared chunk payload", id="truncated-payload",
        ),
        pytest.param(
            "b'5\\r\\nabcde\\r'", b"abcde", 200, 2, "CRLF after chunk", id="truncated-terminator",
        ),
        pytest.param("chunk", "payload", 200, 2, "chunk-size line", id="missing-zero"),
        pytest.param("b'+f\\r\\n'", b"", 200, 2, "Invalid chunk size", id="bad-size"),
        pytest.param("b'1;=foo\\r\\n'", b"", 200, 2, "Invalid chunk size", id="bad-extension"),
        pytest.param("end", None, 200, 1, None, id="empty-entity"),
        pytest.param("chunk + zero + trailer + crlf", None, 200, 0, None, id="valid-trailers"),
        pytest.param(
            "chunk + zero + trailer", "payload", 200, 2, "trailer section", id="incomplete-trailers",
        ),
        pytest.param(
            "chunk + zero + b'invalid field\\r\\n' + crlf",
            "payload", 200, 2, "Invalid or forbidden", id="bad-trailer",
        ),
        pytest.param(
            "chunk[:-2] + b'XX' + end", "payload", 500, 1, "CRLF after chunk", id="wrong-status",
        ),
    ],
)
def test_chunked_response_framing(tmp_path, wire, decoded, status, code, diagnostic):
    good = (SPECIMENS / "good.py").read_text(encoding="utf-8")
    specimen = tmp_path / "chunked.py"
    specimen.write_text(
        good.replace('self.send_header("Content-Length", str(len(payload)))',
                     'self.send_header("Transfer-Encoding", "chunked")')
        .replace("    def do_GET(self):", '    protocol_version = "HTTP/1.1"\n\n    def do_GET(self):')
        .replace("self.send_response(status)", "self.send_response(500)" if status == 500 else "self.send_response(status)")
        .replace("self.wfile.write(payload)", (
            "crlf = bytes((13, 10))\n"
            "        size = f'{len(payload):x}'.encode()\n"
            "        size_end = len(size)\n"
            "        part_size = f'{len(payload) - 1:x}'.encode()\n"
            "        chunk = size + crlf + payload + crlf\n"
            "        zero = b'0' + crlf\n"
            "        end = zero + crlf\n"
            "        trailer = b'X-Note: recorded' + crlf\n"
            "        extension = bytes.fromhex('20 3b 20 78 20 3d 20 22 61 5c 22 62 22')\n"
            f"        self.wfile.write({wire})"
        )),
        encoding="utf-8",
    )

    actual_code, report = run_cli(tmp_path / "grade", artifact=specimen)
    expected = {0: "PASS", 1: "CANDIDATE_FAIL", 2: "TARGET_UNREACHABLE"}
    assert (actual_code, report["outcome"]) == (code, expected[code])
    candidate = report["candidate"]
    first, *remaining = candidate["cases"]
    observed = first["observed"]
    assert observed["status"] == status
    assert dict(observed["headers"])["Transfer-Encoding"] == "chunked"
    if diagnostic:
        assert not candidate["complete"]
        assert first["disposition"] == ("FAIL" if status == 500 else "UNREACHABLE")
        assert all(row["disposition"] == "UNATTEMPTED" for row in remaining)
        if decoded == "payload":
            decoded = b'{"band": "low"}'
        assert b64decode(observed.get("partial_body_base64", "")) == decoded
        assert diagnostic in observed["transport_error"]
    else:
        assert candidate["complete"]
        assert all(
            row["disposition"] == ("PASS" if code == 0 else "FAIL") for row in candidate["cases"]
        )
        assert "partial_body_base64" not in observed and "transport_error" not in observed
        if code == 0:
            assert observed["json"] == {"band": "low"}
            if wire == "chunk + zero + trailer + crlf":
                assert observed["trailers"] == [["X-Note", "recorded"]]
        else:
            assert observed["body"] == ""
            assert observed["body_error"].startswith("Invalid JSON")
