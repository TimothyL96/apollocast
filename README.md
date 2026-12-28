# Apollo Cast

**Give a coding task to one agent or a team. See what changed, what passed and what still needs your decision.**

Apollo Cast is a local orchestration harness for Git projects. It keeps the goal, corrections and evidence together across attempts. Start with one owner, add a specialist when you need one, and inspect the proposed patch before accepting it. You can use the browser or the command line.

[Quick start](#quick-start) · [Illustrated tour](docs/workflow.md) · [Examples](examples/README.md) · [Guides](docs/README.md) · [Product direction](docs/product.md) · [License](LICENSE)

<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/design/task-outcomes-compact.svg">
  <img src="docs/assets/design/task-outcomes.svg" alt="A correction to the retry limit leads to two outcomes, a checked change and a separate reply to the original question.">
</picture>

*Follow this [restart and review example](examples/README.md#follow-a-correction-through-a-restart) with a simulated model and a real local check.*

## Quick start

You need Git, Python 3.8 or later and a browser. **The first check needs no model, key or sign-in.** Run these commands from the Apollo Cast checkout. On Windows you can replace `python3` with `py -3` or `python`.

<details>
<summary>Get a copy with Git</summary>

```sh
git clone https://github.com/TimothyL96/apollocast.git apollo-cast
cd apollo-cast
```

</details>

```sh
python3 -I orchestrate.py doctor
python3 -I orchestrate.py prepare --select workspace
```

Inspect the proposed paths. If they are right, create the local workspace and open the editor.

```sh
python3 -I orchestrate.py prepare --select workspace --apply
python3 -I orchestrate.py ui --open
```

Keep the terminal open. In **Setup**, choose **Try a sample**. If an assignment is already open, choose **New goal** first.

1. Keep **Checks only**. Choose **Plan tasks**, then **Preview plan**.
2. Choose **Review plan in Live Office**. Confirm the file and three expected IDs. Approve the plan. It should still have **zero attempts**.
3. Choose **Start** and confirm. Open the receipt in **Recent activity**. Look for `m01`, `m02` and `m03` exactly once each.

[See the receipt](docs/workflow.md#4-live-office) · [Run without the browser](examples/README.md#run-the-first-check-headlessly) · [Prepare another Git project](docs/user-guide.md#set-up-a-project) · [Resolve a blocker](docs/readiness.md)

## Why Apollo?

“Set the retry limit to two. Why is three no longer correct?” A passing test can confirm the number and still leave the question unanswered. Apollo tracks the work and the reply separately. If you change the requirement after review, a previous approval cannot justify exporting the old patch as the new solution.

- **Change course.** [Steer or queue a follow-up](docs/workflow.md#follow-ups-and-blockers). See which message was saved, what reached the next attempt and which answers are due.
- **Bring in help.** [Design a team](docs/workflow.md#2-team-and-work), choose who can see each result and require a separate check of the combined change.
- **Come back later.** [Reopen the task](docs/run-engine.md#task-continuity-and-recurring-work), inspect unresolved actions and choose what to [remember](docs/run-engine.md#memory-in-chat).
- **Deliver deliberately.** [Review a candidate](docs/run-review.md), return specific jobs or [verify a reviewed patch](examples/0006-release-notes/README.md#verify-the-recorded-export) in a separate checkout.

## Meet Apollo

![Live Office showing an active worker and a teammate waiting on a prerequisite](docs/assets/workflow/apollo-cast-office-durable.png)

*Live Office during a simulated investigation. Select a member to inspect their assignment, inputs and evidence. [See the full walkthrough](docs/workflow.md).*

| How work runs | What to expect |
| --- | --- |
| [Local checks](docs/tools.md) | Apollo runs a defined check and records a receipt. The sample reads committed CSV data. |
| [Direct model calls](docs/run-engine.md#direct-api-execution) | Apollo decides which model requests and local tool calls may proceed. The direct route requires a separate API key. Live qualification is open. |
| [Installed coding agents](docs/harness-qualification.md) | Apollo controls the assignment, launch and review. The installed agent runs its own conversation. Supported jobs depend on the exact release. No interactive vendor profile is qualified. |

**Local coordination can still involve external services.** Model requests can send approved material to a provider and incur charges. A local save does not establish delivery to a running agent. Check [route evidence](docs/harness-qualification.md) before relying on a connection.

<a id="beyond-orchestration"></a>
<a id="explore-further"></a>

## Explore further

[Research Lab](docs/research-lab.md) compares approved evidence. Its automated experiments run eligible local checks. Whether a team or a different model improves real coding outcomes at the same cost remains an [open question](docs/product.md#how-we-would-know).

[Architecture](docs/architecture.md) · [Feature map](docs/feature-map.md) · [Comparison with other harnesses](docs/orchestration-review.md) · [Open work](TODO.md) · [Contributing](docs/contributing.md)

Apollo Cast is source-available under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE). Section 2 excludes Anthropic and other defined parties. Redistributors must preserve the required notices and exclusion.
