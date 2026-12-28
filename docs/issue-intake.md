# Issue intake and handoff export

Use a [prepared Git project](user-guide.md#set-up-a-project). Import a source snapshot to start an assignment, then export the approved handoff when the run is reviewed.

**Import is a snapshot.** A later change to the tracker requires a reviewed refresh. It cannot silently rewrite an approved plan. For a local exercise, [reproduce the reviewed release example](../examples/0006-release-notes/README.md#verify-the-recorded-export) without contacting an issue service.

## Preview and import one issue

In **Setup**, check the active project and choose **Import issue**. Select the provider for a local single-issue JSON export, then open the file or paste its contents. To look up a GitHub issue without credentials, enter `OWNER/REPO` and the issue number. Review the normalized source, its provenance, the proposed assignment and the preview SHA-256 before creating the assignment or refreshing its linked source. Applying a live preview reads the issue again to verify that it still matches.

Select **Saved issue** on an assignment to see its imported source and digest. If the upstream issue has changed, preview the newer snapshot before applying a refresh.

The CLI accepts the same inputs.

```sh
python -I orchestrate.py intake --project PROJECT --source github --repository OWNER/REPO --issue 123
python -I orchestrate.py intake --project PROJECT --source github --file github-issue.json
python -I orchestrate.py intake --project PROJECT --source jira --file jira-issue.json
python -I orchestrate.py intake --project PROJECT --source linear --file linear-issue.json
```

For a new assignment, pass `--profile Delivery` to request that team explicitly. Without an explicit profile, intake follows the [project’s starting team](user-guide.md#create-an-assignment). A source refresh leaves the existing team intact.

The preview shows the proposed local assignment and the upstream provider, issue ID, key, URL, title, status, update time and description. Each JSON document is limited to 512 KiB. Descriptions retain up to 16,000 characters and carry a digest of the full normalized text. Jira rich descriptions retain readable text. Review the source fields as data from the service or export. For a file import, those fields come from the file you supply.

Repeat the chosen command with `--apply PREVIEW_DIGEST`, using the `preview_digest` printed by that preview.

```sh
python -I orchestrate.py intake --project PROJECT --source github --file github-issue.json --apply PREVIEW_DIGEST
python -I orchestrate.py assignment --project PROJECT show ASSIGNMENT_ID
```

A new import creates one local assignment with the Delivery profile. The issue title seeds the draft title. Acceptance criteria start empty. Write those criteria and set the team and scope in [Team Builder](user-guide.md#create-an-assignment). The linked snapshot holds the issue description and status.

The service, source site and immutable issue ID identify the link. Reapplying the same snapshot reuses the saved assignment. A newer snapshot can replace the stored source metadata after preview and apply. Its `previous_source` shows the prior title, timestamp and digest. The assignment keeps its local title, acceptance criteria, team and revision. An older snapshot or different content with the same update time is refused. Preview again if the upstream snapshot or local draft changes between preview and apply.

Read an assignment’s saved source metadata, issue description and status from the local database. This lookup works after the export file has been removed or the upstream service becomes unavailable.

```sh
python -I orchestrate.py intake --project PROJECT --assignment ASSIGNMENT_ID
```

### Input formats

| Provider | Live read | Single-issue JSON file |
| --- | --- | --- |
| GitHub | One unauthenticated HTTPS GET to `api.github.com`, with a 10-second timeout and no redirects. [Get an issue REST endpoint](https://docs.github.com/en/rest/issues/issues#get-an-issue) | The issue object with `id`, `number`, `html_url`, `title`, `state`, `updated_at` and optional `body`. |
| Jira | File intake | A [Jira issue response](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/#api-rest-api-3-issue-issueidorkey-get) from a direct Jira site with `id`, `key`, `self` and `fields.summary`, `fields.updated`, optional `fields.description` and `fields.status.name`. `self` uses the site’s `/rest/api/2/issue/…` or `/rest/api/3/issue/…` route. |
| Linear | File intake | A Linear issue object or a [GraphQL response](https://linear.app/developers/graphql) containing `data.issue` with `id`, `identifier`, `url`, `title`, `updatedAt`, optional `description` and `state.name`. |

To try a file import, use [`examples/0006-release-notes/issue.json`](../examples/0006-release-notes/issue.json) as the GitHub JSON input.

Choose a file stored on a local disk. File intake rejects direct UNC and Windows device paths, plus unavailable or remote drive roots on Windows. The operating system can redirect other paths through mounts or links. Intake makes no tracker changes and does not send credentials, post a message, fetch attachments, or dispatch jobs.

## Export an approved handoff

After [independent approval](run-review.md#inspect-and-decide), open **Review decision and exports** in Live Office. **Download handoff summary** saves a shareable Markdown record. For a combined source delivery, **Approved changed paths** lists the reviewed project-relative paths and **Download approved patch** saves the exact changes. Each download revalidates the current approval and saves locally.

On the CLI, use the current approved `HANDOFF_ID`. For redirection, use POSIX shell, Windows Command Prompt, or PowerShell 7.4 and newer to preserve native output bytes. You can also download directly from Live Office.

```sh
python -I orchestrate.py review RUN_ID --project PROJECT --export-handoff HANDOFF_ID > handoff.md
python -I orchestrate.py review RUN_ID --project PROJECT --export-patch HANDOFF_ID > reviewed.patch
python -I orchestrate.py patch-check reviewed.patch --project SECOND_CHECKOUT
```

The first command writes Markdown to standard output. The summary identifies the approved plan and handoff digests, Git commit and local assignment revision. It lists the criterion results and linked evidence jobs, observed job outcomes and receipt or report digests. Built-in scope and CSV checks include counts such as changed paths and observed rows. Candidate entries show content digests and byte lengths. Monetary model cost is unknown. In the prepared project, use `review RUN_ID` for the criteria, `tool receipt RECEIPT_ID` for the full check record and `review RUN_ID --export-candidate PATH` for the exact reviewed file bytes.

The combined patch carries the approved base, target tree, candidate, and handoff IDs. `patch-check` independently applies its bytes using a disposable Git index. Set the second checkout's `HEAD` to the reviewed base to verify the target tree.

The Markdown summarizes verified evidence for sharing. It excludes raw prompts, issue text, assignment prose, candidate paths and contents, receipt inputs and outputs, and reviewer names and notes. The digest identifies the locally verified record. The Markdown does not provide independent access to the local artifacts or publish to a remote service.
