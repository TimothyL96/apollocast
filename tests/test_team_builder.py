import concurrent.futures
import copy
import http.client
import io
import json
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from urllib.parse import urlsplit
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "orchestrate.py"
sys.path.insert(0, str(ROOT))

from team_builder import app
from team_builder.model import OPTIONAL_CONTEXT_INPUTS, ROLE_INSTRUCTIONS, validate_team
from team_builder.store import perform


class BuilderTests(unittest.TestCase):
    def test_profile_summary_applies_role_then_member_settings(self):
        from team_builder.store import profile_summary
        team = dict(nodes=[dict(id="worker-1", role="worker", name_mode="custom", name="Ada",
                                settings={"model": "chosen"})], slots=2,
                    defaults={"harness": "codex", "model": "default"},
                    role_defaults={"worker": {"harness": "claude", "model": "role"}})
        member = profile_summary("Example", team, False)["runtime_summary"][0]
        self.assertEqual((member["harness"], member["model"]), ("claude", "chosen"))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "example project"
        self.project.mkdir()
        self.cli("prepare", "--select", "workspace", "--apply")

    def cli(self, *args, data=None, expected=0):
        run = subprocess.run([sys.executable, "-I", str(CLI), *args],
                             cwd=self.project, encoding="utf-8", input=data, capture_output=True, timeout=12)
        self.assertEqual(run.returncode, expected, run.stderr + run.stdout)
        return run.stdout if not expected else run.stderr

    def create(self, profile="Delivery"):
        return json.loads(self.cli("ticket", "create", "--title", "CSV export",
                                   "--criteria", "Include all 33 filtered rows", "--profile", profile))

    def save(self, draft, expected=0):
        result = self.cli("ticket", "update", draft["id"], "--file", "-",
                          data=json.dumps(draft), expected=expected)
        return result if expected else json.loads(result)

    def resolved(self, draft):
        return perform(self.project, "get", {"id": draft["id"]})["team"]["nodes"][-1]

    def test_assignment_starting_team_uses_single_owner_and_honors_explicit_defaults(self):
        solo = json.loads(self.cli("assignment", "create", "--title", "Ordinary agent work"))
        [owner] = solo["team"]["nodes"]
        self.assertEqual(owner["id"], "specialist")
        self.assertEqual(set(owner["custom_role"]["behaviors"]), {"report", "edit", "check"})
        self.assertEqual((owner["settings"], owner["tools"]), ({}, []))
        delivery = perform(self.project, "profile-pin", {"name": "Delivery"})["id"]
        perform(self.project, "profile-default", {"version_id": delivery})
        summary = perform(self.project, "profile-default", {"summary": True})
        self.assertEqual((summary["default"], summary["profile"]["seats"]), (delivery, 4))
        reviewed = perform(self.project, "create", {"title": "Use the reviewed project team", "expected_default": delivery})
        self.assertEqual(len(reviewed["team"]["nodes"]), 4)
        preferred = json.loads(self.cli("assignment", "create", "--title", "Use project settings"))
        self.assertEqual(len(preferred["team"]["nodes"]), 4)
        self.assertEqual(len(self.create("Checks only")["team"]["nodes"]), 0)
        self.assertEqual(len(self.create("Delivery")["team"]["nodes"]), 4)
        perform(self.project, "profile-default", {"version_id": None})
        with self.assertRaisesRegex(ValueError, "project default changed"):
            perform(self.project, "create", {"title": "Stale project choice", "expected_default": delivery})
        self.assertEqual(json.loads(self.cli("assignment", "show", solo["id"])), solo)

    def test_profiles_inherit_settings_but_never_copy_ticket_fields(self):
        original = self.create()
        team = original["team"]
        team["defaults"] = {"provider": "profile-provider", "reasoning": "low"}
        team["role_defaults"] = {"worker": {"reasoning": "medium"}}
        worker = team["nodes"][1]
        worker.update(name_mode="custom", name="River", instructions="Follow the public interface",
                      note="This ticket mentions 33 rows", scope="export/download", needs=["worker-3"],
                      settings={"model": "seat-model"})
        saved = self.save(original)
        self.assertEqual(saved["team"]["nodes"][1]["effective"],
                         {"provider":"profile-provider", "reasoning":"medium", "model":"seat-model"})
        args = ("profile", "save", saved["id"], "--name", "CSV team", "--revision")
        self.cli(*args, "1", expected=1)
        self.cli(*args, str(saved["revision"]))
        self.cli(*args, str(saved["revision"]), expected=1)
        exported = self.cli("profile", "export", "CSV team")
        self.assertEqual(json.loads(exported)["version"], 1)
        for private in ("33 rows", "33 filtered", "export/download", "CSV export", saved["id"]):
            self.assertNotIn(private, exported)
        self.cli("profile", "import", "--name", "Imported team", "--file", "-", data=exported)
        next_ticket = self.create("Imported team")
        reused = next_ticket["team"]["nodes"][1]
        self.assertEqual((reused["name"], reused["instructions"], reused["effective"]),
                         (worker["name"], worker["instructions"], saved["team"]["nodes"][1]["effective"]))
        self.assertEqual((reused["note"], reused["scope"], reused["needs"]), ("", "", []))
        self.assertEqual(self.create("Checks only")["team"]["nodes"], [])

    def test_example_crew_profile_import_keeps_distinct_voices(self):
        path = ROOT / "examples" / "example-crew.profile.json"
        example = json.loads(path.read_text(encoding="utf-8"))["team"]["nodes"]
        self.cli("profile", "import", "--name", "Example crew", "--file", str(path))
        result = self.cli("assignment", "create", "--title", "Review the export flow", "--profile", "Example crew")
        seats = json.loads(result)["team"]["nodes"]
        self.assertEqual(len(seats), 11)
        self.assertEqual(len(seats), len(example))
        self.assertEqual(len({seat["instructions"] for seat in seats}), len(seats))
        self.assertEqual(seats[0]["name"], "Timothy")
        self.assertEqual(len({seat["name"] for seat in seats}), len(seats))
        self.assertTrue(all(not seat.get("settings") for seat in seats))
        self.assertTrue(all(seat["parent"] is None or seat["parent"] in {node["id"] for node in seats}
                            for seat in seats))
        for seat, original in zip(seats, example):
            with self.subTest(seat=seat["id"]):
                self.assertEqual(seat["name_mode"], "custom")
                self.assertEqual(seat["display_name"], original["name"])
                self.assertTrue(seat["instructions"].strip())
                self.assertEqual(seat["instructions"], original["instructions"])
                self.assertEqual(seat["effective"], {})
                self.assertEqual(seat["tools"], [])
        acceptance_seat = next(seat for seat in seats if seat["name"] == "Talia")
        self.assertEqual(acceptance_seat["context"], dict(version=1, mode="source-blind-acceptance", inputs=[]))

    def test_profile_keeps_explicit_and_implicit_seat_context(self):
        draft = self.create()
        implicit, restricted, empty = draft["team"]["nodes"][:3]
        restricted["context"] = dict(version=1, mode="standard", inputs=["source", "role_instructions"])
        restricted["note"] = "ASSIGNMENT_ONLY_CONTEXT"
        empty["context"] = dict(version=1, mode="standard", inputs=[])
        saved = self.save(draft)
        self.cli("profile", "save", saved["id"], "--name", "Scoped crew", "--revision", str(saved["revision"]))
        exported = self.cli("profile", "export", "Scoped crew")
        self.assertNotIn("ASSIGNMENT_ONLY_CONTEXT", exported)
        profile = json.loads(exported)
        self.assertEqual(profile["version"], 2)
        self.cli("profile", "import", "--name", "Reused crew", "--file", "-", data=exported)
        seats = {seat["id"]: seat for seat in self.create("Reused crew")["team"]["nodes"]}
        self.assertNotIn("context", seats[implicit["id"]])
        self.assertEqual(seats[restricted["id"]]["context"]["inputs"], ["role_instructions", "source"])
        self.assertEqual(seats[restricted["id"]]["note"], "")
        self.assertEqual(seats[empty["id"]]["context"]["inputs"], [])
        profile["version"] = 1
        self.assertIn("require profile version 2", self.cli("profile", "import", "--name", "Unsafe profile",
                      "--file", "-", data=json.dumps(profile), expected=1))

    def test_seat_context_rejects_unknown_open_or_incompatible_policies(self):
        draft = self.create()
        for policy in (dict(version=True, mode="standard", inputs=[]),
                       dict(version=1, mode="standard", inputs=["source", "source"]),
                       dict(version=1, mode="standard", inputs=["project_root"]),
                       dict(version=1, mode="standard", inputs=[], grants=["project_root"]),
                       dict(version=1, mode="source-blind-acceptance", inputs=[])):
            with self.subTest(policy=policy):
                draft["team"]["nodes"][1]["context"] = policy
                self.assertIn("context", self.save(draft, expected=1))

    def test_custom_setup_is_inherited_after_profile_export_and_import(self):
        draft = self.create()
        reviewer = draft["team"]["nodes"][-1]
        baseline = "a" * 4000
        reviewer.update(instructions=baseline, note="ASSIGNMENT_ONLY_NOTE", scope="ASSIGNMENT_ONLY_SCOPE",
                        instructions_override=dict(mode="add", text="Report the observed count."),
                        context_override=dict(mode="replace", inputs=["dependency_outputs"]))
        saved = self.save(draft)
        customized = self.resolved(saved)
        effective = baseline + "\n\nReport the observed count."
        self.assertEqual(customized["effective_instructions"], effective)
        self.assertEqual(customized["effective_context"]["inputs"], ["dependency_outputs"])
        self.cli("profile", "save", saved["id"], "--name", "Evidence crew", "--revision", str(saved["revision"]))
        exported = self.cli("profile", "export", "Evidence crew")
        self.assertNotIn("ASSIGNMENT_ONLY_", exported)
        self.assertNotIn("_override", exported)
        document = json.loads(exported)
        self.assertEqual(document["version"], 3)
        for legacy_version in (1, 2):
            old_format = dict(document, version=legacy_version)
            self.assertIn("require profile version 3", self.cli(
                "profile", "import", "--name", "Incorrect profile version", "--file", "-",
                data=json.dumps(old_format), expected=1))
        self.cli("profile", "import", "--name", "Reused evidence crew", "--file", "-", data=exported)
        assignment = self.create("Reused evidence crew")
        self.assertEqual(self.resolved(assignment)["instructions_default"], effective)
        self.assertEqual(self.resolved(assignment)["context_default"]["inputs"], ["dependency_outputs"])

        inherited = assignment["team"]["nodes"][-1]
        inherited.update(instructions_override=dict(mode="add", text="Cite the source identity."),
                         context_override=dict(mode="add", inputs=["source"]))
        added = self.save(assignment)
        self.assertEqual(self.resolved(added)["effective_instructions"], effective + "\n\nCite the source identity.")
        self.assertEqual(self.resolved(added)["effective_context"]["inputs"], ["source", "dependency_outputs"])

        reviewer = added["team"]["nodes"][-1]
        reviewer["instructions_override"] = dict(mode="replace", text="Use the assignment’s own criteria.")
        reviewer.pop("context_override")
        replaced = self.save(added)
        self.assertEqual(self.resolved(replaced)["effective_instructions"], "Use the assignment’s own criteria.")
        self.assertEqual(self.resolved(replaced)["effective_context"]["inputs"], ["dependency_outputs"])
        reviewer = replaced["team"]["nodes"][-1]
        reviewer["instructions_override"] = dict(mode="replace", text="   ")
        reset = self.resolved(self.save(replaced))
        self.assertEqual(reset["effective_instructions"], effective)
        self.assertNotIn("instructions_override", reset)

    def test_legacy_filtered_guidance_is_not_disclosed_by_new_context_changes(self):
        draft = self.create()
        reviewer = draft["team"]["nodes"][-1]
        reviewer.update(instructions="WITHHELD_LEGACY_GUIDANCE",
                        context=dict(version=1, mode="standard", inputs=[]),
                        context_override=dict(mode="add", inputs=["source"]))
        saved = self.resolved(self.save(draft))
        self.assertEqual(saved["effective_instructions"], ROLE_INSTRUCTIONS["reviewer"])
        self.assertEqual(saved["effective_context"]["inputs"], ["source"])

    def test_profiles_pin_explicit_context_and_guidance_even_when_equal_to_role_defaults(self):
        draft = self.create()
        untouched = self.resolved(draft)
        self.assertEqual((untouched["context_default_source"], untouched["instructions_default_source"]),
                         ("role", "role"))
        for mode in ("add", "replace"):
            reviewer = draft["team"]["nodes"][-1]
            reviewer.update(context_override=dict(mode=mode, inputs=list(OPTIONAL_CONTEXT_INPUTS)),
                            instructions_override=dict(mode="replace", text=ROLE_INSTRUCTIONS["reviewer"]))
            draft = self.save(draft)
            name = "Pinned reviewer context " + mode
            self.cli("profile", "save", draft["id"], "--name", name, "--revision", str(draft["revision"]))
            inherited = self.resolved(self.create(name))
            self.assertEqual(inherited["context_default"], untouched["context_default"])
            self.assertEqual(inherited["instructions_default"], untouched["instructions_default"])
            self.assertEqual((inherited["context_default_source"], inherited["instructions_default_source"]),
                             ("profile", "profile"))

    def test_optional_setup_rejects_open_inputs_and_invalid_overrides(self):
        draft = self.create()
        for change in (dict(context_override=dict(mode="add", inputs=["assignment_intent"])),
                       dict(context_override=dict(mode="replace", inputs=["role_instructions"])),
                       dict(context_override=dict(mode="use-default", inputs=[])),
                       dict(context_override=dict(mode="replace", inputs=[{}])),
                       dict(instructions_override=dict(mode="add", text=[])),
                       dict(instructions_override=dict(mode="replace", text="x" * 4001)),
                       dict(instructions_override=dict(mode="add", text="Extra"), instructions="x" * 12000),
                       dict(context_mode="source-blind-acceptance")):
            with self.subTest(fields=tuple(change)):
                team = copy.deepcopy(draft["team"])
                team["nodes"][1].update(change)
                with self.assertRaises(ValueError):
                    validate_team(team)

    def test_full_size_unicode_assignment_show_can_be_edited_and_resaved(self):
        draft = self.create("Custom")
        nodes = draft["team"]["nodes"]
        nodes.extend(dict(id=f"worker-{n}", role="worker", parent="coordinator-1") for n in range(2, 501))
        guidance, addition, note, scope = ("🌳" * 12000, "📖" * 4000, "📌" * 4000, "🔎" * 4000)
        for node in nodes:
            node.update(instructions=guidance, instructions_override=dict(mode="replace", text=addition),
                        note=note, scope=scope)
        args = ("assignment", "update", draft["id"], "--file", "-")
        self.cli(*args, data=json.dumps(draft, ensure_ascii=False))
        shown = self.cli("assignment", "show", draft["id"])
        self.assertLessEqual(len(shown.encode("utf-8")), app.MAX_TEAM_DOCUMENT_BYTES)
        saved = json.loads(self.cli(*args, data=shown.replace('"CSV export"', '"Revised export"', 1)))
        self.assertEqual((saved["revision"], saved["title"]), (3, "Revised export"))
        self.assertEqual(len(saved["team"]["nodes"]), 500)
        for seat in saved["team"]["nodes"]:
            self.assertTrue((seat["instructions"], seat["instructions_override"]["text"],
                             seat["note"], seat["scope"]) == (guidance, addition, note, scope))

    def test_invalid_graph_duplicate_name_and_stale_update_preserve_draft(self):
        draft = self.create()
        for change in ("parent", "dependency", "name"):
            broken = copy.deepcopy(draft)
            one, two = broken["team"]["nodes"][1:3]
            if change == "parent":
                one.update(role="sub-orchestrator", parent=two["id"])
                two.update(role="sub-orchestrator", parent=one["id"])
            elif change == "dependency":
                one["needs"], two["needs"] = [two["id"]], [one["id"]]
            else:
                one.update(name_mode="custom", name="One")
                two.update(name_mode="custom", name="one")
            self.save(broken, expected=1)
        self.assertEqual(self.save(draft)["revision"], 2)
        self.assertIn("changed", self.save(draft, expected=1))
        current = json.loads(self.cli("ticket", "show", draft["id"]))
        self.assertEqual((current["revision"], current["team"]), (2, draft["team"]))

    def test_generated_names_survive_removing_collisions_and_reopening(self):
        draft = self.create("Custom")
        draft["team"]["nodes"] += [
            dict(id=f"worker-{n}", role="worker", parent="coordinator-1", name_mode="generated")
            for n in range(2, 43)]
        saved = self.save(draft)
        names = {s["id"]: s["display_name"] for s in saved["team"]["nodes"]}
        self.assertEqual(len(names), len(set(names.values())))
        # Remove all seats that got their first-choice name; suffixed names stay attached.
        saved["team"]["nodes"] = [s for s in saved["team"]["nodes"]
                                  if s["role"] == "coordinator" or " " in s["display_name"]]
        self.assertGreater(len(saved["team"]["nodes"]), 1)
        self.save(saved)
        reopened = json.loads(self.cli("ticket", "show", draft["id"]))
        for node in reopened["team"]["nodes"]:
            self.assertEqual(node["display_name"], names[node["id"]])

    def test_simultaneous_saves_accept_one_revision(self):
        draft = self.create()
        def attempt(title):
            return subprocess.run([sys.executable, "-I", str(CLI), "ticket", "update",
                                   draft["id"], "--file", "-"], cwd=self.project, text=True,
                                  input=json.dumps(dict(draft, title=title)), capture_output=True, timeout=10)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, ["First edit", "Second edit"]))
        self.assertEqual(sorted(r.returncode for r in results), [0, 1])
        self.assertIn("changed", next(r.stderr for r in results if r.returncode))

    def test_editor_startup_does_not_resolve_the_loopback_address(self):
        output = io.StringIO()
        with mock.patch("socket.getfqdn", side_effect=AssertionError("Unexpected reverse DNS lookup")), \
                mock.patch.object(app.ThreadingHTTPServer, "serve_forever"), redirect_stdout(output):
            app.serve(self.project, 0, False)
        address = urlsplit(output.getvalue().strip())
        self.assertEqual(address.hostname, "127.0.0.1")
        self.assertGreater(address.port, 0)

    def test_document_accepts_bom_and_arrays_but_refuses_ambiguous_inputs(self):
        draft = self.project / "claims.json"
        draft.write_text('[{"claim":"Fixture"}]', encoding="utf-8-sig")
        self.assertEqual(app.read_document(draft), [{"claim": "Fixture"}])
        for invalid in ('[{"v":1,"v":2}]', '{"v":NaN}', '{"v":Infinity}', '{"v":-1e900}'):
            with self.subTest(invalid=invalid):
                draft.write_text(invalid, encoding="utf-8-sig")
                with self.assertRaises(ValueError):
                    app.read_document(draft)

    def test_loopback_editor_shares_cli_storage_and_denies_foreign_requests(self):
        server = subprocess.Popen([sys.executable, "-I", str(CLI), "ui"], cwd=self.project,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            output = queue.Queue()
            threading.Thread(target=lambda: output.put(server.stdout.readline()), daemon=True).start()
            address = urlsplit(output.get(timeout=10).strip())
            self.assertEqual(address.hostname, "127.0.0.1")
            def call(method, path, headers=None, body=None):
                client = http.client.HTTPConnection(address.hostname, address.port, timeout=5)
                try:
                    client.request(method, path, body=body, headers=headers or {})
                    resp = client.getresponse()
                    return resp.status, resp.read()
                finally:
                    client.close()
            self.assertEqual(call("GET", "/")[0], 200)
            self.assertEqual(call("GET", "/", {"Host": "unrelated.invalid"})[0], 404)
            headers = {"X-Builder-Token":address.fragment, "Content-Type":"application/json"}
            body = json.dumps({"title":"From visual editor"})
            self.assertEqual(call("POST", "/api/create", body=body)[0], 403)
            self.assertEqual(call("POST", "/api/create", dict(headers, Origin="https://unrelated.invalid"), body)[0], 403)
            for route, invalid in (("tasks-context", "null"), ("tasks-agent-change", "[]"),
                                   ("create", '{"title":"First","title":"Second"}'),
                                   ("create", '{"title":"Nested","team":{"slots":1,"slots":2}}'),
                                   ("create", '{"title":"Invalid","limit":NaN}'),
                                   ("create", '{"title":"Invalid","limit":1e999}')):
                with self.subTest(route=route, invalid=invalid):
                    code, error = call("POST", "/api/" + route, headers, invalid)
                    self.assertEqual(code, 400)
                    self.assertIn("error", json.loads(error))
            code, data = call("POST", "/api/create", headers, body)
            self.assertEqual(code, 200, data)
            self.assertEqual(json.loads(self.cli("ticket", "list")),
                             [{"id":json.loads(data)["id"], "title":"From visual editor"}])
        finally:
            server.terminate()
            server.communicate(timeout=10)


if __name__ == "__main__":
    unittest.main()
