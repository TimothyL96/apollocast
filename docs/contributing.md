# Contributing and verifying a change

Apollo Cast is a local Python (3.8+) and browser application. Git is required for committed-source checks and delivery. Node 24+ and an installed Chromium-family browser are needed for the browser verification suites, not the ordinary local-check workflow. No additional service or package installation is required for the basic Python suite. Use the [feature map](feature-map.md) to locate relevant code and verification. Coding agents should first follow the root [AGENTS.md](../AGENTS.md) reading order and batch/acceptance rules. All G01-G11 have implementation checkpoints; use the [active closure sequence](../TODO.md#post-g11-closure-sequence) and original criteria rather than a historical next-batch statement. An authorized closure includes its internal packets; missing applicable authority/route prerequisites must be recorded and resolved under their owning criteria before enabling dependent work.

## Repository boundaries

| Path | Responsibility |
| --- | --- |
| `orchestrate.py`, `harness_discovery.py` | CLI entry points, preparation and discovery. |
| `team_builder/` | Project-scoped assignments, profiles, guidance, inventory, drafts and loopback API. |
| `team_builder/web/` | Setup, guided configuration, Live Office, trace, evidence and review presentation. |
| `run_engine/` | Frozen plan, authority, native adapters, local admission, scheduling, process lifecycle, evidence, context and reviewed delivery. |
| `tool_catalog/` | Versioned deterministic checks, grants and receipts. |
| `issue_intake/` | Reviewed issue-source snapshots. |
| `examples/`, `tests/` | Reproducible public fixtures, local tests and explicit historical qualification. |
| `docs/`, `TODO.md` | Current guides, scientific design references, decisions, audit and one implementation backlog. |

## Safe extension

Start from the existing [architecture](architecture.md) and [platform constraints](platform-support.md). A new harness or connector must describe its observed capabilities, version/route pin, identity and configuration source, exact scope and readiness, explicit approval and lifecycle, evidence and unknowns. Do not infer permission from discovery, credential availability, tool advertisement or an instruction. Extend the existing admission and evidence path; do not build an independent scheduler. Begin with inert local fixtures, negative/timeout tests and non-secret example configuration. Native process and live inference tests need separate deliberate authorization and route-specific qualification. A configured source or successful protocol advertisement does not prove effective model visibility or isolation.

Keep model/provider choices user-configured, example profiles generic and actual provider/model identifiers only in necessary attributed integration or observed evidence. Avoid weakening approval, scope, cancellation, evidence integrity or source-blind evaluation to get a test to pass. Check existing API mocks and browser selectors when changing a function signature or shared contract. See [native qualification](harness-qualification.md) and [graph design](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels).

## Refresh the illustrated workflow

Run both [disposable browser fixtures](verification/SKILL.md#3-browser-journey-and-capture) with `BUILDER_SCREENSHOT_DIR` and `OFFICE_SCREENSHOTS` pointing to a fresh capture directory. Use a supported Chromium executable in `BROWSER_BIN`. Inspect the full desktop and narrow frames for clipped controls, long paths, private values and visible browser or account details. Copy the reviewed PNGs referenced by [the workflow](workflow.md) into `docs/assets/workflow/` under their fixture names. Retain the whole viewport and update alt text and captions when the visible outcome changes. The Office example is synthetic. A screenshot cannot establish native access or billing.

## Review and deliver

Run `python -I -B tests/verify.py --pattern test_<feature>.py` for changed paths (replace the pattern with the actual test filename), then `python -I -B tests/verify.py` for the full feasible compile-first regression. The [verification recipe](verification/SKILL.md) lists the additional Node, rendered browser, link and delivery checks. A compile error, empty test selection, test failure or interrupted run is not a pass. Inspect the final diff including test fixtures and guides, compare acceptance IDs/check states, and retain any failures, skips and unverified native/browser conditions. For screenshots, capture only fictional fixture data, use the suite's existing capture settings, review each capture for private data and distinguish observed product screens from concept art. Do not publish a screenshot from a blocked or failed journey as proof of functionality.

Record actual commands, counts, platform, base and remaining blockers in the [audit ledger](project-history/apollo-audit-ledger.md) and decisions in the [decision log](project-history/apollo-decisions.md); update [TODO](../TODO.md) without deleting open acceptance requirements. For an approved implementation batch, commit locally unless the user explicitly requests uncommitted work, and verify any incremental patch against a clean copy of its exact base. Reproduce the target Git tree and check a milestone archive separately. An unrelated remote commit ID is not a patch-base guarantee. No push, live trial, native mutation or publication is implied by a local verification pass.
