"""Grade a trusted score-band/v1 specimen over local HTTP."""

import argparse
from base64 import b64encode
from datetime import datetime, timezone
import hashlib
from http.client import HTTPConnection, HTTPException, InvalidURL
import json
import os
from pathlib import Path
import platform
from queue import Empty, Queue
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread, Timer
from time import monotonic


CONTRACT = "score-band/v1"
VERSION = 3
CLAIM_REF = "grader/cases.json"
# Established from the Supervisor-approved contract and its nine literal examples.
APPROVED_FIXTURE_SHA256 = "bdc4d61b352bf62468e864bd5873df8f67f7d3eeb833814567ed1a5965ab8030"
STARTUP_SECONDS = 5
CASE_SECONDS = 2
MAX_BODY_BYTES = 65536
MAX_FRAMING_LINE_BYTES = 8192
MAX_TRAILER_BYTES = 65536
TOKEN = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
QUOTED_STRING = rb'"(?:[\t !#-\[\]-~\x80-\xff]|\\[\t -~\x80-\xff])*"'
CHUNK_SIZE_LINE = re.compile(
    rb"([0-9A-Fa-f]+)(?:[ \t]*;[ \t]*" + TOKEN
    + rb"(?:[ \t]*=[ \t]*(?:" + TOKEN + rb"|" + QUOTED_STRING + rb"))?)*"
)
TRAILER_FIELD = re.compile(rb"(" + TOKEN + rb"):[\t -~\x80-\xff]*")
FORBIDDEN_TRAILERS = {b"content-length", b"transfer-encoding", b"trailer", b"host"}
CONTROLS = {"good": [], "threshold": ["C3"], "upper_bound": ["C4"], "missing_input": ["C8"]}
EXIT_CODES = {"PASS": 0, "CANDIDATE_FAIL": 1, "TARGET_UNREACHABLE": 2, "GRADER_ERROR": 3}


class GradingError(Exception):
    """The run cannot establish a valid candidate verdict."""


class FramingError(HTTPException):
    """The received response cannot establish a complete exchange."""


class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_CODES["GRADER_ERROR"], f"GRADER_ERROR: {message}\n")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(source, destination):
    data = source.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return digest(data)


def snapshot_grader(bundle, authority):
    source = Path(__file__).resolve().parent
    retained = bundle / CLAIM_REF
    try:
        fixture_sha = snapshot(source / "cases.json", retained)
    except OSError as exc:
        authority.update(status="unavailable", detail=str(exc))
        raise GradingError("Required contract cases.json is unavailable") from exc

    authority["document_sha256"] = fixture_sha
    paths = ["grade.py", *(f"specimens/{name}.py" for name in CONTROLS)]
    if (source / "README.md").is_file():
        paths.append("README.md")
    manifest = [{"path": "cases.json", "sha256": fixture_sha}]
    manifest.extend(
        {"path": path, "sha256": snapshot(source / path, bundle / "grader" / path)}
        for path in paths
    )
    manifest.sort(key=lambda entry: entry["path"])
    encoded = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {"type": "sha256", "value": digest(encoded), "version": VERSION, "manifest": manifest}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON member {key!r}")
        result[key] = value
    return result


def load_cases(path, authority):
    try:
        document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        canonical = json.dumps(
            document, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
        observed_digest = digest(canonical)
        if observed_digest != APPROVED_FIXTURE_SHA256:
            raise ValueError(
                f"Fixture contract differs from approved {CONTRACT} (SHA-256 {observed_digest})"
            )
    except OSError as exc:
        authority.update(status="unavailable", detail=str(exc))
        raise GradingError("Retained contract cases.json is unavailable") from exc
    except (ValueError, RecursionError) as exc:
        authority.update(status="invalid", detail=str(exc))
        raise GradingError(f"Required contract cases.json is invalid: {exc}") from exc

    authority["status"] = "validated"
    return document["cases"]


def read_startup_port(stream, result):
    try:
        result.put(stream.readline(32))
    except OSError:
        result.put(b"")


def startup_port(process):
    result = Queue()
    reader = Thread(target=read_startup_port, args=(process.stdout, result), daemon=True)
    reader.start()
    try:
        line = result.get(timeout=STARTUP_SECONDS)
    except Empty:
        return None, "Startup deadline exceeded"
    if not re.fullmatch(rb"[1-9][0-9]{0,4}\r?\n", line) or int(line) > 65535:
        return None, f"Missing or invalid startup port (process exit code {process.poll()})"
    return int(line), None


def stop_process(process):
    try:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    finally:
        process.stdout.close()


def interrupt_socket(connection_socket):
    try:
        connection_socket.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def framing_line(stream, description):
    line = stream.readline(MAX_FRAMING_LINE_BYTES + 1)
    if len(line) > MAX_FRAMING_LINE_BYTES:
        raise FramingError(f"{description} exceeds line limit")
    if not line.endswith(b"\r\n"):
        raise FramingError(f"Missing CRLF at end of {description}")
    return line[:-2]


def read_trailers(stream):
    trailers = []
    size = 0
    while True:
        line = framing_line(stream, "chunked trailer section")
        size += len(line) + 2
        if size > MAX_TRAILER_BYTES:
            raise FramingError("Chunked trailer section exceeds limit")
        if not line:
            return trailers
        match = TRAILER_FIELD.fullmatch(line)
        if not match or match[1].lower() in FORBIDDEN_TRAILERS:
            raise FramingError("Invalid or forbidden chunked trailer field")
        name, value = line.split(b":", 1)
        trailers.append((name.decode("ascii"), value.strip(b" \t").decode("latin-1")))


def read_chunked_body(stream, body):
    while True:
        line = framing_line(stream, "chunk-size line")
        match = CHUNK_SIZE_LINE.fullmatch(line)
        if not match:
            raise FramingError("Invalid chunk size or extension")

        remaining = int(match[1], 16)
        if not remaining:
            return read_trailers(stream)
        if remaining > MAX_BODY_BYTES - len(body):
            raise FramingError("Response body exceeds limit")
        while remaining:
            data = stream.read1(min(8192, remaining))
            if not data:
                raise FramingError("HTTP response ended before declared chunk payload")
            body.extend(data)
            remaining -= len(data)
        if stream.read(2) != b"\r\n":
            raise FramingError("Missing or invalid CRLF after chunk payload")


def read_response_body(response, body, observed):
    codings = response.headers.get_all("Transfer-Encoding", [])
    if codings:
        if (
            len(codings) != 1 or codings[0].strip(" \t").lower() != "chunked"
            or "Content-Length" in response.headers
        ):
            raise FramingError("Unsupported or ambiguous Transfer-Encoding")
        # getresponse() has consumed only the status and headers. Consume the
        # buffered body directly, before http.client can discard framing bytes.
        trailers = read_chunked_body(response.fp, body)
        if trailers:
            observed["trailers"] = trailers
        return

    while len(body) <= MAX_BODY_BYTES:
        data = response.read1(MAX_BODY_BYTES + 1 - len(body))
        if not data:
            break
        body.extend(data)
    if len(body) > MAX_BODY_BYTES:
        raise FramingError("Response body exceeds limit")
    if response.length:
        raise FramingError("HTTP response ended before Content-Length")


def observe(port, path):
    deadline = monotonic() + CASE_SECONDS
    connection = HTTPConnection("127.0.0.1", port, timeout=CASE_SECONDS)
    try:
        connection.connect()
    except OSError as exc:
        connection.close()
        return {"transport_error": f"{type(exc).__name__}: {exc}"}

    # A socket timeout alone can restart on every successful read.
    timer = Timer(max(0, deadline - monotonic()), interrupt_socket, args=(connection.sock,))
    timer.daemon = True
    timer.start()
    observed = {}
    body = bytearray()
    try:
        connection.request("GET", path, headers={"Connection": "close"})
        with connection.getresponse() as response:
            observed.update(status=response.status, headers=response.getheaders())
            read_response_body(response, body, observed)
            if monotonic() >= deadline:
                raise FramingError("HTTP exchange deadline exceeded")
    except InvalidURL:
        raise
    except (OSError, HTTPException) as exc:
        observed["transport_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        timer.cancel()
        connection.close()

    if "transport_error" in observed:
        if body:
            observed["partial_body_base64"] = b64encode(body).decode("ascii")
        return observed
    try:
        decoded = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)
        json.dumps(decoded, allow_nan=False)
    except (ValueError, RecursionError) as exc:
        observed.update(
            body_error=f"Invalid JSON: {exc}", body=body.decode("utf-8", errors="replace"),
        )
    else:
        observed["json"] = decoded
    return observed


def evaluate_exchange(row, observed):
    row["observed"] = observed
    expected = row["expected"]
    if "status" in observed and observed["status"] != expected["status"]:
        row["disposition"] = "FAIL"
    elif "transport_error" in observed:
        row["disposition"] = "UNREACHABLE"
    elif "body_error" in observed or observed.get("json") != expected["json"]:
        row["disposition"] = "FAIL"
    else:
        row["disposition"] = "PASS"


def evaluate(script, cases, result):
    rows = [
        {
            "id": case["id"], "request": {"method": "GET", "path": case["path"]},
            "expected": {"status": case["status"], "json": case["json"]},
            "observed": None, "disposition": "UNATTEMPTED",
        }
        for case in cases
    ]
    result["cases"] = rows
    child_env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
    with TemporaryDirectory(prefix="w3-specimen-") as cwd:
        try:
            process = subprocess.Popen(
                [sys.executable, "-I", str(script)], cwd=cwd, env=child_env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise GradingError(f"Could not launch Python: {exc}") from exc

        try:
            port, startup_error = startup_port(process)
            if startup_error:
                result["startup_error"] = startup_error
            else:
                for row in rows:
                    observed = observe(port, row["request"]["path"])
                    evaluate_exchange(row, observed)
                    if "transport_error" in observed:
                        break
        finally:
            stop_process(process)

    failed = [row["id"] for row in rows if row["disposition"] == "FAIL"]
    complete = all(
        row["disposition"] in {"PASS", "FAIL"} and "transport_error" not in row["observed"]
        for row in rows
    )
    if failed:
        outcome = "CANDIDATE_FAIL"
    elif complete:
        outcome = "PASS"
    else:
        outcome = "TARGET_UNREACHABLE"
    result.update(outcome=outcome, failed_cases=failed, complete=complete)


def check_controls(bundle, cases, controls, manifest):
    identities = {entry["path"]: entry["sha256"] for entry in manifest}
    invalid = []
    for name, expected in CONTROLS.items():
        path = f"specimens/{name}.py"
        control = {
            "artifact_id": {"type": "sha256", "value": identities[path]},
            "specimen_ref": f"grader/{path}",
            "expected_failed_cases": expected,
        }
        controls[name] = control
        evaluate(bundle / "grader" / path, cases, control)
        control["valid"] = control["complete"] and control["failed_cases"] == expected
        if not control["valid"]:
            invalid.append(name)
    if invalid:
        raise GradingError(f"Unexpected control results: {', '.join(invalid)}")


def git_context(directory):
    def git(*args):
        result = subprocess.run(
            ["git", "-C", str(directory), *args], capture_output=True, text=True,
            check=True, timeout=2,
        )
        return result.stdout.strip()

    try:
        return {"head": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
    except (OSError, subprocess.SubprocessError):
        return None


def write_report(bundle, report):
    temporary = bundle / "report.json.tmp"
    temporary.write_text(
        json.dumps(report, indent=2, ensure_ascii=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(bundle / "report.json")


def main():
    parser = CommandParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("self-check").add_argument("--out", type=Path, required=True)
    grade = commands.add_parser("grade")
    grade.add_argument("--artifact", type=Path, required=True)
    grade.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    bundle = args.out.resolve()
    report = {
        "report_version": VERSION,
        "claim_ref": None,
        "authority": {"intended_claim_ref": CLAIM_REF, "status": "unvalidated"},
        "approved_fixture_sha256": APPROVED_FIXTURE_SHA256,
        "grader_id": None,
        "contract_version": CONTRACT,
        "artifact_id": None,
        "artifact_ref": None,
        "observation_ref": "report.json",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "invocation": [sys.executable, *sys.argv],
        "runtime": {
            "python": sys.version, "platform": platform.platform(),
            "address": "127.0.0.1", "startup_timeout_seconds": STARTUP_SECONDS,
            "case_timeout_seconds": CASE_SECONDS, "max_body_bytes": MAX_BODY_BYTES,
            "max_framing_line_bytes": MAX_FRAMING_LINE_BYTES, "max_trailer_bytes": MAX_TRAILER_BYTES,
        },
        "limitations": [
            "Evidence covers nine public examples in the recorded local conditions.",
            "Execution is limited to trusted, self-contained scripts.",
        ],
        "controls": {},
        "candidate": None,
    }
    try:
        bundle.mkdir(exist_ok=False, parents=True)
    except OSError as exc:
        print(f"GRADER_ERROR: could not create evidence directory: {exc}", file=sys.stderr)
        return EXIT_CODES["GRADER_ERROR"]

    try:
        report["grader_source"] = git_context(Path(__file__).resolve().parent)
        report["grader_id"] = snapshot_grader(bundle, report["authority"])
        cases = load_cases(bundle / CLAIM_REF, report["authority"])
        report["claim_ref"] = CLAIM_REF
        if args.command == "grade":
            if not args.artifact.is_file() or args.artifact.suffix.lower() != ".py":
                raise GradingError("Expected an existing Python script")
            report["candidate_source"] = git_context(args.artifact.resolve().parent)
            report["artifact_ref"] = "candidate/artifact.py"
            retained = bundle / report["artifact_ref"]
            report["artifact_id"] = {"type": "sha256", "value": snapshot(args.artifact, retained)}

        check_controls(bundle, cases, report["controls"], report["grader_id"]["manifest"])
        if args.command == "grade":
            report["candidate"] = candidate = {}
            evaluate(retained, cases, candidate)
            report["outcome"] = candidate["outcome"]
        else:
            report["outcome"] = "PASS"
    except (Exception, KeyboardInterrupt) as exc:
        report["outcome"] = "GRADER_ERROR"
        report["error"] = f"{type(exc).__name__}: {exc}"

    try:
        write_report(bundle, report)
    except (OSError, ValueError, RecursionError) as exc:
        print(f"GRADER_ERROR: could not write evidence: {exc}", file=sys.stderr)
        return EXIT_CODES["GRADER_ERROR"]
    print(f"{report['outcome']} {bundle / 'report.json'}")
    return EXIT_CODES[report["outcome"]]


if __name__ == "__main__":
    sys.exit(main())
