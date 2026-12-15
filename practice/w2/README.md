# W2-01 Reproducible Execution Pilot

This experimental local runner is for an authorized Builder executing the two
reviewed starter checks. The target must be a clean checkout of
`ZenoxXYZ/Generic-hackathon-starter-template` at
`3d39667a32ab2e9aa8b8fc93feacef271ccaf93c`. Use Git on the launcher PATH
and an approved, already provisioned Python interpreter with the starter's
declared dependencies. A virtual environment and a dedicated CI base
interpreter are both supported. Reports record the interpreter kind and
installed dependency versions. Use a separate, writable evidence location outside
the Git worktrees.

```powershell
& $python -B practice/w2/run_check.py starter.health --repo $target --evidence-dir $evidence
& $python -B practice/w2/run_check.py starter.sqlite-connect --repo $target --evidence-dir $evidence
& $python -B -m pytest -q -p no:cacheprovider practice/w2/test_run_check.py
```

The runner exports the pinned commit to a temporary directory and executes
fixed pytest arguments with a small child environment. Ignored checkout files
are absent from the export. It forces in-memory SQLite and disables pytest
plugin autoload. Use a trusted interpreter, dependencies, Git binary and
repository. This process setup supplies no OS-level network or filesystem
isolation.

Before pytest starts, a time-limited probe checks required distribution
metadata, imports pytest, HTTPX, FastAPI's TestClient, and SQLAlchemy, and
checks the public callables the two registered checks rely on. Missing
metadata, failed imports, and absent callables block execution with a
diagnostic. This is a readiness check for a trusted environment. It does
not authenticate installed packages or verify their complete integrity.

## Evidence and independent review

Each attempt that reaches evidence allocation gets a unique directory. Treat
`report.json` as the completion marker. `claim_ref` is the stable checked
claim and `observation_ref` points to an observation inside the bundle.
Schema version 2 records repository and full commit under `source`.
`artifact_id.type` is `sha256` and `artifact_id.value` is the SHA-256 of
`snapshot-manifest.json`. A run blocked before snapshot verification has
a null artifact ID. When no child starts, the observation points to the
report diagnostic itself. CLI argument errors exit before allocation.

The exporter reads raw blobs from the pinned Git tree, bypassing checkout
filters, line-ending conversion, and archive attributes. The pilot supports
regular non-executable files and rejects other Git file types. Immediately
before pytest, it compares the on-disk paths and content hashes against the
tree-derived inventory. The manifest is an array sorted by case-sensitive
relative path, using forward slashes. Each entry has `path`, `sha256`, and
`type` (`file`). Canonical encoding is compact ASCII JSON with keys sorted,
non-ASCII escaped, and no trailing newline.

To independently verify a bundle, enumerate the pinned commit with
`git ls-tree -r -z <sha>`, hash each raw blob from `git cat-file blob <oid>`
as binary, and serialize that inventory using the rules above. Compare it
byte-for-byte with the bundle-relative `snapshot_manifest` and compare its
SHA-256 with `artifact_id.value`. The manifest covers the source present
before pytest. Interpreter and dependency versions are recorded separately.

When present, `output.txt` combines stdout and stderr. Recompute its SHA-256
and compare it with `output.sha256` before citing it. Re-run the same approved
ID against the recorded revision with comparable recorded package versions and
compare the actual pytest result. Read the log to distinguish a pass from a
skip. W3 owns expectations and grading. W2 records process outcomes
`exited_zero`, `exited_nonzero`, `blocked`, `timed_out`, and `runner_error`.
The CLI exits zero only for a published `exited_zero` report.

Retain the complete directory and link its report from W1's workstream
**Current evidence** if accepted. A missing or mismatched log or source
identity leaves a claimed result unverified. Health evidence is in-process
only, and SQLite evidence covers connectivity only. Recorded dependency
versions help reproduce conditions where the starter's dependency ranges
permit drift.

