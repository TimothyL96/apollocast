# Release-notes delivery qualification

[Verify the recorded patch offline](#verify-the-recorded-export) · [Evidence](#recorded-identities) · [Repeat with a signed-in agent](#repeat-the-trial) · [All examples](../README.md)

On 27 November 2026, the release-notes trial used a fresh [Apollo Cast checkout](#recorded-identities) on Windows 11 with Python 3.12.7,
Git 2.45.1, Node 24.22.3 and Edge 158.0.4370.33. The supported Codex CLI 0.166.0
used ChatGPT sign-in for four scoped edit attempts and one source-blind review.
Codex reported 54,092 input tokens, including 8,832 cached, and 637 output tokens
across the five attempts. Monetary cost is unknown. The issue came from a local
GitHub JSON fixture. The review decisions were for the disposable project.

The fixture prints Markdown release notes from JSON. It must exclude draft and
scheduled entries, sort newest first, order equal-date entries by slug, and
retain the heading when there are no published entries. A pinned Python check
exercised the normal CLI entry point against the exact candidate tree.

| Step | Observed result |
| --- | --- |
| Intake and plan | Setup's local issue preview matched the CLI digest and left the assignment list unchanged. Explicit apply created a single Delivery draft with empty criteria. Reapply returned the same assignment. The saved source matched the preview. Live Office approved the same plan as the CLI preview, and no attempts existed before Start. |
| First candidate | Codex edited publication and rendering in separate scopes. The initial ordering task covered dates. The check saw three published entries and the newest first. Reversing the input swapped two equal-date entries. The fixture reviewer returned only `order-markdown`. |
| First amendment | The revised ordering job received the committed tie-order contract. It added an unsupported publication field and discarded all three published entries. The check exited 1 and the fixture reviewer again returned only the ordering job. |
| Second amendment | The read grant added `release_notes.py` to show the publication check in the caller. The only writable file for this job was still `rendering.py`. Both amendments carried the original publication edit and its scope receipt with zero new publication attempts. The final check observed three published entries, newest first, equal-date entries in the same slug order for both input orders, and the heading for an empty release. The restricted Codex reviewer received five numeric or boolean observations and produced a verified tool-free turn. |
| Replay and decision | Recorded replay stepped to event 17 of 26 and opened the receipt passed from `check-markdown` to `review-observations`. Status and revision were unchanged by replay. The CLI event cursor after completion returned only the recorded verdict. Fresh evidence resolved six verification findings. The fixture reviewer entered dispositions for the two returned-work findings before approving the new handoff. CLI verification accepted that handoff. |
| Export and reproduction | Before approval the patch export was refused. The browser and CLI then produced identical Markdown and patch bytes. The approved paths were `publication.py` and `rendering.py`. In a second fresh clone at the approved base, `patch-check` reproduced the target tree. An independent `git apply --index` and `git write-tree` matched it again. The applied CLI printed the expected Markdown, including the Unicode title, for both input orders and the heading alone for empty or unpublished input. The original checkout's index and tracked files were clean. |
| Satisfied work | A separate CLI compatibility assignment used committed flags extracted from the actual before-and-after `--help` output. The deterministic gate verified that `--help` and `--input` remained. The run was `satisfied` and the planned Codex edit was skipped with zero attempts. |

## Recorded identities

| Record | Identity |
| --- | --- |
| Apollo Cast checkout | `6e4b90eb4531c470070b9eb4417c43fd8ceab2c6` |
| Saved assignment, revision 2 | `t-8f08fc300695` |
| Issue preview digest | `32baa2e0a711506172ac72023485f49c1373362539e6ba443803fd7ee2e99a99` |
| Saved source digest | `0bde18838e15b81f4c6f0a685c355837fce66161c9f7d5d15aedaa4e14059357` |
| Fixture base | `be7dff4fd5eaae271a6ed2a96c8397405dc17eee` |
| Check definition | `dd23c52f1a4e917052682cc2ccc3161d4f2881183b4e916f0ab9f4028d7a0d7f` |
| First run | `0c4922a79ec51c48ec79f97c2f255b83bf952a3d66e67289cc623b8ed967d154` |
| First check receipt | `f6e53fdcd0e05a270d5c56ba90fe8edbda738f45728c8f476d14e16ce3044d01` |
| First successor | `9dcd2576a6e936f46758f000e5e34a5e9eb15a926c7a38eb94bff87830930f25` |
| First successor check receipt | `a8637a60490402f11a331919c5b19d9b1284011b8da6ba19c8f94d34035ca655` |
| Original publication attempt | `a-a3867055bbd74f51a7cebe5b7e4bd7ea` |
| Carried publication patch receipt | `31b2f21ee3e92a8be5e43e1614c2ff42a83852574e88fec346d4a31bca0cfdc4` |
| Carried publication scope receipt | `877aaad71147d47ff4ff715e0e413e0af3b0bacab25cb5330e022cc73aa1fbaf` |
| Final successor | `d18ddcd9ed1e4ecb9c5d38a06bc2ef4049ef4a9de2b6616c0a185152001527e1` |
| Final check receipt | `7b52d96c155d68c68dc31bccd22c34e304625d3f2db462304bdca1a62abd25d4` |
| Source-blind tool-free turn proof | `e481aab16c376133f5310ffb2d55981a2c5d1657193c7b370774ad49607c45f0` |
| Tie-order finding | `e63b2eb102bfdf796b932835ae3cb8114bc26971d936ccfa6e5c33cb3b2a3592` |
| Omitted entries finding | `5597bc10bc6e971b0007bb1086cc0f41c3c2e2c352459e4f9d32db1b976aad26` |
| Fixture-approved handoff | `2a615a3c2892bb2622eacba47f2848c004645a5ce27fbebe300e7902a58a4394` |
| Reproduced target tree | `a2e4f2f4b46e702667f5b10469d88573b9466b3b` |
| Exported patch SHA-256, 1,331 bytes | `3383eb891137e816756dbc903b75156511b8c92721552b25bcae50e189f075f1` |
| Exported Markdown SHA-256, 2,535 bytes | `a126d29c38e16ccc07165fab8a15e95e7b21fc9eb674fc4b50d5c7c74cd5f497` |
| Satisfied compatibility run | `c06818263173584b447636e281b0ec75f17fa4ce1449bae272da36a13ae6c7bf` |
| Compatibility receipt | `8e33cd7eeefa410ffe66baec96a41787f625004803c132c7043547713048bb48` |

## Verify the recorded export

For a portable no-account reproduction of the recorded patch (not a repeat of the historical live trial), run from the Apollo Cast checkout:

```sh
python -I -B tests/verify.py --pattern test_baseline_journey.py
```

The test creates and cleans up its own fixture, checks the exact base and target tree, independently applies the patch, validates all five observations and rejects a different base. It also runs the first CSV check. The documented manual procedure follows for inspecting the fixture yourself. Use `python3` or `py -3` if appropriate.

Copy the files inside `fixture/`, including `.gitignore`, into an empty directory.
Run these PowerShell commands there to recreate the recorded base. The dates and
author fields reproduce the Git identity of the disposable fixture. [Fixture files](fixture/)

```powershell
git init --quiet --template= --object-format=sha1
git config core.autocrlf false
git add -- .
$env:GIT_AUTHOR_DATE = '1795747368 +0800'
$env:GIT_COMMITTER_DATE = $env:GIT_AUTHOR_DATE
git -c "user.name=Fixture" -c "user.email=fixture@example.invalid" -c commit.gpgsign=false commit --quiet -m "Release notes baseline"
Remove-Item Env:GIT_AUTHOR_DATE, Env:GIT_COMMITTER_DATE
git rev-parse HEAD
```

Compare the printed commit with **Fixture base** in [Recorded identities](#recorded-identities). Return to the Apollo Cast checkout and set `PROJECT` to the disposable checkout. Verify the [recorded approved patch](reviewed.patch) and compare its result with **Reproduced target tree** in the same table.

```sh
python -I orchestrate.py patch-check examples/0006-release-notes/reviewed.patch --project PROJECT
```

For an independent application check, run these commands in the disposable
checkout. Replace `REVIEWED_PATCH` with the full path to `reviewed.patch`.
Expect the same Git tree and a passing output with `count: 3` and four true observations.

```sh
git apply --index REVIEWED_PATCH
git write-tree
python -X utf8 -B check_release.py .
```

## Repeat the trial

These steps use a historical checkout and a signed-in agent. They can send fixture data to a provider and incur charges. Confirm the [current route limits](../../docs/harness-qualification.md) first. Use the [offline export check](#verify-the-recorded-export) for the recorded patch.

### 1. Prepare a disposable checkout

Keep the checkout containing this guide at its current revision. From its
root, run these PowerShell commands to create a second Apollo Cast checkout
at the trial revision and copy the fixture into its own disposable project.
The JSON inputs and recorded patch stay in the guide's checkout under `$example`.

```powershell
$source = (Get-Location).Path
$example = Join-Path $source 'examples/0006-release-notes'
$trial = Join-Path ([IO.Path]::GetTempPath()) "apollo-release-notes-$([guid]::NewGuid())"
$apollo = Join-Path $trial 'apollo-cast'
$project = Join-Path $trial 'release-notes'
New-Item -ItemType Directory -Path $trial, $project | Out-Null
git clone --no-hardlinks -- $source $apollo
git -C $apollo checkout --detach 6e4b90eb4531c470070b9eb4417c43fd8ceab2c6
Get-ChildItem -LiteralPath (Join-Path $example 'fixture') -Force |
    Copy-Item -Destination $project -Recurse
Set-Location $project
```

Run the `git init` through `git rev-parse HEAD` commands under [Verify the recorded export](#verify-the-recorded-export)
to commit the copied fixture and confirm its base. Then run Apollo Cast from
the pinned checkout for the rest of the trial.

```powershell
$base = git -C $project rev-parse HEAD
Set-Location $apollo
python -I orchestrate.py prepare --project $project --select workspace --select codex --apply
```

### 2. Pin the project check

Save a copy of the check definition under `$trial` with the fixture commit
substituted. Prepare it and use the printed `digest` in place of `CHECK_DIGEST`
to approve the exact definition before opening the UI. [Check definition](check-definition.json)

```powershell
$checkDefinition = Join-Path $trial 'check-definition.json'
$definition = Get-Content -LiteralPath (Join-Path $example 'check-definition.json') -Raw
[IO.File]::WriteAllText($checkDefinition, $definition.Replace('FIXTURE_BASE_COMMIT', $base))
python -I orchestrate.py tool --project $project prepare-project --definition $checkDefinition
python -I orchestrate.py tool --project $project approve CHECK_DIGEST
python -I orchestrate.py ui --project $project
```

### 3. Import the issue

In Setup, open `issue.json` from `$example` as a local GitHub JSON export. Set the
acceptance criteria to the `requested` text in `execution.json` from `$example`.
Assign Codex with provider `chatgpt` to `worker-2`, `worker-3`, and `reviewer-4`,
grant `release-markdown@1.0.0` to `reviewer-4`, and save the assignment.
[Issue JSON](issue.json) · [Execution specification](execution.json)

### 4. Review and correct the plan

In **Crew Portrait → Plan jobs**, use **Import JSON specification** to load
`execution.json` from `$example`. Save the plan draft, preview it, then approve
and start it in Live Office. Inspect the initial check receipt and return `order-markdown`
when the tie-order check fails. For the correction, give that job read access
to `release-contract.txt` and `release_notes.py`.
Ask it to render every entry supplied by the caller, date descending and slug
ascending for equal dates, preserving the existing Markdown format. The caller
already filters publication status. Keep the publication and check jobs fixed.
Preview and approve the amendment and start the successor. A separate caller
context amendment was needed in the recorded run after the first correction
introduced extra filtering. [Amendment and review controls](../../docs/run-review.md#amend-a-reviewed-candidate)

### 5. Verify the downloaded patch

Replay the check handoff, inspect the combined patch and record a fixture
verdict with dispositions for the open findings. Download the approved patch
and summary. Press `Ctrl+C` in PowerShell to stop the UI and return to the pinned
checkout. Set `$downloadedPatch` to the full path of the patch from this trial
and verify it in a fresh fixture clone.

```powershell
$verification = Join-Path $trial 'release-notes-verification'
git clone --no-hardlinks -- $project $verification
git -C $verification checkout --detach $base
python -I orchestrate.py patch-check $downloadedPatch --project $verification
git -C $verification apply --index $downloadedPatch
git -C $verification write-tree
Push-Location $verification
try { python -X utf8 -B check_release.py . } finally { Pop-Location }
```

The recorded reference patch is `reviewed.patch` under `$example`.
[Verify the recorded export](#verify-the-recorded-export) · [Export commands](../../docs/issue-intake.md#export-an-approved-handoff)

### 6. Check command compatibility

For the narrow CLI compatibility check, capture `--help` in each fixture checkout
and commit the resulting `before` and `after` flag arrays as JSON. Configure
that file as the `input_file` for an approved
`removed-cli-options@1.0.0` job, list the job under `satisfaction` and include
a Codex edit to restore missing flags. Run the plan and confirm
`satisfied` with no edit attempts.
[Satisfaction gates](../../docs/run-engine.md#skip-work-when-the-criteria-already-pass)
