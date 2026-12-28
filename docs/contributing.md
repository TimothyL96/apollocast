# Contributing and verifying a change

Use Python 3.8+ and Git. Browser verification also needs Node 24+ and a Chromium-family browser. Follow [AGENTS.md](../AGENTS.md) for scope, approval and targeted reading.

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

## Keep each fact in one place

For a changed behavior, update the relevant user guide, link its owning module and fixtures in the [feature map](feature-map.md), and correct the [architecture](architecture.md) if a boundary moved. Use the [route matrix](harness-qualification.md) for operation support and [human verification](human-verification.md) for live or release decisions. Keep proposed product choices in the [product guide](product.md), external comparisons in the [research index](research-index.md) and unfinished delivery work in [TODO](../TODO.md). Preserve original IDs in historical records.

For a documentation change, check the [local links and command examples](verification/SKILL.md#5-documentation-and-delivery-sweep) and rerun the relevant [account-free journey](verification/SKILL.md#1-no-account-cli-journey). The [execution diagram](architecture.md) and [worked example](../examples/README.md#follow-a-correction-through-a-restart) should agree with the code even when a design study describes a larger target.

## Safe extension

Start from the existing [architecture](architecture.md) and [platform constraints](platform-support.md). A new harness or connector must describe its observed capabilities, version/route pin, identity and configuration source, exact scope and readiness, explicit approval and lifecycle, evidence and unknowns. Do not infer permission from discovery, credential availability, tool advertisement or an instruction. Extend the existing admission and evidence path; do not build an independent scheduler. Begin with inert local fixtures, negative/timeout tests and non-secret example configuration. Native process and live inference tests need separate deliberate authorization and route-specific qualification. A configured source or successful protocol advertisement does not prove effective model visibility or isolation.

Keep model/provider choices user-configured, example profiles generic and actual provider/model identifiers only in necessary attributed integration or observed evidence. Avoid weakening approval, scope, cancellation, evidence integrity or source-blind evaluation to get a test to pass. Check existing API mocks and browser selectors when changing a function signature or shared contract. See [native qualification](harness-qualification.md) and [graph design](collective-inference.md#541-configurable-architecture-contract-independent-graphs-and-channels).

## Refresh the illustrated workflow

Run both [disposable browser fixtures](verification/SKILL.md#3-browser-journey-and-capture) with `BUILDER_SCREENSHOT_DIR` and `OFFICE_SCREENSHOTS` pointing to a fresh capture directory. Use a supported Chromium executable in `BROWSER_BIN`. Inspect the full desktop and narrow frames for clipped controls, long paths, private values and visible browser or account details. Copy the reviewed PNGs referenced by [the workflow](workflow.md) into `docs/assets/workflow/` under their fixture names. Retain the whole viewport and update alt text and captions when the visible outcome changes. The Office example is synthetic. A screenshot cannot establish native access or billing.

## Review and deliver

Use the [verification recipe](verification/SKILL.md) for the compile-first order, focused tests, full regression, browser and delivery checks. Review fixtures and screenshots for privacy and portability. Use fictional data and distinguish observed screens from concept art. Never present a failed journey as evidence of success.

Follow the [handoff rules](../AGENTS.md#review-and-handoff). Record actual commands, counts, platform, base and blockers in the [audit ledger](project-history/apollo-audit-ledger.md). Put the rationale for changed decisions in the [decision log](project-history/apollo-decisions.md).
