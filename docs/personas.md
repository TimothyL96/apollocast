# Example crew voices

The **Example crew** is an optional, fictional sample profile with eleven named seats, reporting lines and reusable role instructions. Its names and working styles are illustrative, not representations of real colleagues. Display identity is separate from functional role, approved permissions, task scope and native execution settings. The profile does not select a model, grant tools or assume a particular deployment.

Import the [profile file](../examples/example-crew.profile.json) once per prepared project from the Apollo Cast checkout.

```sh
python -I orchestrate.py profile --project PROJECT import --name "Example crew" --file examples/example-crew.profile.json
```

Choose **Example crew** under **Start from profile** when creating an assignment. Each seat starts with its saved guidance. In Crew Portrait you can choose a role ID, a custom name or a generated name; add direction for a job; or replace the seat's working instructions. Saving the team as a profile makes its effective choices the starting point for future assignments. [Seat context and instructions](user-guide.md#choose-what-each-seat-receives) · [Profile lifecycle](user-guide.md#save-and-reuse-a-team)

| Example specialty | Responsibility |
| --- | --- |
| Coordination | Criteria, dependencies, decisions and handoff |
| Implementation and diagnostics | Focused changes and evidence-led investigation |
| Interface | User interaction, accessibility and responsive behavior |
| Verification lead and reviewers | Independent behavioral and interaction checks, evidence consolidation |
| Delivery | Revision, check results and authorized handoff |
| Acceptance | Assess only the approved observations |
| Technical and security review | Contracts, alternatives, risks and verified findings |

Talia's seat is set to **Source-blind acceptance only**. It receives assignment intent, job instruction, and approved check observations through a source-blind acceptance job at a human review checkpoint. [Source-blind review](run-review.md#review-a-combined-source-change)

The example uses the currently supported runtime roles. Reusable custom role definitions and richer configurable behaviors are planned in [TODO](../TODO.md), not implied by the sample names or instructions. Existing imported profiles are saved independently; importing this example does not overwrite them.
