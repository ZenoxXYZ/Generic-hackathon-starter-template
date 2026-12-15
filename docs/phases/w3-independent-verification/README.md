# W3-01 Independent Verification Harness

## Original local implementation and evidence

**Status.** Review corrections are locally verified. Independent re-review is pending.
The uncommitted checkpoint is in `codex/w3-independent-verification-pilot`,
based on `3d39667a32ab2e9aa8b8fc93feacef271ccaf93c`.

[The practice contract](../../../verification/w3/README.md#approved-contract)
defines the claim. The standalone grader retains and hashes its input files,
checks the controls, then launches the retained candidate in a fresh process.
It observes HTTP exchanges over IPv4 loopback and compares them with the
literal fixtures. It writes an evidence bundle containing the inputs and
report. The bundle is the only persistent state this run creates.

The local evidence root is
`%USERPROFILE%\.codex\visualizations\2026\12\14\01a2753d-7afd-7c43-bdf1-e41f65cdc487\w3-01`.
Within that directory, `self-check/report.json` records self-verification,
`candidate-*/report.json` records the four individual grades,
`timeout-*/report.json` records manual timeout trials, and `focused/` holds
the pytest evidence bundles, including replay and identity trials.

| Specimen | Self-check observation and direct grade | Failed case |
| --- | --- | --- |
| Known-good | PASS, nine passes | None |
| Threshold | CANDIDATE_FAIL, eight passes | C3 |
| Upper bound | CANDIDATE_FAIL, eight passes | C4 |
| Missing input | CANDIDATE_FAIL, eight passes | C8 |

Self-check returned PASS because each control produced exactly its required
result. Duplicate fixtures and an ineffective control returned GRADER_ERROR.
Startup exit, startup timeout, exchange timeout, and a disconnect before
any mismatch returned TARGET_UNREACHABLE. Invalid JSON and HTTP 500 returned
CANDIDATE_FAIL. A disconnect after the C1 mismatch preserved that failure
and left later cases unattempted.

The known-good candidate SHA-256 is
`67b8ad692008f834f0b8a1c73fe9c282b2194bb6cde29cef35e0cfe11f56dff7`.
The grader SHA-256 is
`285e065238259b110ecdddc3431a753fb00470f7e600f234e106ecb74b649930`.
Replay preserved both identities and the case decisions. Appending one byte
to the candidate changed only candidate identity. Adding fixture whitespace
changed only grader identity and preserved the case decisions.

On Windows with Python 3.14.5, the standalone CLI checks passed as above.
`python -m pytest -q -p no:cacheprovider --basetemp <evidence-root>/focused tests/test_w3_harness.py`
passed 13 tests with a fresh output path. With
`DATABASE_URL=sqlite+pysqlite:///:memory:`,
`python -m pytest -q -p no:cacheprovider` passed 19 tests and reported two
deprecation warnings from the starter's FastAPI TestClient dependencies.
Ubuntu, Python 3.12, the PostgreSQL CI path, and remote services were outside
the observed conditions.

## Independent review

Start from the identified local checkout and compare the nine fixture rows
with the [approved contract](../../../verification/w3/README.md#approved-contract).
Run `self-check` and the four `grade` invocations into fresh directories.
Confirm the exact failed case sets, inspect the error and timeout reports,
and rerun the focused suite with a fresh pytest temporary directory. Rehash
the retained inputs and replay the known-good bundle using the
[standalone instructions](../../../verification/w3/README.md#replaying-an-observation).
Limit the verdict to the nine public examples and the identified artifacts.
The pilot executes trusted Python specimens and provides no sandbox for
untrusted code.


## Earlier independent review corrections

The Reviewer blocked W3-01 on two P1 findings and one P2 finding. The
before-and-after bundles are in
`%USERPROFILE%\.codex\visualizations\2026\12\14\01a2753d-7afd-7c43-bdf1-e41f65cdc487\w3-01-corrections`.

| Finding | Original reproduction | Corrected retest |
| --- | --- | --- |
| W3-01-BUG-01 | Fixture shape checks accepted C1 changed to score 1. A candidate that rejects score 0 passed. | The complete canonical fixture digest differs from the approved pin. The run exits 3 before controls or candidate execution and publishes no resolved claim. |
| W3-01-BUG-02 | HTTP 500 followed by truncation became TARGET_UNREACHABLE. The status and partial body disappeared. | Both truncation trials retain the status, headers, five body bytes, and transport error. HTTP 500 returns CANDIDATE_FAIL for C1. HTTP 200 returns TARGET_UNREACHABLE with no failed case. |
| W3-01-BUG-03 | A missing contract README returned GRADER_ERROR with a dangling claim reference. | The report records the intended reference and an unavailable authority with its diagnostic. The resolved claim reference is null. An altered authority section is reported invalid. |

The fixtures and specimens retain their original bytes. The canonical
fixture SHA-256 is
`bdc4d61b352bf62468e864bd5873df8f67f7d3eeb833814567ed1a5965ab8030`.
The corrected grader SHA-256 is
`b35a2fe228e9db7932b10a7425d85ec968d2e8989f8be28fc58196948b819189`.
All four retained candidate and grader hashes were recomputed from the
bundles. The self-check observed nine passes for good and exactly C3, C4,
and C8 as the respective mutant failures. Manual timeout retests returned
TARGET_UNREACHABLE. A disposable specimen reported its PID in a response
header, and a Windows process check confirmed the PID was absent after
grading. The final report existed without a temporary report file.

The corrected focused suite passed 19 tests. The full suite passed 25
tests with isolated SQLite and the two starter TestClient deprecation
warnings. An initial replay assertion compared the live HTTP Date header.
The rerun compared retained observations with only that header excluded.

For re-review, inspect the before and after reports for fixture drift,
both truncation cases, and missing authority. Compare both pins with the
approved contract and rerun the focused suite with a fresh evidence root.
Replay the corrected retained bundle. Compare observed status, content,
and verdict across runs. The captured HTTP Date reflects each execution.


## Third correction cycle

Independent re-review blocked the earlier implementation on BUG-03 and
BUG-04. Before-and-after reports and the final focused evidence are in
`%USERPROFILE%\.codex\visualizations\2026\12\14\01a2753d-7afd-7c43-bdf1-e41f65cdc487\w3-01-third-correction`.

- **BUG-03.** A heading at another level could capture the Markdown
  anchor, and a fenced section could pass text extraction without
  rendering an anchor at all. Both reproductions returned PASS with the
  old Markdown reference. Both corrected runs passed with the claim
  resolved to the semantically verified `grader/cases.json`.
  Missing, malformed, and altered fixtures returned GRADER_ERROR
  before evaluating any control or candidate. Report version 3 retains
  the W1/W2 fields and adds the verified file's exact byte digest to
  authority metadata. The README is optional explanatory documentation.
- **BUG-04.** The chunk decoder raised IncompleteRead while reading a
  terminator. The earlier grader appended the exception's partial
  framing bytes to the decoded body. The corrected grader retains only
  the body bytes the decoder returned successfully. The truncated
  payload retained `abc`. The truncated terminator retained
  `abcde` without the trailing carriage return. HTTP status,
  headers, and the transport error remain in the observation.

The fixtures and all four specimens retain their original bytes. The
canonical fixture pin is unchanged. The exact authority file SHA-256 is
`7851dd3468e2275fb9c300ce560011192bc55f43d638d8e6ab9b11732dd659fc`.
The grader manifest SHA-256 for the normal runs is
`c1e8e64bc9742de1591cfd14b539624915cd4b1d5753a8a351a78090322ecf16`.
The pin checks integrity relative to trusted grader source. The manifest
identifies the inputs used. Authenticating changes to the pin or contract
requires human review or an independently trusted approval record. A
new contract version requires explicit Supervisor approval.

The standalone self-check and four direct grades matched their expected
outcomes. Both timeout retests returned TARGET_UNREACHABLE. The cleanup
witness process was absent after grading, and the final report was
published. With isolated SQLite on Windows and Python 3.14.5, the focused
suite passed 25 tests and the full suite passed 31 tests with two starter
dependency deprecation warnings. Bundle relocation, replay, and byte-level
and semantic identity checks passed in the focused suite.

For independent re-review, compare the named before and after reports,
then run the focused suite into a new evidence directory. Resolve the
claim path from inside a relocated bundle, recompute the file and
canonical digests, and replay the retained inputs. Inspect both chunked
reports for the decoded bytes and verify that the wrong-status
regression remains a candidate failure. Confirm the good control passes
all nine cases and the mutants fail exactly C3, C4, and C8.


## Fourth correction cycle

**W3-01-BUG-05.** Both disposable reproductions returned PASS on all nine
cases before the fix. One sent a zero-size chunk followed by EOF without
the final empty line. The other replaced the CRLF after chunk data with
`XX`. On Python 3.14.5, `http.client` discarded two bytes
after each data chunk without inspecting them and accepted EOF while
reading the trailer section.

The grader keeps standard-library status and header parsing. It reads
chunked body framing from the same buffered stream before the library
decodes it, checking sizes, extensions, payload lengths, exact separators,
and the complete trailer section. A framing failure preserves the
observed status, headers, decoded bytes, and diagnostic. The next case
remains unattempted. Body and trailer limits are 64 KiB each, framing
lines are limited to 8 KiB, and the exchange deadline is two seconds.
Full HTTP conformance, chained transfer codings, and production services
are outside this loopback pilot.

| Framing matrix | Result |
| --- | --- |
| Complete chunked, multi-chunk, quoted extension, complete trailers, ordinary non-chunked | PASS with expected JSON |
| Missing final line, bad separator, or missing zero chunk | TARGET_UNREACHABLE with HTTP 200 and decoded JSON bytes retained |
| Truncated payload or terminator | TARGET_UNREACHABLE with only decoded bytes retained |
| Malformed size or extension | TARGET_UNREACHABLE with no decoded bytes |
| Incomplete or malformed trailers | TARGET_UNREACHABLE with HTTP 200 and decoded bytes retained |
| Fully framed empty entity | CANDIDATE_FAIL because the contract requires JSON |
| HTTP 500 followed by invalid chunk framing | CANDIDATE_FAIL for C1 with the framing diagnostic also retained |
| Ordinary truncated Content-Length response | TARGET_UNREACHABLE with HTTP 200, CANDIDATE_FAIL with HTTP 500 |

The before-and-after reports and pytest bundles are in
`%USERPROFILE%\.codex\visualizations\2026\12\14\01a2753d-7afd-7c43-bdf1-e41f65cdc487\w3-01-fourth-correction`.
Both corrected reproductions returned exit 2. Their C1 observations
retained HTTP 200 and the bytes of `{"band": "low"}`. The diagnostics
respectively identified the missing trailer CRLF and the invalid
chunk-data separator. Self-check and all four direct grades produced
the approved result sets. The two timeout retests returned exit 2.
A process check confirmed child cleanup and the final report was
published.

On Windows 11 and Python 3.14.5, the focused command
`python -m pytest -q -p no:cacheprovider --basetemp <fresh-evidence-dir> tests/test_w3_harness.py`
passed 37 tests. The full command
`python -m pytest -q -p no:cacheprovider` passed 43 tests with
isolated in-memory SQLite and two starter dependency deprecation warnings.
The first test pass exposed a specimen error that forced HTTP 200 on
all fixture inputs, including the required HTTP 400 cases. The positive
specimens now preserve the original contract status.
Bundle relocation and retained-input replay preserved the authority,
candidate, grader identities, and decisions. The canonical fixture pin,
retained fixture file, and candidate digests are unchanged. The grader
manifest digest is
`9b7979413d647430590668aa649dc5b589fd35b7a31c3152c0e89f6e94a2b027`.

For independent re-review, rerun the two disposable reproduction
specimens and the focused suite into fresh evidence directories.
Inspect C1 for both the transport diagnosis and the correct partial
decoded bytes. Confirm that wrong status still yields a behavioral
failure and that moved bundles retain a resolvable, verifiable authority
file. Independently recompute the manifest and candidate SHA-256 values
before replaying the retained inputs.
