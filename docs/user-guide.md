# Prepare a project and build its team

For a first run, [try the local example](../examples/README.md#run-your-first-check). You can use the built-in check without configuring a team or an agent. To use your own project, prepare the Git checkout where Apollo Cast will save the work and its evidence.

## Set up a project

Run the CLI from the Apollo Cast checkout. Replace `PROJECT` with an existing local Git checkout with a committed `HEAD`. Quote paths with spaces. Omit `--project` to use the current directory.

```sh
python -I orchestrate.py doctor --project PROJECT
python -I orchestrate.py prepare --project PROJECT --select workspace
python -I orchestrate.py prepare --project PROJECT --select workspace --apply
python -I orchestrate.py ui --project PROJECT --open
```

| Command | What it does |
| --- | --- |
| `doctor` | Reads the local setup and checks executable discovery. A selected harness that cannot be found, or a conflicting setup path, returns an error. |
| `prepare` | Shows the selected files and directories. `--apply` creates the selected paths. Repeating it reports what already exists. |
| `ui` | Serves Team Builder and Live Office over loopback while the command runs. `--open` opens the local address in your browser. |

`--select workspace` prepares `.orchestrate/runs/`. Add `--select codex`, `--select claude`, or `--select copilot` to mark a CLI as required for discovery. Each marker is an empty file in `.orchestrate/harnesses/`. Removing a marker makes that CLI optional again. Install and authenticate any harness separately. A plan's [job readiness](readiness.md) checks its specific route, version, and scope.

In the browser, **Setup → More options → Project setup** offers the same discovery check and preparation preview. Inspect the paths, then apply the selected changes.

To see which MCP servers a harness declares, open **Setup → More options → MCP inventory** and choose the source you want to inspect. [Check a server and see its advertised tools](tools.md#find-mcp-servers-by-harness)

To manage a project’s Anthropic Console API key, open **Setup → More options → Provider access**. [Save, replace or remove a project key](harness-qualification.md#provider-access)

## Choose a local or native route

Decide what the job needs to do before selecting an agent. **Quick task** is a starting profile. It supplies no account access.

| I need… | Choose | Check before Start |
| --- | --- | --- |
| A reproducible check on committed data | [Checks only](../examples/README.md#run-your-first-check) | File, revision, tool and expected values. The sample runs without an AI account. |
| Apollo to decide whether each tool call may proceed | [Direct API](run-engine.md#direct-api-execution) | Exact model, separate API account revision, spending limits and permitted paths. Provider responses are simulated in the offline tests. |
| A supported job through an installed CLI | [Installed agent](harness-qualification.md) | Exact version, job type, login, allowed operations and charge basis. Native internal tools can be opaque. |

To start simply, use one owner. Add a [specialist](../examples/README.md#investigate-with-a-small-team) for a question with an independent source of evidence. A reviewed patch also needs a separate check of the combined candidate.

### Agent resources

Open **Integrations** from the main navigation, **Open Integrations** in Project setup or **Manage integrations** in an agent's runtime settings. Expand **Extensions & tools** on the agent card.

- **Project resources** selects the agent's project source. Inspect it separately if needed. An unavailable catalog leaves this action disabled.
- **MCP inventory** opens a saved source for that harness where supported. If a refresh fails, reload the inventory to see the current source.
- **Shared setup** selects the agent for previewing registered guidance. Changing that selection clears previews for a different agent.

Navigation alone starts no model request and grants no permission.

For native work, start in **Integrations** and inspect detected executables, requested provider/model settings and the separately approved capability observations. Install and authenticate the chosen native CLI using its own instructions, then configure the supported seat route. [Current routes and account prerequisites](harness-qualification.md) distinguish existing sign-in, project-bound key and experimental native-configured access. A shared gateway grouping is descriptive; different native connections keep their own accounts, permissions and billing. There is no independent inference gateway, automatic fallback or native desktop-app pairing.

In **Runtime overrides**, choose a hypothetical report or scoped-edit job and select **Check request**. This uses the same request validator as preflight without launching the CLI or changing the assignment. Current previously inspected model declarations may appear as suggestions; select or type the desired ID explicitly. For the restricted API route, Integrations also offers an explicit credential metadata check. Presence is not sign-in or inference verification. [Headless equivalents and limits](platform-support.md#g02-reconciliation).

Inspect MCP and shared guidance with explicit source consent. Configured servers, observed tools and registered skill text are different from model-visible tools, native skill activation or an authorized call. Preview exact guidance and grants before Start; unknown native precedence and permission enforcement stay unknown. [Tool and extension inventory](tools.md) · [Platform limits](platform-support.md). The [local MCP interface](local-delegation.md) permits a deliberately issued external capability to propose one saved task, not arbitrary agent spawning.

## Switch between prepared projects

Prepare each checkout first. Pass one `--include-project` per additional checkout. The first command also saves this group as an editor workspace. The second reopens it.

```sh
python -I orchestrate.py ui --project PROJECT --include-project OTHER_PROJECT --save-workspace release --open
python -I orchestrate.py ui --workspace release --open
```

Use **Switch** in the header to choose the active project. **Enter** opens the selected project and **Escape** closes the picker. Save or reload unsaved edits before switching. A tab remembers the last assignment and run you opened in each project. Open the printed address in a second tab to work in another prepared project at the same time. Named editor workspaces group checkouts for navigation. [Scheduler workspace limits](run-engine.md#parallel-work) govern dispatch separately.

## Guided goal and work journey

Check the project in the header. If an assignment is open, select **New goal**. Type one goal and choose **Continue**. In **Check your goal**, describe success under **Done when**. Choose a report for findings, a local CSV check for member IDs or a reviewed patch for code changes.

Expand **Change team** to adjust the starting profile. Use **Quick task** for one agent or local checks. **Recommended** suggests a profile using the outcome and team size without calling a model. **Custom** lets you edit a supported team. You can override any suggestion. The profile shows members and slots. Apollo checks access and readiness separately.

1. In **Goal**, select **Plan tasks** to save the assignment and a small starting task. For a local example, [try the sample](../examples/README.md#run-your-first-check) in the Apollo checkout. For your own project, enter the committed CSV path, identity column and expected unique IDs. A report starts with no source access; a patch starts without read or write paths and cannot be previewed until its edit scope is valid.
2. In **Team & work**, preview the saved plan or open **Task settings** to edit tasks, paths, runtime, guidance, checks and review. Use **Edit team** to select a member and see their work. **Return to plan** brings back the task summary. The **Work dependencies** view separates task ordering from reporting hierarchy and shows expansion of legacy seat-wide prerequisites. Save drafts before preview. The existing plan editor and advanced import remain available.
3. In **Review & start**, preview the saved plan. The preview summarizes planned task types and whether independent review is configured. Resolve blockers using the readiness details or **Edit first blocking task**. If a required project check is not listed, follow the reviewed [project check preparation](tools.md) CLI path, then select its exact registered version. Follow **Review plan in Live Office**; it previews the same saved assignment/draft revision again. A changed draft must be reviewed anew. Review access, exact selected guidance and the readiness evidence; approve the exact plan and then use the separate Start control. No price estimate is invented. No approval or launch follows automatically from saving a goal.
4. In **Live Office**, follow the selected run, switch synchronized views, inspect evidence and use review/export or rework where the approved plan supports it. The journey can be resumed for a saved assignment in the same browser profile and project, including after reopening a tab when browser storage is available. Saved navigation includes the assignment, revision, member, board and task. Apollo loads the current saved draft. Recheck its preview and approval. Clearing browser storage removes that navigation convenience, not saved project work. If creating the starting work fails after the goal is saved, repair the work draft in the existing editor rather than making a second assignment.

In **More options → Profile library**, saved profiles appear before built-ins. Open **Reusable components & versions** to pin a named team, author immutable roles, agents, teams and workflow components, compose a profile from team/workflow versions, inspect exact definitions, restore a new named copy or retire unused versions. Set/clear the project default; it supplies the team to creation without an explicit named profile (for example, CLI creation). Guided planning shows the eligible project default and checks the version again on creation. Without a default, ordinary agent work starts with **Graph / Focused solo**. Choose **Delivery** explicitly for four seats. Workflow defaults and the pinned version ID are explicit plan settings, not silently applied; the existing plan editor validates the pinned profile against the effective team. Historical approved snapshots remain immutable. Configuration versions do not confer project scope, local guidance references, credentials or tool grants. Retired references cannot be selected for new work. See [cognitive foundation](cognitive-foundation.md).

To let a selected external local session request one saved independent review task, see [local MCP delegation](local-delegation.md). This is an explicit per-actor capability and fresh human approval flow, not automatic native subagent spawning. Open the Delegation inbox in Live Office to inspect pending proposals and confirm exact approvals, releases or revocations; use the CLI for credential issuance and rotation. Start is separate.

### Follow up during a run

Open **Tasks needing attention** to return to a blocker, message or scheduled occurrence. The list is a project snapshot. Refresh it after a change. Opening an entry starts no work.

In Live Office, use the **Message** panel named for the current owner. Type while work continues. Use **Steer** for a correction that should hold new work or **Queue next** to let the current turn finish. Choose a default under **Mode**, or select either action once. Stop is separate. An installed agent already running may finish its current operation.

Open **Requests and answers** to see what still needs a response. An owner or operator can choose **Record an operator reply** to save the actual answer locally. A reply closes that question only. A separate [reviewed check](run-review.md#inspect-and-decide) can resolve the work. After a transfer, approve a current plan for the new owner to reopen the Office inbox.

Use **Collect fragments** to keep several quick messages together. Review the exact group before changing the plan. A local receipt proves the text was saved. Expand **Messages** and open delivery history to check what reached the agent. The current tab can retain a draft and unconfirmed messages in browser session storage. Avoid pasting secrets.

**If a send loses its confirmation**, the message may already be saved. Check delivery history first. After a reload or a switch between tasks, resolve any pending messages before sending a new draft.

- Choose **Retry in order** to reuse the original requests. This can recover a missing receipt without creating a deliberate repeat. You can keep typing while sends are held.
- Choose **Return first to draft** only with an empty draft. This removes the first pending message from the retry list and restores its text. Sending the text again creates a new request and may duplicate a message already saved.
- **Stop** has its own confirmation and can proceed while messages wait. It cannot recall an action already sent.

See [tasks and project agents](run-engine.md#tasks-and-project-agents) for lifecycle controls and headless use.

## Create an assignment

An **assignment** is the specification for one piece of work. Give it a short title and **acceptance criteria** someone can verify, such as “show the first 25 matching rows and export all 33.” The saved assignment holds those criteria and the team for this work. Use **Setup → More options → Custom assignment**, or start with a saved [issue snapshot](issue-intake.md#preview-and-import-one-issue).

A **profile** is a reusable starting team. Choose **Start from profile** when you create the assignment. The main starting choices are below. Existing assignments keep their saved team.

| Profile | Starting team |
| --- | --- |
| **Graph / Focused solo** | One working owner for a report, an edit or checks. |
| **Delivery** | Coordinator, two workers, and a reviewer. |
| **Checks only** | An empty cast. Assign deterministic jobs to `local-check`. |
| **Custom** | A coordinator. Use **Add member** to build the rest of the team. |

## A small vocabulary

The labels below describe the same objects in Setup, Live Office and the CLI; you do not need to learn their backend identifiers to run the first check.

| Term | Meaning in the member CSV example |
| --- | --- |
| Goal / assignment | What you want to accomplish and how you will judge success. |
| Role / agent / seat | A responsibility and its configured participant; the sample instead uses the built-in local-check seat. |
| Task | The continuing record of the goal, owner, corrections and answers due across attempts. |
| Job | One piece of work in a plan, such as checking the three IDs. Some screens call this a task. |
| Plan | Frozen owners, inputs, permissions, ordering and source revision for that work. |
| Run / attempt | Execution of an approved plan; an attempt is one activation of a job. |
| Profile | A reusable starting configuration, not permission to execute. |
| Harness / provider | The harness decides what to ask and which tools to run. A provider serves the model. Apollo runs the loop in direct mode. An installed agent runs its own loop. |
| MCP / tool permission | Model Context Protocol lets applications offer tools. Permission to invoke a particular tool on particular inputs is separate. |
| Receipt | Verifiable recorded observation tied to the exact check inputs and plan, such as the observed IDs. |
| Review / handoff | Inspect the recorded outcome and, for reviewed delivery, explicitly approve or return the exact candidate and evidence. |

[First check walkthrough](../examples/README.md#run-your-first-check) · [Current feature map](feature-map.md).

## Configure seats in Crew Portrait

A **role** describes the kind of work. A **seat** is one instance of a role and has a stable ID used in plans. Select a character in **Crew Portrait** or use **Find a member** to open its inspector. Add members with **Add member**, or drag a role or seat onto a manager. Set **Reports to** to change the reporting tree and **Seat-wide prerequisites** to set which seats provide prerequisites. **Capacity & team size** changes the run's parallel slot limit and lets you reassign direct reports when you remove a seat.

On a narrow screen, **Hierarchy** stacks reporting lines vertically. **Task handoffs** shows work that must finish before a seat can start.

Open **Seat options → Naming** to display the **Role ID**, enter a **Custom name**, or choose **Generated name**. A generated name stays with the seat in the saved assignment. Starting another assignment from the profile runs the generator for each seat in that mode. [Example crew voices](personas.md)

Runtime settings inherit one field at a time. **Team runtime defaults** apply first, defaults for the role can override them, and **Runtime overrides** on the seat take precedence. Clear an override to inherit again. **Effective runtime** shows the requested values and where they came from. Set the harness, provider, model, and reasoning for the supported route. [Harness qualification](harness-qualification.md)

## Design a custom architecture

Open **Architecture** in the existing Team & work view to explicitly enable typed graphs. Keep a legacy hierarchy, or use independent seats, multiple reporting roots, nested groups and separately directed channels. Edit a custom role and optional observer subscriptions, use drag-to-prefill or the endpoint form, then save the validated draft. Select exact job disclosure and correlation in Plan tasks and review the frozen routes in Office before approval. The [collective execution guide](collective-execution.md) explains the available controls and limits. Static exchanges and the bounded deferred managed-report request/reply path are implemented; arbitrary live native communication and intervention are not.

For larger Custom teams, use **Find diagram endpoint**, the endpoint page controls and the diagram layer picker. Reporting, seat prerequisites, nested group membership and channels are separate layers. The diagram shows at most 18 endpoints at a time and counts relationships outside that projection; all channel editing and endpoint selectors remain available in the complete forms. Filtering or auto-arranging is display-only, not a permission or graph edit.

## Choose what each seat receives

You can plan a job without editing the team tree. An ordinary agent receives the assignment goal, its job, and the working instructions and context inherited from its profile or role. For example, a reviewer already has guidance for checking work against the acceptance criteria.

To customize a seat, select it in Crew Portrait and open **Context & instructions**. **Context** selects what the agent can see. **Instructions** describe how it should approach its job. Choose the mode for each field independently.

| Mode | Context | Instructions |
| --- | --- | --- |
| **Use default** | Inherit the seat’s input groups. | Inherit the profile’s guidance or the role’s built-in instructions. |
| **Add to default** | Include additional groups alongside the inherited groups. | Append your guidance to the inherited instructions. |
| **Replace default** | Choose the optional groups this seat receives. | Supply different working instructions for this seat. |

For example, a reviewer can receive only its prerequisite results as optional context and still follow its usual review instructions plus “Flag any criterion the evidence doesn’t cover.” Return either field to **Use default** to restore it independently. Check the effective settings, apply them to the draft, and save. **Preview plan** shows what each model job will receive from its approved inputs.

- **Assignment notes and scope.** These optional context groups carry text written for the current assignment. Selecting an input group or writing an instruction leaves the approved file and tool grants in force.
- **Committed files and dependency receipts.** Including **Committed job files** lets a job receive the files from its approved read paths. Excluding it withholds these snapshots, so scoped edits cannot replace existing files. A separately included note, receipt, or tool result can still contain a source excerpt. Excluding **Dependency receipts and outputs** keeps the prerequisite order and withholds their contents.
- **Scoped edits.** Every scoped edit receives the edit protocol and its exact approved destinations. With committed files excluded, approve new file destinations to run a creation-only edit. The frozen preview and **Task readiness** list the exact destinations.
- **Code intelligence.** For ordinary reports, [add a scoped SCIP or IntelliJ query](code-intelligence.md) and review its locations before approval.
- **Tools.** Include **Approved native tool call** to let a seat use a tool through a directly authorized CLI or MCP session. A native call in a model job also needs its pinned tool and a grant for the exact inputs. You can allow that call while withholding source snapshots. Operator checks and scheduled deterministic jobs have their own grants. [Prepare a reusable check](tools.md#prepare-a-reusable-check) · [Grant one native Codex check](tools.md#grant-one-native-codex-check)
- **Source-blind acceptance.** For a reviewer, choose **Source-blind acceptance only** to fix the seat’s inputs to assignment intent, job instruction, and approved numeric or boolean check observations. In the plan, choose **Harness response**, enable **Source-blind acceptance reviewer**, and bind the job to a criterion at the human review checkpoint. [Review a combined source change](run-review.md#review-a-combined-source-change)

In the CLI, edit the seat in the JSON returned by `assignment show ASSIGNMENT_ID` and save it with `assignment update ASSIGNMENT_ID --file edited-assignment.json`. These two optional fields express the reviewer example above. Removing either field restores its default. Preview the plan to see the resolved inputs and instructions for the job.

```json
{
  "context_override": {"mode": "replace", "inputs": ["dependency_outputs"]},
  "instructions_override": {"mode": "add", "text": "Flag any criterion the evidence doesn’t cover."}
}
```

## Reuse local instructions and skills

To keep a private copy, select **Import as owned copy** for a registered reference. Apollo checks the selected revision, copies only the selected files and records the source revision. The copy has its own identity. Select it explicitly in the editor. Future changes to the original do not update it. The preview counts simple Markdown dependencies without opening their targets. Review omitted links and unsupported formats before approval.

Cline inspection covers project `AGENTS.md` and [project and user skill manifests](https://docs.cline.bot/customization/skills) under `.cline/skills`. User instruction setup previews [the shared instruction location](https://docs.cline.bot/customization/cline-rules) at `~/.agents/AGENTS.md`. Other rule directories and native precedence remain unknown. Codex inventory can show declared connector and tool enablement from inspected [app settings](https://developers.openai.com/codex/config-reference/). These declarations confer no permissions.

In **Integrations -> Shared setup**, register explicit existing local text files or author private instruction/skill resources. Do not put credentials in guidance. Choose team-wide resources in defaults, seat-specific resources in **Context & instructions**, and optional additional resources in a task. The approval preview shows exact frozen text and order; the permission scope remains independent. Resources are supplied as ordinary approved user-turn text, not native skill activation. Source-blind acceptance and deterministic checks do not receive the text. Reinspect any changed reference, then preview and approve again. See [shared guidance and native setup](tools.md#shared-guidance-and-native-setup).

Use **Inspect guidance composition** in the seat inspector to verify which current team/seat references are supplied once or deduplicated. The plan review includes task additions. Headless users can inspect the same selection using `capability shared-guidance-compose`; see [G03 reconciliation](tools.md#g03-reconciliation). Task readiness explains selected pins, grant status, omitted tools and unknown ambient native capabilities separately from guidance. Setup previews are not native installation or activation.

Profiles with shared guidance use JSON version 4: they contain only opaque resource IDs, not local source paths or file contents. In another project, register the intended sources and replace unresolved IDs with those local selections. Profiles without shared guidance retain the existing v1-v3 formats. No native installation or config mutation is performed by selecting a resource.

## Save and reuse a team

1. **Save a starting team.** Save the assignment draft, then choose **Save as profile** and give it a new name. The profile keeps the roster, reporting lines, naming modes and custom names, parallel slots, runtime settings, and tool pins. Customized context and instructions become profile defaults for the next assignment. A seat that used its built-in role defaults can keep inheriting them.
2. **Reuse it in a new assignment.** Choose the profile in **Start from profile**, or browse **Profile library** and choose **Start assignment** when no draft is open. Write the assignment's acceptance criteria and set its seat notes, scope, and job inputs. Generated names are assigned for the new assignment. Create its plan separately.
3. **Replace the team in an existing draft.** In **More options → Profile library**, select the profile and open **Compare with draft**. The comparison shows what each seat will receive and which default **Restore** will use. A profile can pin the same wording a role uses today. Choose **Replace team in draft** to apply it. The assignment title and criteria stay in place. Re-enter any per-seat notes, scope, and job inputs you need, then save. If there is a plan draft, check its owners, inputs, and grants and save it against the new assignment revision.

The CLI works with the same saved data. Replace `ASSIGNMENT_ID` and `REVISION` with the `id` and `revision` from the create response. For an existing draft, save the output of the second command below as UTF-8 JSON, keep the ID and revision, and pass the edited file to the third command. A stale revision is rejected so a newer draft is preserved.

```sh
python -I orchestrate.py assignment --project PROJECT create --title "Fix CSV export" --criteria "Export all 33 filtered members"
python -I orchestrate.py assignment --project PROJECT show ASSIGNMENT_ID
python -I orchestrate.py assignment --project PROJECT update ASSIGNMENT_ID --file edited-assignment.json
python -I orchestrate.py profile --project PROJECT save ASSIGNMENT_ID --revision REVISION --name "Export team"
python -I orchestrate.py assignment --project PROJECT create --title "Export invoices" --profile "Export team" --criteria "The download contains every matching invoice"
```

To move a profile to another prepared checkout, export its versioned JSON and import it under an available name. Use a shell that preserves native output bytes when redirecting, such as POSIX `sh`, Command Prompt on Windows, or PowerShell 7.4 and newer. Register any project-specific checks the imported team uses in the receiving project before planning.

```sh
python -I orchestrate.py profile --project PROJECT export "Export team" > export-team.json
python -I orchestrate.py profile --project OTHER_PROJECT import --name "Export team" --file export-team.json
```

<a name="plan-jobs-in-crew-portrait"></a>

## Plan tasks in Crew Portrait

Use [the illustrated workflow](workflow.md) to follow a saved task from the team view through review. A guided assignment remembers the most recent saved task, selected member and board for the matching project and revision. Reopening it never starts work. The starting profile shows the first five members and their declared runtimes. Confirm the actual model, tool grants and selected guidance in the exact plan.

1. Save the assignment and choose **Plan tasks**. A **plan draft** describes who does each job, its instruction, inputs, and prerequisites. Choose **Tool check**, **Harness response**, or **Scoped edit**. A harness response takes committed read paths. An edit also needs the exact files it may replace or create. [Job kinds and JSON fields](run-engine.md#job-specification)
2. For a tool job, choose a pinned version and enter its inputs or select committed JSON. [CSV inputs and commit inference](tools.md#check-a-committed-csv)
3. To plan a review checkpoint, choose the author jobs, then **Bind criterion** to link the saved criteria to the evidence jobs. For example, attach a check of the downloaded rows to the export criterion. [Review checkpoint options](run-review.md)
4. Select **Save plan draft**, then **Preview plan**. The preview resolves the Git commit, owners, effective runtime, dependencies, pins, and scope. Use **Review blocked tasks** to find held work and any available grant. If the saved assignment changes, review and resave the plan draft before previewing again.
5. Choose **Open Live Office**. Check readiness there and choose **Approve this plan** to freeze the preview's exact digest as an **approved plan**. **Start** dispatches work separately. [Watch and steer the run](live-office.md)

Use **Import JSON specification** to start a draft from a file. The [CLI](run-engine.md#preview-approve-and-start) can also preview and approve a specification directly.

For advanced Custom work, the eight editable graph starters, directed external delegation, selected observer jobs, candidate preference inspector and optional bounded retry controls are described in [typed collective execution](collective-execution.md#follow-up-topology-starters-and-bounded-execution). These remain opt-in, with the same exact plan and reviewed-delivery safeguards; browser and native qualification remain open.

In Plan tasks, the graph workflow starter generates the eight editable workflow specifications from compatible saved graph profiles; the normal draft, preview, approval and Start steps still apply. Office also exposes the managed request inbox, report-backed candidate ballot input, and separate fresh action previews. [Collective execution](collective-execution.md#executable-workflow-starters) describes exact scope and limitations.
