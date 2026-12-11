---
name: apollo-runtime-verification
description: Verify Apollo Cast changes with the actual local CLI and UI, disposable fixtures, exact approval/evidence assertions, and honest qualification records.
---

# Runtime verification

Repository-local recipe for maintainers and coding agents. It is not automatically loaded into a native harness and grants no permissions. Start at the repository root, review [feature map](../feature-map.md), [contributor guide](../contributing.md), [TODO](../../TODO.md) and the last [audit checkpoint](../project-history/apollo-audit-ledger.md). Select the changed feature and preserve its invariants. These commands are no-paid fixture checks; do not substitute a user's project or native credentials.

## 1. No-account CLI journey

Run (use `python3` or `py -3` if needed):

```sh
python -I -B -m unittest discover -s tests -p test_baseline_journey.py -v
```

The test creates isolated Git projects and redirects only the per-account registry path in a test bootstrap; it calls the real `orchestrate.py` main and production scheduler, not a second runtime. The CLI exercise must show that doctor and preview create neither the fixture workspace state nor its redirected account registry, workspace preparation is idempotent, the shipped sample produces the expected three identities, unapproved execution and changed digest are refused, approval alone has zero attempts, Start completes one attempt, a stored receipt matches its original evidence, repeat invocation does not add work, and the original Git tree is unchanged. The recorded release example must reproduce the exact approved base and target tree, pass independent output checks, and reject a wrong base. Temporary directories are removed by the test. [Example walkthrough](../../examples/README.md).

For a manual user journey in a disposable prepared checkout, invoke `doctor`, `prepare --select workspace`, review and repeat with `--apply`, then `ui --open` as in the [quick start](../../README.md#quick-start). This normal invocation uses the real account-local registry; do not remove that registry as part of cleanup. Stop the local server after inspection, keep or remove only the chosen disposable project, and note whether actual account state was written. For fixture-only evidence, prefer the isolated automated case above.

## 2. Targeted and full regression

```sh
python -I -B -m unittest discover -s tests -p 'test_foundation*.py' -v
python -I -B -m unittest discover -s tests -p test_run_api.py -v
python -I -B -m unittest discover -s tests -p test_quorum.py -v
python -I -B -m unittest discover -s tests -p test_managed_collective.py -v
python -I -B -m unittest discover -s tests -p test_collective_runs.py -v
python -I -B -m unittest discover -s tests -p test_collective_integrated.py -v
python -I -B -m unittest discover -s tests -p test_research.py -v
python -I -B -m unittest discover -s tests -p test_optimization.py -v
python -I -m compileall -q orchestrate.py issue_intake run_engine team_builder tool_catalog examples tests
python -I -B -m unittest discover -s tests -v
node --test tests/journey.test.mjs tests/graph-editor.test.mjs
```

Run the feature-specific test modules linked from the map for changes that touch permissions, drift, recovery, native protocol, context, or handoff. The full Python suite includes the example tests, API signature compatibility, scheduler and review, deferred managed request/reply, report ballots, workflow generation, fresh actions, optional quorum and preapproved request slots. Verify early continuation before the late member settles, mandatory-prerequisite failure, declined slots, unknown/duplicate requests, exact selection and excluded-result memory/trace, and tamper refusal. Cover optional group concurrency and nonstarvation, exact withdrawal admission and replay, active-slot cancellation intent/replay, result races, unchanged thresholds, unconfirmed-exit recovery and supervised local descendant cleanup, stale readiness races, mandatory threshold retention, verified same-tree check conflicts (including exclusion and tamper), deadline expiry at admission, retained late results, multiple frozen request rounds, per-recipient addressed text, nested private team summaries and two observer scopes, automatic settled-leaf retry and protected-capacity/cooldown holds. Cover nested ancestor claim/concurrency constraints, root-to-child-to-grandchild allowance, exact combined collection/approval, shared sibling capacity, active and cumulative claim evidence tampering, distinct conditional observer thresholds without extra disclosure, and all four one-shot adaptive report actions with unchanged origin failure. Also cover chained conditional report stages, distinct-subject thresholds and vetoes, exact proposal-bound council advice (support/oppose/abstain/invalid/missing), supervisory scope, prompt proof tampering, and typed addressed responses including complementary second rounds, invalid binding and excluded-response lookup (`test_adaptive_workflows.py`, `test_typed_replies.py`). Cover reviewed runtime-authored questions and multi-target pinned child templates, exact per-recipient exposure and replay/quota refusal, fresh exact-tree distinguishing-check matrices and tamper refusal, independent profile composition, portable workflow execution and alternating failure holds (`test_collective_integrated.py`). Run `python -m unittest -v tests.test_collective_g08` for opt-in composition and independent population limits, exact typed availability selection and exclusion/tamper refusal, known-zero versus missing resource pressure, planned/observed graph metadata, and failed-candidate recovery through a fresh exact protected-check plan with stale checkpoint refusal. Verify G07 historical claim and uncertain-exit replay on all bounded contracts, managed subtree accounting, known zero versus missing token fields, admission timing coverage, scoped memory catalog/load and stale dependency rejection, exact journal-prefix retry, v2 local trial manifest replay and valid-task/invalid-mechanism faults. Verify G09 exact registry/experiment registration, protected scope, clean independent cell plans, bounded reservation, actual local check receipts, missingness, task-clustered uncertainty, protected retained comparison without launch, replay and sanitized export/profile reuse. Cover multi-arm missing-data bounds, known-zero admission timing, strict complete-block screening (unselected cells unstarted), source supersession, equal-cap refusal, retained-claim tampering and transitive composition copy/retirement refusal. Verify G10 with actual registry dispatch evidence, fresh strategy eligibility, unknown and retired-profile fallback, task-cluster rather than repeat counts, independent split/effect threshold, declared utility and bounded search, positive/negative/insufficient synthetic promotion gates, exact approval/rollback and non-installing procedure review. Separate fixture replay from native intelligence or observed superiority. The Research Lab browser smoke is not qualified by Node syntax tests. Verify targeted, observer and structured-restart review proofs against actual executed inputs; do not substitute a successful dispatch for a valid handoff. Match CI order: compile first and leave generated bytecode caches in place for discovery. The recorded release fixture copies its exact source manifest, not generated directory entries. Record the final exit status, passed/skipped/failed counts and actual platform; distinguish a timed-out or interrupted run from a pass. Node projection tests are not browser evidence. CI schedules the Python matrix on macOS/Linux/Windows and rendered Chrome on macOS/Linux, Edge on Windows; wait for actual runner results before claiming qualification. These commands use local fixtures; a test that needs a particular platform can legitimately skip. Do not lower safety gates or claim a skipped platform was qualified.

## 3. Browser journey and capture

With Node 24+, Python, Git and a local Chromium/Chrome/Edge executable, set `BROWSER_BIN` in the launching shell (e.g. `export BROWSER_BIN=/absolute/path/to/browser` on macOS/Linux, `$env:BROWSER_BIN = 'C:\path\to\msedge.exe'` in PowerShell). Optional `PYTHON_BIN` selects the Python executable. See [environment reference](../../.env.example).

```sh
node tests/builder-browser.mjs
node tests/office-browser.mjs
```

Use the actual launched loopback UI and stable controls: `#guided-first` or `#guided-new`, `#guided-mode`, `#guided-outcome`, `#guided-create`, `#execution-preview`, `.execution-office`, `#plan-dialog`, `[data-control=start]`, `#run-state`, `#view-dependencies`. The suite checks setup/inventory, source consent, team/profile edits, saved draft preview, explicit approval and Start, receipt/replay and reviewed export on fictional fixtures. Verify changed labels/selectors against source before editing tests. Do not count a DevTools handshake, static page, login or organization-block page as an application pass. Check keyboard/focus, narrow layout and accessible status text for changed UI; a visual screenshot alone is not a behavioral check. The scripts shut down browser/server and remove their own fixture directories. If a failure prevents cleanup, preserve the error and remove only that test's identified temporary root after processes exit.

Optional `BUILDER_SCREENSHOT_DIR`, `PROJECT_SCREENSHOT_DIR`, `OFFICE_SCREENSHOTS` point to disposable output directories; only publish inspected fictional captures after the corresponding application assertions pass. Include actual workflow, fixture status, platform and revision in captions. Never bypass browser/network restrictions or use a private browser profile for this sweep. If browser startup or loopback is blocked, record the failed stage, not a pass. [Live Office verification](../live-office.md#browser-verification).

## 4. Native and security qualification

Fixtures are not native policy or provider evidence. Use [harness qualification](../harness-qualification.md) and [local delegation](../local-delegation.md) for a separately approved disposable native trial. Before any real process/probe/inference, identify exact executable, version, route, scope, permissions, account and cost authorization. Test denied/expired/stale grants, protected instructions, actual exposure, cancellation, unknown coverage and independent receipts; preserve failures. Do not contact an endpoint or write native settings merely for a regression sweep. No real provider request or permanent native configuration change is authorized by this recipe.

## 5. Evidence and teardown

Record base, final revision (or precommit tree), commands, exit, counts, relevant receipts/tree IDs from public fixtures, actual browser assertion stage, and all skipped/blocked routes. Review final changes, whitespace, documentation links, acceptance lines and check states. Keep raw sensitive inputs and credentials out of logs and screenshots. Update TODO and both history trackers with actual results, then verify incremental patch and milestone ZIP from an independent baseline. Do not push or proceed to the next batch without approval.
