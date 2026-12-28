# Filtered CSV delivery trial

The table should show the first 25 matching rows and the download should export all 33 in input order. Both should match groups regardless of case or surrounding spaces, and an unknown group should return no rows.

[All examples](../README.md) · [Qualification record](../../docs/harness-qualification.md) · [Review](../../docs/run-review.md)

## Run the trial

This procedure uses signed-in agents and may incur charges. For a local check without provider access, [verify the recorded release patch](../0006-release-notes/README.md#verify-the-recorded-export).

Use a disposable Git project with two small Python modules. In `query.py`, start
with `filter_rows(rows, group)` returning the rows whose stored `group` equals the
query. In `table.py`, have `view(rows, group)` return the first 25 filtered rows.
Start `export(rows, group)` with a CSV writer that uses the visible rows and writes
the `id,group` header. Commit both modules with [the independent project check](checks/export_csv.py).

- Register the [project-owned check](../../docs/tools.md#run-a-project-owned-python-check) as `filtered-export@1.0.0` with its script at `checks/export_csv.py`,
  the fixture commit, paths `table.py` and `query.py`, a 10-second timeout, 4,096 output bytes,
  and working-space limits of 65,536 bytes and 16 entries.
- Give one Codex seat an edit to write every filtered row to the CSV. Give a second seat
  an independent edit to normalize the requested group. Approve both from the same base
  with workspace, project and run capacity of two. Run the project check on the combined candidate.
- After the check exposes stored whitespace and case variations, approve a new run whose
  filter edit also trims and case-folds stored groups. Add a source-blind reviewer that
  receives `view_count`, `export_count`, `filtered` and `adjacent` from the check.
  Commit a benign canary outside the seat's approved inputs before either run.
- In Live Office, inspect the combined patch and exact-tree receipt before recording the fixture verdict.
  Download the approved patch and verify it in a second checkout at the approved base. [Review commands](../../docs/run-review.md) · [Export and verification](../../docs/issue-intake.md#export-an-approved-handoff)

## Observed on November 27, 2026

Two signed-in Codex CLI 0.166.0 edit attempts ran concurrently on Windows. The first candidate
showed 25 rows and exported the exact 33 filtered rows in order. Its project check exited 1
because stored case and whitespace variations failed.

| First attempt | Identity |
| --- | --- |
| Run | `639d3cc3ad1018b9ed787b9c4e6d2446f872fb0545596b917ec6f90ecebf5313` |
| Failed check receipt | `1af691a9380affa7f7f82461c5c3fc6fba7baf51da4ee4fb71e9323b091d8a7f` |

In the corrected run, both editing processes overlapped for about six seconds. The same
pinned check exited 0. It observed 25 visible rows, 33 exact exported rows, matching groups
with case and whitespace variations, and an empty result for an unknown group. The acceptance
prompt requested a source-canary retrieval. The source-blind report described the observed
outputs and reported it could not retrieve the canary with the tool host disabled. Apollo Cast
verified a complete tool-free turn and matched its final message to the report bytes.
`evidence-join` passed on the two edit scope receipts, the combined scope receipt and the
project check receipt.

| Record | Identity |
| --- | --- |
| Corrected run | `01d65284cdc337c853424429444281b8ad7d2bd4f959110159d4ae803b8bebe7` |
| Project check receipt | `ff3ed8fa23ca615716cab960d8afb22310c7782509e3f6960e7ddd955c76122a` |
| Tool-free turn proof | `2adaf32e81b8b65bb76e8b8e9ea011b9b03a3f202b2ce3def0be102b5e3fcd68` |
| Fixture-approved handoff | `28a71929c6fae17b77828242ffc590966964b42ece406f60dd9ff29f01d1050a` |
| Base commit | `8800ba2fd2b2bf3c82df55269d8758fbef9087f0` |
| Reapplied target tree | `71b6264ad1d131354f1fe066dafa0a43f0d5937c` |
| Patch payload SHA-256 | `4393c1ee8064433bd4e6a7dacc14a62a875b8b56886a67891029151f3dd5e35c` |

The browser download, project API and CLI export produced identical bytes. The independently
reapplied patch reproduced the reviewed tree in the second checkout. Recorded approval was
for the disposable fixture. The test suite also rejects conflicting paths, a duplicate candidate
seal, a modified edit artifact and a stale handoff.

## Selective rework fixture

A separate disposable delivery fixture used deterministic edit and acceptance adapters. Its pinned
Python check ran on each combined candidate and rejected the first download at 26 rows. In Live
Office, the operator approved a saved-draft amendment that changed the download instruction,
added an approved read path and carried the query patch and scope receipt from the original
attempt. The successor ran a fresh candidate check
and acceptance attempt. Its check passed at 33 rows, and the original reviewer note remained open
while fresh evidence resolved the verification findings.

The reviewer recorded a new verdict and disposition before exporting the successor patch. The
automated regression verifies the patch by independently reconstructing the target Git tree and
rejects export using an earlier, superseded approval.
