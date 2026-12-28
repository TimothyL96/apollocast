# Choosing between reviewed candidates

Use **Compare candidates** in Live Office to compare two to eight runs from one project. Keep the same baseline, goal and protected evaluation criteria. Apollo reconstructs the candidate trees and checks their receipts. A failing tree cannot win a vote. Contradictory protected receipts disqualify every copy of the disputed tree. The original runs, failed checks and minority preferences remain available for review.

**Example.** Two proposed fixes both pass the new export test. Only one preserves the old flag. If backward compatibility is required, add a protected check that exercises the old flag on each exact candidate. If neither candidate passes, return the work. When checks are incomplete, a vote alone cannot establish compatibility. [Review the resulting evidence](run-review.md#inspect-and-decide) before exporting.

## Observer limits and evidence requirements

Select incoming observation channels and the permitted events in Architecture. Optional `controls` set the audience (`operator` or `isolated-observer`), actions (`vote`, `retry`, `cancel-slot`), `max_activations` (0–32) and `max_interventions` (0–8). Passive subscriptions cannot intervene. Live cancellation requires a scoped start event for a running optional slot. An operator must confirm the exact proposal. The claim stays charged through cancellation. Inspect observed events, advice, selected actions and accepted controls separately in Office.

For reviewed ballots, set `specialists` to a mapping from required voter IDs to exact role labels. Missing or mismatched specialists hold selection. Inspect the rubric digest, candidate order and repeat results. Use **Reuse rules and clear evidence** on a loaded decision to copy its preferences and thresholds without carrying forward candidate runs, votes, check runs or a parent decision.

For `distinguishing-checks`, supply up to 32 entries in `required_facts`. Each entry names a distinct `id`, exact protected `check` digest and `minimum_runs` from one to four per tree. The entire investigation pool still has an eight-run limit. Missing reproductions appear in `evidence_requests`. A duplicate receipt or another job from the same run cannot count as a fresh reproduction. One eligible run must pass all required checks together. Disputes, missing evidence or multiple winners prevent selection. These results describe the inspected checks and make no claim of statistical independence.

## Choose the evidence you need

| Method | What can produce a recommendation | When Apollo abstains |
| --- | --- | --- |
| Protected evidence only | One distinct eligible tree remains after exclusions. No judge or model is needed. | Zero or several trees remain. |
| Plurality preference | The most first choices from contributing sources. | A tie or no preference. |
| Majority | More than half of contributing sources choose the same tree first. | The leading tree has at most half the first choices. |
| Ranked preference | With N available trees, the first choice receives N points, the second N minus one, and so on. Unranked trees receive zero. | No unique positive score. |
| Separately executed distinguishing checks | Exactly one tree passes the [additional protected checks](collective-execution.md#exact-candidate-rechecks-and-evidence-directed-decisions). | A missing or disputed result, no passing tree, or multiple passing trees. |

A recommendation can guide the next review. Only the ordinary human approval and delivery process can authorize a patch. An eligible tree may still fail outside the measured criteria. The audit reports the count of distinct eligible trees and leaves actual selected success unknown. Assess held-out outcomes separately.

## Count sources and keep dissent visible

Set `safeguards.minimum_first_choices` to a value from 1 to 32 to require a minimum number of distinct contributing source groups ranking the proposed winner first among eligible, available candidates. Overlapping declared origins count once. The audit lists `first_choice_sources`. For example, if three ballots support the winner and two share an origin, a floor of three holds the decision even when the ranking score is high. Grouping cannot establish judge independence.

Enter up to 32 voter IDs, one per ballot. For declared preferences, give each ballot its cited source SHA-256 and rank run IDs best first. Leave the ranking empty to abstain. If several reports use the same upstream claim or observation, list its digest under **Shared upstream digests** on each relevant ballot. Each ballot accepts up to eight distinct upstream digests.

Shared citations connect ballots transitively. For example, if A and B cite the same experiment and C cites B, all three contribute at most one preference. The audit uses the smallest digest as a stable group label. Disagreement within a group stops selection. Distinct declared digests alone cannot establish independent evidence. For reviewed report ballots Apollo instead groups identical effective rankings and vetoes across eligible trees.

List mandatory reviewers under **Required voter IDs**. Missing reviewers block selection. Only reviewers also listed under **Veto voter IDs** can remove a tree. A single authorized veto applies across copies of a tree, including when one copy is excluded. A veto from another voter remains a recorded objection.

Additional controls apply after the ordinary vote count.

- **Minimum winning margin** requires a lead of 1 to 256 points over the next score. A lone candidate competes against zero.
- **Require agreement from all voters** holds the decision if a voter abstains, favors another available tree or objects to the proposed winner.
- **Check whether removing one source changes the result** reports the effect of removing each source group. **Abstain if removing one source changes the winner** enforces that test. The same lead, consensus, required-voter and minimum-source rules apply to each reduced tally, so removal of a mandatory voter can stop selection.

Inspect the provisional result, source groups, objections and reasons for abstention before saving. If a safeguard holds, there is no selected tree. To resolve missing evidence, request a separately scoped investigation or record a new reviewed ballot. Keep the earlier decision as the parent of a new preview.

## Check candidate order

In **Reviewed report jobs**, choose **Check each voter again with the candidates in reverse order**. Prepare both inputs for the same ordered pool. CLI equivalents are shown below. Substitute the same candidate run IDs in both commands.

```sh
python -I orchestrate.py run RUN_A --project PROJECT --ballot-input RUN_B
python -I orchestrate.py run RUN_A --project PROJECT --ballot-input RUN_B --reverse-ballot
```

Use each exact instruction in a separate approved report run. Follow the isolated report settings returned with the instruction. Keep voter seat IDs, role instructions, assignment goal, baseline, runtime settings, context and timeout fixed. Review both reports and supply each run and job ID to the corresponding list. A repeat contributes no additional vote. An omitted repeat, changed rubric digest, or changed effective ranking or veto holds the decision. A mismatched pool or reused run is invalid.

Reversing the order of already recorded ballots tests the tally implementation. Reversing the candidates shown to a voter tests repeatability under a changed presentation. Candidate IDs remain visible. Changes can also arise from natural variation, and agreement cannot establish correctness, independence or freedom from bias.

## Measure a saved choice against additional checks

Save a plurality, majority or ranked preference over the full candidate pool. Run the same additional protected checks separately on each originally eligible tree. Use the saved preference digest as the parent of a new [decision preview](collective-execution.md#compare-and-preserve-explicit-candidate-decisions), keeping the original run order. For example, replace the placeholders in this decision file.

```json
{
  "alternatives": ["RUN_B"],
  "parent": "SAVED_PREFERENCE_DIGEST",
  "policy": {
    "method": "distinguishing-checks",
    "investigations": ["RECHECK_A", "RECHECK_B"],
    "assess_parent": true,
    "escalation": "require-agreement"
  }
}
```

Inspect `outcome.parent_assessment`. With complete undisputed evidence, `oracle_success` indicates whether any tree passed the expanded checks. `selected_success` records whether the previously preferred tree passed. A prior abstention leaves selected success unknown. Missing or contradictory evidence leaves both measures unknown. These results concern the selected checks alone. Apollo cannot establish that the checks were hidden from voters or that they measure all requirements.

The default `require-agreement` holds when the prior preference differs from the unique passing tree or the earlier vote abstained. Choose `use-checks` to let a unique passing tree guide a new review despite that disagreement. Neither policy overrides an authorized veto or a missing required voter. Both revalidate the saved preference, require the same full candidate pool without exclusions and retain the original decision. Only human review can authorize delivery.

## Verify new evidence and reopen decisions

For a distinguishing investigation, retain every original criterion and add at least one new pinned check. Run the same expanded evaluation separately on each eligible tree. Apollo requires fresh observations on the exact tree for every check. A winning tree needs a single eligible investigation run covering all checks. Combining partial passes from unsuccessful runs cannot satisfy the requirement. A new failure on an original protected check contradicts the earlier pass and holds the comparison.

Use the [decision preview and save commands](collective-execution.md#compare-and-preserve-explicit-candidate-decisions) or reopen a saved digest in Office. Apollo revalidates the ordered candidate pool, reviewer reports, repeats and evidence. Changed evidence leaves the old record available as historical advice. Saving or reopening a decision starts no work.
