# Cognitive foundation (G07 implementation checkpoint)

This is a usable, bounded foundation on the existing assignment/profile store, frozen plan, scheduler, journal and review engine. It is not complete P09/P11 acceptance. All mechanisms below are optional; an ordinary approved plan still uses its original execution contract. No learned controller, model planner, embedding provider or separate scheduler is required. See [TODO](../TODO.md) for the complete acceptance gates and [collective inference](collective-inference.md) for the target architecture.

## Freeze an exact work contract

Add this optional top-level object to an ordinary execution specification, or select **Work contract** in the existing plan editor:

```json
{
  "work_contract": {
    "participation": "exact",
    "max_activations": 4,
    "max_attempts_per_job": 2
  }
}
```

This is a fragment, not a full runnable specification; include the existing `jobs` array. `exact` means every listed job is required, including the listed verification jobs. It does not mean every seat must run. `max_attempts_per_job` defaults to three; `max_activations` defaults to the number of jobs multiplied by that cap. Limits must reserve at least one claim for each required job. The plan freezes the goal, assignment and source revisions, configuration, evaluator and job manifest digests. Approval and dispatch validate the frozen contract. The existing scheduler checks cumulative journal reservations in its admission transaction. A deferred, uncertain or failed claim still counts, so it cannot be accidentally refunded and reused. A retry may not consume capacity reserved for a required job's first claim. Cancellation/failed prerequisites may leave required work incomplete; the contract does not imply completion.

A journal claim is not an inference request, token count, billable unit or guaranteed successful attempt. Actual usage is distinct and may be unknown. Separate verification retry reserves, minimum/adaptive participation, additional hard resource limits and cumulative amendments are not supported by this contract. Exact mode rejects conditional satisfaction skipping. Existing plans without the object retain their prior semantics and serialized form.

## Compose and pin reusable configuration

The project-local profile store accepts immutable content-addressed components: `role`, `agent`, `team`, `workflow` and `profile`. Roles bind a supported existing role behavior to instructions; agents refer to a role version and select runtime/context settings; teams refer to agent versions with existing reporting relationships and slots; workflows currently contain exact participation and a per-job cap; profiles refer to a team and workflow. Reusable versions do not grant tool access, carry native credentials or create execution authority.

```sh
python -I orchestrate.py profile pin 'Delivery' --project PROJECT
python -I orchestrate.py profile version VERSION_ID --project PROJECT
python -I orchestrate.py profile put --file component.json --project PROJECT
python -I orchestrate.py profile restore PROFILE_VERSION_ID --name 'My restored team' --project PROJECT
```

`pin` materializes effective runtime choices from the named saved/built-in profile. Its pinned team retains seat identifiers, next seat counter, names, reporting and effective role guidance. It intentionally omits tool grants, local guidance references, assignment notes/scope and job dependency selections. Credentials are not a supported field; do not paste sensitive values into free-text instructions. Original legacy exports remain unchanged. `restore` writes a new ordinary named profile and returns workflow defaults for explicit application in a plan; it does not apply them automatically or overwrite an existing profile. Definitions are local, not portable references to another project's store.

A component input has two fields, for example:

```json
{
  "kind": "role",
  "definition": {
    "base_role": "worker",
    "instructions": "Investigate the approved source and cite retained evidence."
  }
}
```

Agent definitions use `role` (role version digest), `settings` and optional `context`; team definitions use `slots`, optional `next_id` and `nodes` with `id`, `parent`, `agent` (agent version digest), optional `name`/`name_mode`. A workflow definition uses `participation: "exact"` and `max_attempts_per_job` (1–3). A profile definition uses `team` and `workflow` version digests. Cross-kind/unknown references and unrecognized fields are rejected. Editing a definition produces a new version; existing approvals still freeze their original effective inputs. Full version browsing/default selection, retire operations, explicit component lineage in a run and advanced role behaviors are open.

## Separate work ordering from disclosure

Ordinary report and scoped edit jobs can optionally specify `disclose`, a list of job IDs chosen from their resolved prerequisites (including prerequisites inherited from seat dependencies). The plan editor offers **Prerequisite content**. For example, a job fragment:

```json
{
  "needs": ["private-investigation", "public-findings"],
  "disclose": ["public-findings"]
}
```

The job still waits for both prerequisites. Only the selected prerequisite output is eligible for prompt delivery, subject to the saved seat context policy. `disclose: []` creates order-only dependencies; omitting the field preserves the existing context behavior. Unknown IDs, excluded dependency-content policies and unsupported job routes fail validation. Source-blind acceptance retains its independent observation contract. A native harness's host visibility is not guaranteed by this prompt selection. No observer, new communication transport or permission is introduced.

## Inspect identities, evidence and scoped context

```sh
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --foundation
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --context-map REPORT_JOB --query 'symbol'
python -I orchestrate.py run PLAN_DIGEST --project PROJECT --context-map REPORT_JOB --checkpoint CHECKPOINT_DIGEST
```

`--foundation` returns a bounded projection of the retained journal, including run-bound stable logical seat and task identities, distinct attempt IDs, manifest digest, participation, activation reservation and outstanding attempts, retained event references, observed elapsed/preparation/execution times and existing usage coverage. Native session IDs, native resume/compact/fork/steer and unknown charges are not invented. Coverage is partial when the retained trace window or attempt reconciliation is incomplete. This projection does not itself adjudicate task or mechanism acceptance.

`--context-map` is an operator-only current approved report-job view. It reads only that job's approved committed source and selected passed prerequisite evidence. Source is read from Git objects, not the working tree. It includes static Python classes/functions/imports with source lines and bounded redacted lexical matches (24 total). Other languages and incomplete parsing are explicitly labelled. Report bytes and ordinary receipt references are checked against retained attempt and journal evidence; stale/missing/mismatched evidence fails closed. Candidate/edit/native-MCP handoffs are labelled unsupported in this lookup. The output is an inspection view, not an exact reconstruction of token exposure. It does not give the agent arbitrary retrieval access. Redaction is conservative, not proof that arbitrary pasted content is secret-free. A checkpoint binds the journal watermark and approved job; a changed HEAD, assignment, selected guidance or checkpoint invalidates current lookup. A cancelled/superseded/interrupted run is refused. Checkpoint is inspection-only, not a continuation or approval token. Existing scheduler resume/retry remains the supported route; native session restoration is not enabled.

No general semantic index, proactive or procedural memory, cross-run/team retrieval, verified fork/restore, archival retention/deletion or broader repository access has been shipped by this checkpoint.

## Run a paired no-paid fixture

The headless `trial` command compares already approved runs of built-in local scope/CSV checks. Set up distinct prepared fixture Git project roots under one existing workspace, with the same committed source revision, assignment goal and evaluator pin. Approve each plan using the ordinary plan approval procedure, with an exact work contract. This route deliberately rejects native harnesses, arbitrary check scripts, reviewed candidates and amendments. It neither selects a model nor claims native qualification.

Example trial specification (replace the run digest placeholders with actual approved plan IDs):

```json
{
  "version": 1,
  "max_activations": 2,
  "pairs": [
    {
      "repeat": "repeat-1",
      "baseline": {"project": "baseline-fixture", "run": "BASELINE_PLAN_DIGEST", "evaluator": "scope"},
      "treatment": {"project": "treatment-fixture", "run": "TREATMENT_PLAN_DIGEST", "evaluator": "scope"}
    }
  ]
}
```

```sh
python -I orchestrate.py trial --project WORKSPACE --file trial.json
python -I orchestrate.py trial --project WORKSPACE --file trial.json --approve MANIFEST_DIGEST
python -I orchestrate.py trial --project WORKSPACE --file trial.json --record
```

Preview freezes the variant grouping, distinct local project identities and approved run IDs, source/goal/evaluator pins, declared activation budget and limited environment metadata. Exact digest approval is necessary before execution. Every variant must be fresh at admission; reused project roots, overlapping roots, repeated runs and insufficient budgets are rejected. Dispatch uses the ordinary scheduler, sequentially; cancellation stops subsequent dispatch. `--record` reads retained observations and does not start work. A new repeat needs fresh separate projects and runs, not a retry. Current replay requires the original pinned source and assignment still to be available and current. JSON output records task outcome separately from the applicable limited mechanism criteria (journal claim bounds, verified evaluator receipt, retained journal coverage and required job claims). Missing/invalid evidence remains unknown or a failure rather than becoming a pass. A failed evaluator may coexist with a functioning mechanism; a passing evaluator does not waive a mechanism failure. This local fixture is not a controlled native model comparison, exhaustive isolation qualification or proof of superiority. Full experiment registry, environment capture and causal/statistical evaluation remain open.
