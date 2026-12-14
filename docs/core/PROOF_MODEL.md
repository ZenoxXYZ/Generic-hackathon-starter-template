# Proof Model

## Purpose

Plan evidence before implementation so that the artifact and the claim it
supports remain distinguishable.

## Minimum Winning Scope

The smallest scope that satisfies the central evaluation contract strongly
enough to make the challenge's primary claim demonstrable.

## Critical Proof Path

The shortest sequence of observable events or evidence that proves the
solution's central claim.

## Proof Package

The minimum collection of observable evidence required to demonstrate that the
solution satisfies the evaluation contract. It is not a universal checklist.

| Claim | Evidence | Location | Status | What It Does Not Prove |
| --- | --- | --- | --- | --- |
| TBD | TBD | TBD | TBD | TBD |

### Optional Evidence Record

Use this detail when a Reviewer needs to reconstruct a claim from the Proof
Package. Existing entries can keep their current format. Link to the record
from the relevant workstream's **Current evidence** field in `execute.md`.

- **Claim and authority.** State the claim and link its governing requirement or
  design decision. Reuse the claim reference when repeating verification.
- **Verification execution.** Record when and how the check ran, the exact
  source snapshot or artifact ID tested, the environment or conditions, the
  observed result, where to find the evidence, and the limits of that result.
  Use the same fields for tests, manual inspections, and measurements.

A Git commit SHA identifies committed source only. For a check run in a dirty
worktree, record the base commit and identify the worktree snapshot as the
tested source. Preserve or link to a diff or snapshot sufficient to reconstruct
what ran, including any untracked files used by the check.

To assess a claim about a particular revision or artifact, compare its identity
with the identity in the execution record and inspect the cited evidence. A
passing result for a different revision remains evidence for that revision.
If the evidence is missing, inaccessible, or tied to a different artifact,
leave the requested claim unverified and obtain evidence for the intended target.

#### Worked Example: Starter Health Check

- **Claim and authority.** The [starter guide](../starters/software-fastapi-postgres.md)
  defines `GET /` and its expected JSON response, `{"status":"ok"}`. The
  [endpoint implementation](../../backend/main.py) returns that body, and an
  independent run of the [focused test](../../tests/test_app.py) confirmed HTTP
  `200` and the JSON response through FastAPI's TestClient.
- **Verification performed.** On 2026-12-14 at 15:19:34 UTC, ran
  `python -m pytest -v -p no:cacheprovider tests/test_app.py::test_root_health_response`
  with the existing virtual environment.
- **Tested revision.** Clean checkout at `6a54e673afb1c5be1ba767f35b591085ee2dbb3c`.
- **Environment.** Local Windows, Python 3.14.5, pytest 8.4.2, in-process
  TestClient, and `DATABASE_URL=sqlite+pysqlite:///:memory:`.
- **Observed result and evidence location.** One test passed with one
  Starlette/httpx deprecation warning. The captured pytest output is below.
- **Limitation.** Local TestClient success does not establish deployed
  availability.

```text
tests/test_app.py::test_root_health_response PASSED                      [100%]
======================== 1 passed, 1 warning in 0.43s =========================
```

If a handoff cites this pass for a later commit, compare its full SHA with the
tested SHA above. A mismatch leaves the later commit unverified by this run.
If the test source is available and the output is missing, the source shows
what the test checks. The claim still needs an observed result.

For a manual measurement, the claim could cite an approved drawing and its
tolerance. The execution would identify the inspected specimen and drawing
revision, record the instrument, conditions, and measured value, link the
measurement sheet, and limit the result to that specimen and setup.

## Realization Boundary

Record the target real system, the hackathon realization, evidence available,
claims supported, and claims not supported. Simulation, mocks, synthetic data,
and prototypes must not silently masquerade as production or real-world
validation.

## Brief Example

```text
Target real system: physical railway environment
Hackathon realization: simulation with representative data
Supported claim: control logic demonstrated under simulation
Unsupported claim: production railway deployment validated
```

Product Build teams may continue to use MVP and Golden Path terminology in the
specialized guidance that already defines them.
