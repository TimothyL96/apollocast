# Apollo Cast

Apollo Cast grew out of [cursor-orchestration](https://github.com/TimothyL96/cursor-orchestration).

Apollo Cast is a local workbench for software delivery. Describe what a change should do, start with a ready-made team or customize one in Crew Portrait, and approve the files and tools each job can use. Watch the work in Live Office, review the candidate against check receipts, and take an approved patch to a separate checkout.

[Documentation](docs/README.md) · [Runnable examples](examples/README.md) · [Research and design index](docs/research-index.md)

**Research direction (planned):** a scientifically engineered, local-first, spec-driven AI harness. Reuse qualified native agents and build configurable collective execution, custom roles and saved presets, managed context, independent verification and repeatable comparative experiments. Build the qualified mechanisms and user controls first; improve the intelligent picker and defaults using evidence later. These are roadmap goals, not claims of shipped support or superior performance. See the [design](docs/design-research.md) and [implementation backlog](TODO.md).

## Quick start

Use Git and Python 3.8 or newer. If your Python launcher is `py -3` or `python3`, substitute it for `python`. If you already have the checkout, open a terminal there and start with `doctor`.

```sh
git clone https://github.com/TimothyL96/apollocast.git apollo-cast
cd apollo-cast
python -I orchestrate.py doctor
python -I orchestrate.py prepare --select workspace
python -I orchestrate.py prepare --select workspace --apply
python -I orchestrate.py ui --open
```

`doctor` checks local setup. `prepare` previews the local run directory, and `--apply` creates it. Keep the terminal open while you use the browser. Select **Setup → Team builder** to create an assignment. The [first check](examples/README.md#run-your-first-check) takes you from a saved assignment to a verified CSV receipt using only Git and Python.

Try the optional [example crew](docs/personas.md) for reusable role guidance. Explore [proposed interface concepts](docs/design-research.md#proposed-screen-concepts) for the planned experience, not a screenshot of current support.

Use the [project and team guide](docs/user-guide.md) to work on another Git checkout. See [harness support](docs/harness-qualification.md) for agent jobs and [optional environment settings](.env.example) for configuration.
