import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "upload-traces.sh"
DELEGATION_SAS = "sv=2026-10-06&sp=rw&sr=s&spr=https&skoid=test-issuer&sks=f&sig=test"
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
if args[:3] == ["storage", "share", "generate-sas"]:
    assert args[args.index("--permissions") + 1] == "rw"
    assert "--https-only" in args
    assert args[args.index("--auth-mode") + 1] == "login"
    assert "--as-user" in args
    assert "--backup-intent" in args
    assert "--user-delegation-oid" not in args
    assert not os.environ.get("AZURE_STORAGE_SAS_TOKEN")
    assert not os.environ.get("AZURE_STORAGE_KEY")
    assert not os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
    assert "--start" not in args
    if os.environ.get("FAIL_SAS"):
        sys.exit(1)
    print(os.environ.get("SAS_RESULT", "__DELEGATION_SAS__"))
elif args[:2] == ["storage", "file"]:
    assert "--sas-token" in args
    assert args[args.index("--auth-mode") + 1] == "key"
    assert "--backup-intent" in args, "MissingRequiredHeader: x-ms-file-request-intent"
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
        state[url] = Path(source).read_text(encoding="utf-8")
        state_path.write_text(json.dumps(state))
        if os.environ.get("FAIL_UPLOAD"):
            sys.exit(1)
else:
    assert args[0] == "rest"
    assert args[args.index("--method") + 1] == "put"
    assert "--skip-authorization-header" in args
    request_url = args[args.index("--url") + 1]
    assert "api-version=2026-10-06" in request_url
    assert "skoid=test-issuer" in request_url
    assert "x-ms-version=2026-10-06" in args
    assert "x-ms-file-request-intent=backup" in args, "MissingRequiredHeader: x-ms-file-request-intent"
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
""".replace("__DELEGATION_SAS__", DELEGATION_SAS)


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
        if os.name == "nt":
            (tools / "az.cmd").write_text(
                f'@echo off\n"{sys.executable}" "{tool}" %*\n'
            )
        self.env = dict(
            os.environ,
            PATH=f"{tools}{os.pathsep}{os.environ['PATH']}",
            TMPDIR=str(self.root),
            AZURE_STORAGE_SAS_TOKEN=f"?{DELEGATION_SAS}",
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
        # A compact {"payload":"..."} record is 14 bytes longer than its payload.
        for content in ("[]", json.dumps({"payload": "x" * 921587})):
            with self.subTest(content_length=len(content)):
                result = self.run_upload(content)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.calls(), [])

    def test_accepts_record_at_size_limit(self):
        result = self.run_upload(json.dumps({"payload": "x" * 921586}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sum(args[:3] == ["storage", "file", "upload"]
                             for _, args in self.calls()), 1)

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
    def setUp(self):
        if not shutil.which("pwsh"):
            self.skipTest("Install pwsh")
        super().setUp()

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

    def test_preserves_sas_in_storage_arguments_and_rename_url(self):
        sas = DELEGATION_SAS.replace(
            "sig=test", "skt=2026-11-29T22%3A00%3A00Z&sig=test%2Bvalue%2Fmore%3D"
        )
        result = self.run_upload('{"resourceSpans":[]}\n', AZURE_STORAGE_SAS_TOKEN=f"?{sas}")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 3)
        for _, arguments in calls[:2]:
            self.assertEqual(arguments[arguments.index("--sas-token") + 1], sas)
        arguments = calls[2][1]
        url = arguments[arguments.index("--url") + 1]
        self.assertTrue(url.endswith(f"?comp=rename&api-version=2026-10-06&{sas}"))


class CreateUploadSasTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        tool = self.root / "az"
        tool.write_text(MOCK_TOOL)
        tool.chmod(0o755)
        self.env = dict(
            os.environ,
            PATH=f"{self.root}{os.pathsep}{os.environ['PATH']}",
            AZURE_STORAGE_SAS_TOKEN="existing-token-must-not-be-used-to-sign",
            AZURE_STORAGE_KEY="existing-key-must-not-be-used-to-sign",
            AZURE_STORAGE_CONNECTION_STRING="existing-connection-must-not-be-used-to-sign",
            MOCK_STATE=str(self.root / "state.json"),
            MOCK_CALLS=str(self.root / "calls.jsonl"),
        )

    def run_helper(self, *arguments, account="testaccount", share="replay", **environment):
        return subprocess.run(
            ["bash", str(SCRIPT.parent / "create-upload-sas.sh"),
             account, share, *arguments],
            env=dict(self.env, **environment), text=True, capture_output=True,
        )

    def test_default_expiry_and_minimum_permissions(self):
        from datetime import datetime, timezone

        before = datetime.now(timezone.utc).timestamp()
        result = self.run_helper()
        after = datetime.now(timezone.utc).timestamp()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{DELEGATION_SAS}\n")
        calls = [json.loads(line) for line in Path(self.env["MOCK_CALLS"]).read_text().splitlines()]
        self.assertEqual(len(calls), 1)
        arguments = calls[0][1]
        for flag in ("--as-user", "--backup-intent", "--https-only"):
            self.assertIn(flag, arguments)
        for flag, value in (("--permissions", "rw"), ("--auth-mode", "login"),
                            ("--account-name", "testaccount"), ("--name", "replay")):
            self.assertEqual(arguments[arguments.index(flag) + 1], value)
        self.assertNotIn("--user-delegation-oid", arguments)
        expiry = datetime.strptime(arguments[arguments.index("--expiry") + 1],
                                   "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        self.assertGreaterEqual(expiry, before + 3600 - 1)
        self.assertLessEqual(expiry, after + 3600)

    def test_custom_validity(self):
        from datetime import datetime, timezone

        before = datetime.now(timezone.utc).timestamp()
        result = self.run_helper("15")
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = json.loads(Path(self.env["MOCK_CALLS"]).read_text())[1]
        expiry = datetime.strptime(arguments[arguments.index("--expiry") + 1],
                                   "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        self.assertGreaterEqual(expiry, before + 900 - 1)
        self.assertLessEqual(expiry, datetime.now(timezone.utc).timestamp() + 900)

    def test_invalid_validity_never_generates_token(self):
        for minutes in ("0", "-1", "1.5", "not-a-number", "10081", "999999999999999"):
            with self.subTest(minutes=minutes):
                result = self.run_helper(minutes)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertFalse(Path(self.env["MOCK_CALLS"]).exists())

    def test_validity_boundaries(self):
        from datetime import datetime, timezone

        for minutes in ("1", "10080"):
            with self.subTest(minutes=minutes):
                before = datetime.now(timezone.utc).timestamp()
                result = self.run_helper(minutes)
                self.assertEqual(result.returncode, 0, result.stderr)
                arguments = json.loads(Path(self.env["MOCK_CALLS"]).read_text().splitlines()[-1])[1]
                expiry = datetime.strptime(arguments[arguments.index("--expiry") + 1],
                                           "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
                self.assertGreaterEqual(expiry, before + int(minutes) * 60 - 1)
                self.assertLessEqual(expiry, datetime.now(timezone.utc).timestamp() + int(minutes) * 60)

    def test_invalid_resource_names_never_generate_token(self):
        for account, share in (("Testaccount", "replay"), ("ab", "replay"),
                               ("testaccount", "Replay"), ("testaccount", "-replay"),
                               ("testaccount\n", "replay")):
            with self.subTest(account=account, share=share):
                result = self.run_helper(account=account, share=share)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertFalse(Path(self.env["MOCK_CALLS"]).exists())

    def test_generation_failure_has_no_token_output(self):
        result = self.run_helper(FAIL_SAS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("SAS generation failed", result.stderr)

    def test_rejects_unexpected_scope_permissions_and_protocol(self):
        for token in ("", DELEGATION_SAS.replace("sp=rw", "sp=rwd"),
                      DELEGATION_SAS.replace("sr=s", "sr=f"),
                      DELEGATION_SAS.replace("spr=https", "spr=http")):
            with self.subTest(token=token):
                result = self.run_helper(SAS_RESULT=token)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_rejects_account_key_signed_or_user_bound_sas(self):
        for token in ("sp=rw&sr=s&spr=https&sig=test",
                      f"{DELEGATION_SAS}&sduoid=test-uploader"):
            with self.subTest(token=token):
                result = self.run_helper(SAS_RESULT=token)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")


class PowerShellCreateUploadSasTests(CreateUploadSasTests):
    def run_helper(self, *arguments, account="testaccount", share="replay", **environment):
        parameters = {"StorageAccount": account, "Share": share}
        if arguments:
            parameters["ValidityMinutes"] = arguments[0]
        (self.root / "parameters.json").write_text(json.dumps(parameters))
        (self.root / "run.ps1").write_text("""
$ErrorActionPreference = 'Stop'
$parameters = Get-Content -Raw "$env:MOCK_DIR/parameters.json" | ConvertFrom-Json -AsHashtable
$before = @{}
foreach ($name in 'AZURE_STORAGE_SAS_TOKEN', 'AZURE_STORAGE_KEY', 'AZURE_STORAGE_CONNECTION_STRING') {
    $before[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
try {
    & $env:TARGET_SCRIPT @parameters
}
finally {
    $restored = @{}
    foreach ($name in $before.Keys) {
        $restored[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') -ceq $before[$name]
    }
    $restored | ConvertTo-Json | Set-Content "$env:MOCK_DIR/restored.json"
}
""")
        env = dict(self.env, **environment, MOCK_DIR=str(self.root),
                   TARGET_SCRIPT=str(SCRIPT.parent / "create-upload-sas.ps1"))
        if shutil.which("pwsh"):
            command = ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(self.root / "run.ps1")]
        else:
            image = os.environ.get("POWERSHELL_TEST_IMAGE")
            if not image:
                self.skipTest("Install pwsh or set POWERSHELL_TEST_IMAGE")
            # The isolated PowerShell image has no Python; record argv for host assertions.
            (self.root / "az").write_text("""#!/bin/sh
set -eu
printf '%s\\0' "$@" > "$MOCK_CALLS.args"
test -z "${AZURE_STORAGE_SAS_TOKEN:-}"
test -z "${AZURE_STORAGE_KEY:-}"
test -z "${AZURE_STORAGE_CONNECTION_STRING:-}"
if [ -n "${FAIL_SAS:-}" ]; then exit 1; fi
printf '%s\\n' "${SAS_RESULT-$MOCK_DEFAULT_SAS}"
""")
            command = [
                "docker", "run", "--rm", "--network", "none", "--platform", "linux/amd64",
                "-v", f"{self.root}:/mock",
                "-v", f"{SCRIPT.parent / 'create-upload-sas.ps1'}:/repo/create-upload-sas.ps1:ro",
                "-e", "MOCK_DIR=/mock", "-e", "MOCK_CALLS=/mock/calls.jsonl",
                "-e", "TARGET_SCRIPT=/repo/create-upload-sas.ps1",
                "-e", f"MOCK_DEFAULT_SAS={DELEGATION_SAS}",
            ]
            for name in ("AZURE_STORAGE_SAS_TOKEN", "AZURE_STORAGE_KEY",
                         "AZURE_STORAGE_CONNECTION_STRING", "FAIL_SAS", "SAS_RESULT"):
                if name in env:
                    command += ["-e", f"{name}={env[name]}"]
            command += [
                "--entrypoint", "/bin/sh", image, "-c",
                'export PATH="/mock:$PATH"; exec pwsh -NoProfile -NonInteractive -File /mock/run.ps1',
            ]
        result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=120)
        recorded = self.root / "calls.jsonl.args"
        if recorded.exists():
            args = recorded.read_bytes().decode().split("\0")[:-1]
            with Path(self.env["MOCK_CALLS"]).open("a") as calls:
                calls.write(json.dumps(["az", args]) + "\n")
            recorded.unlink()
        return result

    def test_restores_credentials_after_success_and_failure(self):
        for environment in ({}, {"FAIL_SAS": "1"}, {"SAS_RESULT": "invalid"},
                            {"AZURE_STORAGE_KEY": "", "AZURE_STORAGE_SAS_TOKEN": "",
                             "AZURE_STORAGE_CONNECTION_STRING": ""}):
            with self.subTest(environment=environment):
                self.run_helper(**environment)
                restored = json.loads((self.root / "restored.json").read_text())
                self.assertTrue(all(restored.values()), restored)


if __name__ == "__main__":
    unittest.main()
