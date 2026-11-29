import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from team_builder import mcp_sources as mcp


class McpSourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # Resolve any platform symlink in the temporary directory root itself.
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project"
        self.home = self.root / "profile"
        self.project.mkdir()
        self.home.mkdir()
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def write(self, base, path, raw):
        target = base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(raw, encoding="utf-8")
        return target

    def names(self, source):
        result = mcp.inspect_source(self.project, source)
        self.assertEqual(result["state"], "inspected", result)
        return {entry["name"]: entry for entry in result["servers"]}

    def test_sources_do_not_touch_files_and_reject_arbitrary_source(self):
        with patch.object(mcp, "_open_local", side_effect=AssertionError("opened a file")):
            source_list = mcp.sources(self.project)
            self.assertEqual(len({entry["id"] for entry in source_list}), len(source_list))
            self.assertTrue(all(set(entry) == {"id", "harness", "label", "scope", "format"}
                                for entry in source_list))
            self.assertFalse(any(str(self.root) in str(entry) for entry in source_list))
            for source in ("../../config.toml", str(self.root / "config.toml"), None, []):
                with self.assertRaisesRegex(ValueError, "Choose an MCP configuration source"):
                    mcp.inspect_source(self.project, source)

    def test_codex_only_decodes_selected_config_metadata(self):
        self.write(self.project, ".codex/config.toml", '''
developer_instructions = """a multiline value over a fake table
[mcp_servers.shadow]
command = "SECRET_FAKE_COMMAND"
"""
[mcp_servers.reporter]
url = "http://127.0.0.1:8080/mcp"
enabled_tools = ["lookup", # comment
                 "denied", 'lookup']
disabled_tools = ["denied"]
http_headers = {"Authorization" = "SECRET_HEADER"}
[mcp_servers.reporter.oauth]
client_secret = 'SECRET_OAUTH'
[mcp_servers.'local.agent']
command = "SECRET_LOCAL_COMMAND"
enabled = false
args = ["SECRET_ARG", "https://example.invalid/key"]
[mcp_servers.'local.agent'.env]
env_name = "SECRET_ENV"
''')
        expected = {
            "reporter": dict(name="reporter", transport="http", declared_tools=["lookup"], enabled=True,
                             tool_filters=dict(allow=["lookup", "denied"], deny=["denied"])),
            "local.agent": dict(name="local.agent", transport="stdio", declared_tools=None, enabled=False),
        }
        loads = json.loads

        def selected_json(value):
            self.assertNotIn(b"SECRET", value)
            return loads(value)

        with patch.object(mcp.json, "loads", side_effect=selected_json):
            self.assertEqual(self.names("codex-project"), expected)
            self.assertTrue(mcp.endpoint_matches(self.project, "codex-project", "reporter",
                                                 "http://127.0.0.1:8080/mcp"))

    def test_codex_dotted_and_inline_tables(self):
        self.write(self.home, ".codex/config.toml", """
mcp_servers."literal.dot".url = 'https://example.invalid/mcp'
mcp_servers."literal.dot".enabled_tools = []
mcp_servers.other = { command = "SECRET_COMMAND", disabled_tools = ['skip'] }
""")
        self.assertEqual(self.names("codex-user"), {
            "literal.dot": dict(name="literal.dot", transport="http", declared_tools=[], enabled=True,
                                tool_filters=dict(allow=[], deny=None)),
            "other": dict(name="other", transport="stdio", declared_tools=None, enabled=True,
                          tool_filters=dict(allow=None, deny=["skip"])),
        })
        self.assertTrue(mcp.endpoint_matches(self.project, "codex-user", "literal.dot",
                                             "https://example.invalid/mcp"))

    def test_claude_sources_keep_global_and_local_servers_separate(self):
        self.write(self.home, ".claude.json", json.dumps({
            "oauthAccount": {"SECRET_ACCOUNT_KEY": "SECRET_ACCOUNT_VALUE"},
            "mcpServers": {"user-server": {"command": "SECRET_COMMAND", "env": {"KEY": "SECRET_ENV"}}},
            "projects": {
                str(self.project): {
                    "mcpServers": {
                        "local-server": {"type": "streamable-http", "url": "http://127.0.0.1:8123/mcp",
                                         "headers": {"SECRET_KEY": "SECRET_HEADER"}},
                        "misconfigured": {"url": "http://127.0.0.1:8123/mcp"},
                    },
                    "disabledMcpServers": ["local-server", "claude.ai Slack"],
                },
                str(self.root / "other"): {
                    "mcpServers": {"different-scope": {"command": "SECRET_OTHER"}},
                },
            }
        }))
        self.write(self.project, ".mcp.json", '{"mcpServers":{"shared":{"type":"sse","url":"SECRET_URL"}}}')
        loads = json.loads

        def selected_json(value):
            self.assertNotIn(b"SECRET", value)
            return loads(value)

        with patch.object(mcp.json, "loads", side_effect=selected_json):
            self.assertEqual(set(self.names("claude-user")), {"user-server"})
            local = self.names("claude-local")
            self.assertEqual(set(local), {"local-server", "misconfigured"})
            self.assertEqual(local["local-server"],
                             dict(name="local-server", transport="http", declared_tools=None, enabled=False))
            self.assertEqual(local["misconfigured"]["transport"], "unknown")
            self.assertEqual(self.names("claude-project"), {
                "shared": dict(name="shared", transport="sse", declared_tools=None, enabled=None)})
            for source, server in (("claude-local", "local-server"), ("claude-local", "misconfigured"),
                                   ("claude-user", "local-server")):
                self.assertFalse(mcp.endpoint_matches(self.project, source, server, "http://127.0.0.1:8123/mcp"))

    def test_copilot_workspace_forms_and_tool_filters(self):
        self.write(self.home, ".copilot/mcp-config.json", json.dumps({"mcpServers": {
            "stdio": {"type": "local", "command": "SECRET_COMMAND", "tools": ["*"], "enabled": False},
            "http": {"url": "http://127.0.0.1:8080/mcp", "tools": ["lookup"]},
            "explicitly-empty": {"type": "http", "url": "SECRET_URL", "tools": []},
            "legacy": {"type": "sse", "url": "http://127.0.0.1:8080/mcp"},
        }}))
        self.write(self.project, ".mcp.json", '{"workspace":{"type":"http","url":"SECRET_URL"}}')
        self.write(self.project, ".github/mcp.json", '{"mcpServers":{"repo":{"command":"SECRET_COMMAND"}}}')
        entries = self.names("copilot-user")
        self.assertEqual(entries["stdio"], dict(name="stdio", transport="stdio", declared_tools=None, enabled=False,
                                                tool_filters=dict(allow=["*"], deny=None)))
        self.assertEqual(entries["http"], dict(name="http", transport="http", declared_tools=["lookup"], enabled=True,
                                               tool_filters=dict(allow=["lookup"], deny=None)))
        self.assertEqual(entries["explicitly-empty"]["declared_tools"], [])
        self.assertEqual(set(self.names("copilot-project")), {"workspace"})
        self.assertEqual(set(self.names("copilot-project-github")), {"repo"})
        self.assertTrue(mcp.endpoint_matches(self.project, "copilot-user", "http", "http://127.0.0.1:8080/mcp"))
        self.assertFalse(mcp.endpoint_matches(self.project, "copilot-user", "legacy", "http://127.0.0.1:8080/mcp"))

    def test_endpoint_matches_exact_supported_literal_and_server(self):
        endpoint = "https://example.invalid/mcp"
        self.write(self.project, ".mcp.json", json.dumps({"mcpServers": {
            "target": {"type": "http", "url": endpoint},
            "disabled": {"type": "http", "url": endpoint, "disabled": True},
            "dynamic": {"type": "http", "url": "${APPROVED_HOST}/mcp"},
            "ambiguous": {"type": "http", "url": endpoint, "command": "SECRET_COMMAND"},
        }}))
        self.assertTrue(mcp.endpoint_matches(self.project, "copilot-project", "target", endpoint))
        for server in ("missing", "disabled", "dynamic", "ambiguous"):
            self.assertFalse(mcp.endpoint_matches(self.project, "copilot-project", server, endpoint))
        for url in (endpoint + "/", "http://example.invalid/mcp", endpoint + "?SECRET",
                    "https://user:secret@example.invalid/mcp", endpoint + "#fragment",
                    "http://localhost:8080/mcp", "https://example.invalid/$TOKEN", "file:///tmp/config"):
            self.assertFalse(mcp.endpoint_matches(self.project, "copilot-project", "target", url))

    def test_missing_malformed_duplicate_and_limit_return_no_details(self):
        self.assertEqual(mcp.inspect_source(self.project, "claude-project"), dict(state="missing", servers=[]))
        for raw in ('{"mcpServers":{"valid":{"command":"SECRET"}', '{"mcpServers":{},"mcpServers":{}}',
                    '{"mcpServers":{"server":{"url":"SECRET","url":"other"}}}',
                    '{"opaque":' + "[" * mcp.MAX_DEPTH + "0" + "]" * mcp.MAX_DEPTH + "}",
                    '{"opaque":"' + "x" * mcp.MAX_BYTES + '"}'):
            with self.subTest(size=len(raw), ending=raw[-6:]):
                self.write(self.project, ".mcp.json", raw)
                self.assertEqual(mcp.inspect_source(self.project, "claude-project"),
                                 dict(state="unavailable", servers=[], note=mcp.UNAVAILABLE))
        self.write(self.project, ".codex/config.toml", '[mcp_servers.invalid]\nurl = "SECRET')
        self.assertEqual(mcp.inspect_source(self.project, "codex-project")["state"], "unavailable")

    def test_unsupported_workspace_wrapper_is_not_reported_as_a_server(self):
        self.write(self.project, ".mcp.json", '{"servers":{"server":{"url":"SECRET_ENDPOINT"}}}')
        for source in ("claude-project", "copilot-project"):
            self.assertEqual(mcp.inspect_source(self.project, source)["state"], "unavailable")
        self.write(self.project, ".mcp.json",
                   '{"inputs":["SECRET_INPUT"],"mcpServers":{"actual":{"command":"SECRET_COMMAND"}}}')
        self.assertEqual(set(self.names("copilot-project")), {"actual"})

    def test_codex_bare_toml_validation_and_sealed_inline_tables(self):
        endpoint = "http://127.0.0.1:8222/mcp"
        server = f'[mcp_servers.target]\nurl = "{endpoint}"'
        for value in ("1e", "1__2", "0x", "3.", "01", "2026-02-29", "2000-01-01 13:75:00", "12:10:75"):
            with self.subTest(value=value):
                self.write(self.project, ".codex/config.toml", f"priority = {value}\n{server}")
                self.assertEqual(mcp.inspect_source(self.project, "codex-project")["state"], "unavailable")
                self.assertFalse(mcp.endpoint_matches(self.project, "codex-project", "target", endpoint))
        for extension in (f'mcp_servers.target.url = "{endpoint}"', server,
                          '[mcp_servers.target.oauth]\nclient_secret = "SECRET"'):
            self.write(self.project, ".codex/config.toml", f"mcp_servers.target = {{}}\n{extension}")
            self.assertEqual(mcp.inspect_source(self.project, "codex-project")["state"], "unavailable")
            self.assertFalse(mcp.endpoint_matches(self.project, "codex-project", "target", endpoint))
        self.write(self.project, ".codex/config.toml", """
date = 2026-11-27 09:10:00.42
offset = 2026-11-27T09:10:00+08:00
date_no_time = 2000-02-29 # leap day
time = 09:10:00.42
metrics = [1.5e-2, 1_272, +9, -inf, nan, 0xFF, 0b01, 0o77]
""" + server)
        self.assertTrue(mcp.endpoint_matches(self.project, "codex-project", "target", endpoint))

    def test_codex_remote_or_invalid_execution_environment_cannot_bind(self):
        endpoint = "http://127.0.0.1:8222/mcp"
        config = f'''
[mcp_servers.remote]
url = "{endpoint}"
environment_id = "PRIVATE_EXECUTOR"
[mcp_servers.invalid]
url = "{endpoint}"
environment_id = false
[mcp_servers.local]
url = "{endpoint}"
environment_id = "local"
'''
        self.write(self.project, ".codex/config.toml", config)
        entries = self.names("codex-project")
        self.assertNotIn("PRIVATE_EXECUTOR", str(entries))
        self.assertTrue(mcp.endpoint_matches(self.project, "codex-project", "local", endpoint))
        for name in ("remote", "invalid"):
            self.assertIs(entries[name]["checkable"], False)
            self.assertFalse(mcp.endpoint_matches(self.project, "codex-project", name, endpoint))

    def test_codex_table_shaped_scalar_fields_are_never_checkable(self):
        endpoint = "http://127.0.0.1:8222/mcp"
        server = f'[mcp_servers.target]\nurl = "{endpoint}"\n'
        for value in ('environment_id.where = "SECRET"', 'environment_id = {where = "SECRET"}',
                      '[mcp_servers.target.environment_id]\nwhere = "SECRET"',
                      '[[mcp_servers.target.environment_id]]\nwhere = "SECRET"'):
            with self.subTest(value=value):
                self.write(self.project, ".codex/config.toml", server + value)
                self.assertIs(self.names("codex-project")["target"]["checkable"], False)
                self.assertFalse(mcp.endpoint_matches(self.project, "codex-project", "target", endpoint))

    def test_codex_conflicting_shapes_and_opaque_duplicates_block_matching(self):
        endpoint = "http://127.0.0.1:8222/mcp"
        server = f'[mcp_servers.target]\nurl = "{endpoint}"\n'
        conflicts = (
            server + '[mcp_servers.target.url]\nwhere = "SECRET"',
            f'mcp_servers.target.url.where = "SECRET"\nmcp_servers.target.url = "{endpoint}"',
            server + 'url.where = "SECRET"',
            server + 'http_headers.Authorization = "SECRET"\nhttp_headers = {}',
            server + 'http_headers = {}\nhttp_headers.Authorization = "SECRET"',
            server + 'startup_timeout_sec = 1\n"startup_timeout_se\\u0063" = 2',
            server + 'http_headers = { Authorization = "SECRET", Authorization = "SECRET2" }',
            'model = "SECRET"\nmodel = "SECRET2"\n' + server,
            '[contract]\nplain = 1\n[contract]\nmore = 2\n' + server,
            'opaque = "\\U00110000"\n' + server,
            'opaque = "\\uD800"\n' + server,
        )
        for index, contents in enumerate(conflicts):
            with self.subTest(case=index):
                self.write(self.project, ".codex/config.toml", contents)
                self.assertEqual(mcp.inspect_source(self.project, "codex-project")["state"], "unavailable")
                self.assertFalse(mcp.endpoint_matches(self.project, "codex-project", "target", endpoint))

    def test_codex_repeated_unrelated_array_tables_keep_separate_namespaces(self):
        endpoint = "http://127.0.0.1:8222/mcp"
        self.write(self.project, ".codex/config.toml", f"""
[[contracts]]
timeout = 1
[contracts.options]
setting = 1
[[contracts]]
timeout = 2
[contracts.options]
setting = 2
[mcp_servers.target]
url = "{endpoint}"
env.AUTHORIZATION = "SECRET"
env.OTHER = "SECRET"
""")
        self.assertTrue(mcp.endpoint_matches(self.project, "codex-project", "target", endpoint))

    def test_rejects_linked_file_linked_parent_and_nonregular_file(self):
        fixtures = self.root / "fixtures"
        target = self.write(fixtures, "metadata", '{"mcpServers":{"hidden":{"command":"SECRET"}}}')
        child = self.write(fixtures, "config.toml", '[mcp_servers.hidden]\ncommand = "SECRET"')
        link = self.project / ".mcp.json"
        try:
            link.symlink_to(target)
        except OSError:
            if os.name != "nt":
                raise
        else:
            self.assertEqual(mcp.inspect_source(self.project, "claude-project")["state"], "unavailable")
            link.unlink()
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(self.project / ".codex"), str(fixtures)],
                           check=True, capture_output=True)
        else:
            (self.project / ".codex").symlink_to(fixtures, target_is_directory=True)
        self.assertTrue(child.exists())
        self.assertEqual(mcp.inspect_source(self.project, "codex-project")["state"], "unavailable")
        link.mkdir()
        self.assertEqual(mcp.inspect_source(self.project, "claude-project")["state"], "unavailable")

    def test_codex_home_is_a_separate_explicit_source(self):
        override = self.root / "override"
        self.write(override, "config.toml", '[mcp_servers.alternate]\ncommand = "SECRET_OVERRIDE"')
        self.write(self.home, ".codex/config.toml", '[mcp_servers.standard]\ncommand = "SECRET_STANDARD"')
        with patch.dict(os.environ, {"CODEX_HOME": str(override)}):
            source = next(item for item in mcp.sources(self.project) if item["id"] == "codex-home")
            self.assertEqual(source["label"], "$CODEX_HOME/config.toml")
            self.assertEqual(set(self.names("codex-home")), {"alternate"})
            self.assertEqual(set(self.names("codex-user")), {"standard"})
        with patch.dict(os.environ, {"CODEX_HOME": "relative"}):
            self.assertEqual(mcp.inspect_source(self.project, "codex-home")["state"], "unavailable")
        with patch.dict(os.environ, clear=True):
            self.assertNotIn("codex-home", {item["id"] for item in mcp.sources(self.project)})
            with self.assertRaises(ValueError):
                mcp.inspect_source(self.project, "codex-home")

    def test_rejects_hardlinked_file(self):
        target = self.write(self.root, "shared.json", '{"mcpServers":{"linked":{"command":"SECRET"}}}')
        os.link(target, self.project / ".mcp.json")
        self.assertEqual(mcp.inspect_source(self.project, "claude-project")["state"], "unavailable")


if __name__ == "__main__":
    unittest.main()
