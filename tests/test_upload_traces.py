import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "upload-traces.sh"
MOCK_TOOL = """#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

state_path = Path(os.environ["MOCK_STATE"])
state = json.loads(state_path.read_text()) if state_path.exists() else {}
tool = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["MOCK_CALLS"], "a") as calls:
    calls.write(json.dumps([tool, args]) + "\\n")
assert tool == "az"
if args[:2] == ["storage", "file"]:
    assert "--sas-token" in args
    assert args[args.index("--auth-mode") + 1] == "key"
    account = args[args.index("--account-name") + 1]
    share = args[args.index("--share-name") + 1]
    name = args[args.index("--path") + 1]
    url = f"https://{account}.file.core.windows.net/{share}/{name}"
    if args[2] == "exists":
        if os.environ.get("FAIL_CHECK"):
            print("Authorization failed: HTTP 403", file=sys.stderr)
            sys.exit(1)
        print(os.environ.get("EXISTS_RESULT", "true" if url in state else "false"))
    else:
        assert args[2] == "upload"
        assert url.endswith(".jsonl.tmp")
        assert "--validate-content" in args
        source = args[args.index("--source") + 1]
        state[url] = Path(source).read_text()
        state_path.write_text(json.dumps(state))
        if os.environ.get("FAIL_UPLOAD"):
            sys.exit(1)
else:
    assert args[0] == "rest"
    assert args[args.index("--method") + 1] == "put"
    assert "--skip-authorization-header" in args
    request_url = args[args.index("--url") + 1]
    assert "api-version=2026-10-06" in request_url
    assert "sv=2022-11-02" in request_url
    assert "x-ms-version=2026-10-06" in args
    assert "x-ms-file-rename-replace-if-exists=false" in args
    url = request_url.split("?")[0]
    source = next(a.split("=", 1)[1] for a in args
                  if a.startswith("x-ms-file-rename-source="))
    assert source in state
    assert url not in state
    if os.environ.get("FAIL_RENAME"):
        sys.exit(22)
    state[url] = state.pop(source)
    state_path.write_text(json.dumps(state))
"""


class UploadTracesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        tools = self.root / "bin"
        tools.mkdir()
        tool = tools / "az"
        tool.write_text(MOCK_TOOL)
        tool.chmod(0o755)
        self.env = dict(
            os.environ,
            PATH=f"{tools}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.root),
            AZURE_STORAGE_SAS_TOKEN="?sv=2022-11-02&sp=rcwd&sig=test",
            MOCK_STATE=str(self.root / "state.json"),
            MOCK_CALLS=str(self.root / "calls.jsonl"),
        )
        self.backup = self.root / "traces-demo-agent-2026-11-22-size.jsonl"

    def run_upload(self, content, **environment):
        self.backup.write_text(content)
        return subprocess.run(
            self.command(),
            env=dict(self.env, **environment),
            text=True,
            capture_output=True,
        )

    def command(self):
        return ["bash", str(SCRIPT), "testaccount", "replay", "site-01", str(self.backup)]

    def state(self):
        path = Path(self.env["MOCK_STATE"])
        return json.loads(path.read_text()) if path.exists() else {}

    def calls(self):
        path = Path(self.env["MOCK_CALLS"])
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_normalizes_and_publishes_then_skips_rerun(self):
        content = '\n{ "resourceSpans": [] }\n{"resourceSpans":[]}'
        result = self.run_upload(content)
        self.assertEqual(result.returncode, 0, result.stderr)
        clean = '{"resourceSpans":[]}\n{"resourceSpans":[]}\n'
        digest = hashlib.sha256(clean.encode()).hexdigest()
        destination = f"https://testaccount.file.core.windows.net/replay/traces-site-01-{digest}.jsonl"
        self.assertEqual(self.state(), {destination: clean})
        self.assertEqual(self.backup.read_text(), content)
        result = self.run_upload(content)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Already published", result.stdout)
        self.assertEqual(sum(args[:3] == ["storage", "file", "upload"]
                             for _, args in self.calls()), 1)
        self.assertEqual(list(self.root.glob("upload-traces.*")), [])

    def test_invalid_record_after_valid_record_never_uploads(self):
        result = self.run_upload('{"resourceSpans":[]}\n{"resourceSpans":[')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Validation failed", result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.state(), {})

    def test_rejects_nonobject_and_oversized_records(self):
        for content in ("[]", json.dumps({"payload": "x" * 1048576})):
            with self.subTest(content_length=len(content)):
                result = self.run_upload(content)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.calls(), [])

    def test_empty_backup_is_not_uploaded(self):
        result = self.run_upload("\n  \n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [])

    def test_active_filename_is_rejected(self):
        self.backup = self.root / "traces-demo-agent.jsonl"
        result = self.run_upload('{"resourceSpans":[]}\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_failed_upload_never_publishes(self):
        result = self.run_upload('{"resourceSpans":[]}\n', FAIL_UPLOAD="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(all(url.endswith(".tmp") for url in self.state()))
        self.assertFalse(any(args[0] == "rest" for _, args in self.calls()))

    def test_authorization_failure_does_not_upload(self):
        result = self.run_upload('{"resourceSpans":[]}\n', FAIL_CHECK="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTP 403", result.stderr)
        self.assertFalse(any(args[:3] == ["storage", "file", "upload"]
                             for _, args in self.calls()))

    def test_unexpected_existence_result_does_not_upload(self):
        result = self.run_upload('{"resourceSpans":[]}\n', EXISTS_RESULT="null")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unexpected existence-check response", result.stderr)
        self.assertFalse(any(args[:3] == ["storage", "file", "upload"]
                             for _, args in self.calls()))

    def test_failed_rename_can_be_retried(self):
        content = '{"resourceSpans":[]}\n'
        result = self.run_upload(content, FAIL_RENAME="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(all(url.endswith(".tmp") for url in self.state()))
        result = self.run_upload(content)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.state()), 1)
        self.assertTrue(all(url.endswith(".jsonl") for url in self.state()))

    def test_preserves_unicode_and_lf_bytes(self):
        content = '{"resourceSpans":[],"label":"caf\\u00e9"}'
        result = self.run_upload(content)
        self.assertEqual(result.returncode, 0, result.stderr)
        clean = '{"resourceSpans":[],"label":"caf\u00e9"}\n'
        digest = hashlib.sha256(clean.encode()).hexdigest()
        destination = f"https://testaccount.file.core.windows.net/replay/traces-site-01-{digest}.jsonl"
        self.assertEqual(self.state(), {destination: clean})


class PowerShellUploadTracesTests(UploadTracesTests):
    def command(self):
        return [
            "pwsh", "-NoProfile", "-File", str(SCRIPT.with_suffix(".ps1")),
            "-StorageAccount", "testaccount", "-Share", "replay",
            "-SourceId", "site-01", "-Backup", str(self.backup),
        ]

    def test_expands_backup_wildcard(self):
        self.backup.write_text('{"resourceSpans":[]}')
        result = subprocess.run(
            self.command()[:-1] + [str(self.root / "traces-*-size.jsonl")],
            env=self.env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.state()), 1)


if __name__ == "__main__":
    unittest.main()
