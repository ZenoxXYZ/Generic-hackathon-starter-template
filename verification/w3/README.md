# Independent verification pilot

## Approved contract

The `score-band/v1` practice API accepts `GET /band?score=N`. A canonical
score matches the ASCII pattern `0|[1-9][0-9]*` and is at most 100.
Scores 0 through 49 return HTTP 200 and `{"band":"low"}`. Scores 50 through
100 return HTTP 200 and `{"band":"high"}`. Missing, malformed, noncanonical,
or out-of-range values return HTTP 400 and `{"error":"invalid_score"}`.
Other routes, methods, and duplicate query parameters are outside this pilot.

`cases.json` records nine literal examples derived from this contract. The
grader compares HTTP status and the decoded JSON object. Whitespace and
object member order are immaterial. The control specimens serve responses
under the same protocol as any other candidate.

## Frozen authority and fixtures

The grader pins the SHA-256 of the complete approved fixture document
serialized as compact UTF-8 JSON with sorted object keys. JSON whitespace
and object key order preserve the contract identity. Case order, requests,
and expected results are covered by the pin. The separate grader manifest
hashes the exact fixture file bytes, so formatting changes still change
grader identity.

The retained fixture is the machine-readable authority. Its bundle-relative
path is the published claim reference. This README explains the pilot and
is optional. When present, its bytes are retained and listed in the manifest
as documentation.

The local pin checks the fixture against the trusted grader source. The
manifest identifies the actual grader inputs. Neither hash independently
authenticates Supervisor authorization. Human review or an independently
trusted approval record is required to authenticate changes to the fixture
and pin. Any new contract version requires explicit approval.

## Running locally

Run with Python 3.12 or newer using the standard library. Supply a new
output directory for each invocation.

```text
python verification/w3/grade.py self-check --out <new-directory>
python verification/w3/grade.py grade --artifact <script.py> --out <new-directory>
```

A specimen is a trusted, self-contained Python script. It binds an HTTP
server to IPv4 loopback on port 0, prints the chosen port as one flushed
decimal line to stdout, then serves requests. The grader launches it in an
isolated Python process with a disposable working directory. Startup and
HTTP exchanges have deadlines of five and two seconds respectively.
The grader connects directly to loopback. The process boundary gives no
security containment for untrusted code.

Every run checks the known-good specimen and three planted defects. A
successful control run requires all nine observations from each specimen
and precisely the expected failed case IDs. Exit codes are 0 for PASS, 1
for CANDIDATE_FAIL, 2 for TARGET_UNREACHABLE, and 3 for GRADER_ERROR. An HTTP
contract mismatch remains a candidate failure if a later exchange loses
contact. Truncated exchanges retain the received status, headers, partial
decoded body bytes as Base64, and transport diagnostic. For a broken chunked
transfer, only entity-body bytes already returned by the decoder are
included. Ambiguous bytes reported by the framing error are omitted. A wrong status establishes
a failure even when the body is incomplete. A matching status with an
incomplete body leaves the case unreachable. A broken control or grading
setup produces GRADER_ERROR.

## HTTP framing for the loopback pilot

The standard library reads the response status and headers. For a single
chunked transfer coding, the grader validates the raw chunk frame from the
buffered body stream. A complete exchange requires a valid hexadecimal size
and extension syntax, the declared bytes followed by CRLF for every data
chunk, a zero-size chunk, and a trailer section terminated by an empty CRLF
line. Permitted trailers are reported separately and have no effect on the
JSON comparison. Framing and routing fields such as Content-Length and Host
are rejected in trailers. Other transfer codings and a combination of
chunked coding and Content-Length are outside this pilot.

The grader limits decoded payload and aggregate trailer bytes to 64 KiB
each, each chunk-size or trailer line to 8 KiB, and each exchange to two
seconds. Incomplete framing retains the decoded bytes observed so far and
a transport diagnostic. A wrong status already received still establishes
a candidate failure. With an expected status and incomplete framing, the
case is unreachable. A complete empty entity is still evaluated against
the required JSON response.

## Replaying an observation

Keep the output directory together. `report.json` records the W1 claim,
method, identities, environment, result, and limitations. Evidence references
are bundle-relative. Candidate identity is the SHA-256 of
`candidate/artifact.py`. Grader identity is the SHA-256 of the sorted manifest
of grader input paths and content digests, serialized as compact UTF-8 JSON.
The retained grader includes the fixtures, the specimens, and this brief if present.

From the bundle directory, rerun with a fresh output location.

```text
python grader/grade.py self-check --out <new-directory>
python grader/grade.py grade --artifact candidate/artifact.py --out <new-directory>
```

The shared W1/W2 fields are `claim_ref`, `artifact_id` (type and value),
and `observation_ref`. Report version 3 keeps those fields and publishes
`grader/cases.json` as a bundle-relative file path without a fragment.
The reference is null until the retained file validates. Authority metadata
records its intended path, validation status, and exact file digest when
available. The report carries the contract version and approved semantic
fixture digest separately. W3 computes the verdict from its own HTTP exchanges.
The evidence covers the nine public examples under the recorded local
conditions. It provides no coverage claim beyond those examples.
