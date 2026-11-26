"""Run both tools against a scripted Azure CLI; never contact Azure."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import uuid


TOOL = Path(__file__).resolve().parents[1]
SUBSCRIPTION = "11111111-1111-1111-1111-111111111111"
APP = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/app-group/providers/Microsoft.Insights/components/app"
WORKSPACE = "/subscriptions/22222222-2222-2222-2222-222222222222/resourceGroups/other-group/providers/Microsoft.Monitor/accounts/existing"
OLD_WORKSPACE = WORKSPACE + "-old"
DCR = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/managed-group/providers/Microsoft.Insights/dataCollectionRules/traces"
ENDPOINT = "https://example.monitor.azure.com/datacollectionRules/dcr-example/streams/Microsoft-OTLP-Traces/otlp/v1/traces"

MOCK_AZ = """#!/bin/sh
set -eu
dir=$MOCK_AZ_DIR
n=$(cat "$dir/counter")
n=$((n + 1))
printf '%s' "$n" > "$dir/counter"
printf '%s\\0' "$@" > "$dir/$n.args"
previous=''
method=''
url=''
for arg in "$@"; do
    case "$previous" in
        --body) cp "${arg#@}" "$dir/$n.body" ;;
        --method) method=$arg ;;
        --url) url=$arg ;;
    esac
    previous=$arg
done
if [ "$method" = put ]; then
    printf '%s' "${url%%\\?*}" > "$dir/workspace"
fi
limit=$(cat "$dir/count")
step=$n
if [ "$step" -gt "$limit" ]; then step=$limit; fi
workspace=$(cat "$dir/workspace")
if [ "$method" = get ]; then
    sed "s|__WORKSPACE__|$workspace|g" "$dir/$step.stdout"
fi
cat "$dir/$step.stderr" >&2
exit "$(cat "$dir/$step.code")"
"""
MOCK_SLEEP = """#!/bin/sh
printf '%s\\n' "$1" >> "$MOCK_AZ_DIR/sleeps"
"""
PS_WRAPPER = """$ErrorActionPreference = 'Stop'
function Start-Sleep {
    param([double]$Seconds)
    Add-Content -LiteralPath "$env:MOCK_AZ_DIR/sleeps" -Value $Seconds
}
$parameters = Get-Content -Raw -LiteralPath "$env:MOCK_AZ_DIR/parameters.json" |
    ConvertFrom-Json -AsHashtable
& $env:TARGET_SCRIPT @parameters
"""


def app(properties=None):
    return {"location": "westeurope", "properties": properties or {}}


def workspace(state="Succeeded"):
    return {"properties": {"provisioningState": state}}


def ready(link="__WORKSPACE__", **overrides):
    return app({
        "AzureMonitorWorkspaceResourceId": link,
        "OTLPTracesEndpoint": ENDPOINT,
        "DataCollectionRuleResourceId": DCR,
        **overrides,
    })


class ToolBehavior:
    shell = None

    def run_tool(self, responses, arguments=None):
        arguments = [APP, WORKSPACE] if arguments is None else arguments
        with tempfile.TemporaryDirectory(prefix="enable-otlp-test-") as directory:
            root = Path(directory)
            (root / "counter").write_text("0")
            (root / "count").write_text(str(len(responses)))
            (root / "workspace").write_text(arguments[1] if len(arguments) > 1 else WORKSPACE)
            for index, response in enumerate(responses, 1):
                code, value = response if isinstance(response, tuple) else (0, response)
                (root / f"{index}.code").write_text(str(code))
                (root / f"{index}.stdout").write_text(json.dumps(value))
                (root / f"{index}.stderr").write_text("mock Azure failure\n" if code else "")
            for name, content in (("az", MOCK_AZ), ("sleep", MOCK_SLEEP)):
                path = root / name
                path.write_text(content)
                path.chmod(0o755)
            env = {**os.environ, "MOCK_AZ_DIR": str(root),
                   "PATH": str(root) + os.pathsep + os.environ["PATH"], "TMPDIR": str(root)}
            command = ["bash", str(TOOL / "enable-otlp.sh"), *arguments]
            container = None
            if self.shell == "powershell":
                parameters = {}
                if arguments:
                    parameters["ApplicationInsightsResourceId"] = arguments[0]
                if len(arguments) > 1:
                    parameters["AzureMonitorWorkspaceResourceId"] = arguments[1]
                (root / "parameters.json").write_text(json.dumps(parameters))
                (root / "run.ps1").write_text(PS_WRAPPER)
                env["TARGET_SCRIPT"] = str(TOOL / "enable-otlp.ps1")
                if shutil.which("pwsh"):
                    command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive",
                               "-File", str(root / "run.ps1")]
                else:
                    image = os.environ.get("POWERSHELL_TEST_IMAGE")
                    if not image:
                        self.skipTest("Install pwsh or set POWERSHELL_TEST_IMAGE for isolated Docker validation")
                    container = "enable-otlp-test-" + uuid.uuid4().hex
                    command = [
                        "docker", "run", "--rm", "--name", container, "--network", "none",
                        "--platform", "linux/amd64",
                        "-v", f"{TOOL}:/tool:ro", "-v", f"{root}:/mock",
                        "-e", "MOCK_AZ_DIR=/mock", "-e", "TMPDIR=/mock",
                        "-e", "TARGET_SCRIPT=/tool/enable-otlp.ps1",
                        "--entrypoint", "/bin/sh", image, "-c",
                        'export PATH="/mock:$PATH"; exec pwsh -NoLogo -NoProfile -NonInteractive -File /mock/run.ps1',
                    ]
            try:
                result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=180)
            finally:
                if container:
                    subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=30)
            calls = []
            for index in range(1, int((root / "counter").read_text()) + 1):
                args = (root / f"{index}.args").read_bytes().decode().split("\0")[:-1]
                body = root / f"{index}.body"
                calls.append({
                    "method": args[args.index("--method") + 1],
                    "url": args[args.index("--url") + 1],
                    "subscription": args[args.index("--subscription") + 1],
                    "body": json.loads(body.read_text()) if body.exists() else None,
                })
            sleeps = (root / "sleeps").read_text().splitlines() if (root / "sleeps").exists() else []
            self.assertFalse(list(root.glob("tmp*")), "Temporary request body was not cleaned up")
            return result, calls, sleeps

    def assert_success(self, result, calls, expected_workspace):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "applicationInsightsResourceId": APP,
            "azureMonitorWorkspaceResourceId": expected_workspace,
            "traceEndpoint": ENDPOINT,
            "dataCollectionRuleResourceId": DCR,
        })
        patches = [call for call in calls if call["method"] == "patch"]
        self.assertEqual(len(patches), 1)
        self.assertEqual(patches[0]["body"], {
            "properties": {"AzureMonitorWorkspaceResourceId": expected_workspace}
        })
        self.assertEqual(patches[0]["url"], APP + "?api-version=2020-02-02")
        self.assertEqual(patches[0]["subscription"], SUBSCRIPTION)
        self.assertTrue(all(call["method"] in ("get", "put", "patch") for call in calls))

    def assert_failure(self, result, calls, message):
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn(message, result.stderr)
        self.assertTrue(all(call["method"] != "delete" for call in calls))

    def test_supplied_workspace_and_cross_subscription(self):
        result, calls, sleeps = self.run_tool([app(), workspace(), {}, ready()])
        self.assert_success(result, calls, WORKSPACE)
        self.assertEqual([call["method"] for call in calls], ["get", "get", "patch", "get"])
        self.assertEqual(calls[1]["url"], WORKSPACE + "?api-version=2025-10-03")
        self.assertEqual(calls[1]["subscription"], WORKSPACE.split("/")[2])
        self.assertEqual(sleeps, [])

    def test_reuses_existing_link(self):
        result, calls, _ = self.run_tool([ready(), workspace(), {}, ready()], [APP])
        self.assert_success(result, calls, WORKSPACE)
        self.assertFalse(any(call["method"] == "put" for call in calls))

    def test_creates_workspace_and_waits_for_both_stages(self):
        initial = app({"DisableLocalAuth": False, "AzureMonitorWorkspaceIngestionMode": "Disabled"})
        result, calls, sleeps = self.run_tool([
            initial, {}, workspace("Creating"), workspace(), {},
            app({"AzureMonitorWorkspaceResourceId": "__WORKSPACE__"}), ready(),
        ], [APP])
        created = calls[1]["url"].split("?")[0]
        self.assertRegex(created, re.escape(APP.split("/providers/")[0]) +
                         r"/providers/Microsoft\.Monitor/accounts/amw-[a-f0-9]{32}$")
        self.assert_success(result, calls, created)
        self.assertEqual(calls[1]["method"], "put")
        self.assertEqual(calls[1]["body"], {
            "location": "westeurope", "properties": {"publicNetworkAccess": "Enabled"}
        })
        self.assertEqual(calls[1]["subscription"], SUBSCRIPTION)
        self.assertEqual(sleeps, ["10", "10"])
        self.assertIn(created, result.stderr)

    def test_replaces_link_and_waits_past_stale_response(self):
        result, calls, sleeps = self.run_tool([
            ready(OLD_WORKSPACE), workspace(), {}, ready(OLD_WORKSPACE), ready(),
        ])
        self.assert_success(result, calls, WORKSPACE)
        self.assertEqual(sleeps, ["10"])

    def test_waits_for_app_update_despite_populated_endpoints(self):
        result, calls, sleeps = self.run_tool([
            app(), workspace(), {}, ready(provisioningState="Updating"),
            ready(provisioningState="Succeeded"),
        ])
        self.assert_success(result, calls, WORKSPACE)
        self.assertEqual(sleeps, ["10"])

    def test_rejects_invalid_input_before_azure_calls(self):
        for arguments in ([], [""], ["https://example.com" + APP], [APP + "?bad=1"],
                          [APP.replace("components", "wrong")], [APP, ""],
                          [APP, WORKSPACE.replace("accounts", "components")]):
            with self.subTest(arguments=arguments):
                result, calls, _ = self.run_tool([app()], arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_bad_resource_or_link_does_not_create_workspace(self):
        for response in ({}, "not an object", {"location": " ", "properties": {}},
                         app({"AzureMonitorWorkspaceResourceId": 42}),
                         app({"AzureMonitorWorkspaceResourceId": "/invalid"})):
            with self.subTest(response=response):
                result, calls, _ = self.run_tool([response], [APP])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertEqual(len(calls), 1)

    def test_cli_failures_stop_without_deleting_resources(self):
        for responses, arguments, expected_methods in (
            ([(53, {})], [APP, WORKSPACE], ["get"]),
            ([app(), (53, {})], [APP, WORKSPACE], ["get", "get"]),
            ([app(), (53, {})], [APP], ["get", "put"]),
            ([app(), workspace(), (53, {})], [APP, WORKSPACE], ["get", "get", "patch"]),
            ([app(), {}, workspace(), (53, {})], [APP], ["get", "put", "get", "patch"]),
        ):
            with self.subTest(expected_methods=expected_methods):
                result, calls, _ = self.run_tool(responses, arguments)
                self.assert_failure(result, calls, "Azure REST")
                self.assertEqual([call["method"] for call in calls], expected_methods)
                if "put" in expected_methods:
                    self.assertIn(calls[1]["url"].split("?")[0], result.stderr)
                    self.assertIn("No resources were deleted", result.stderr)

    def test_terminal_provisioning_failure(self):
        for responses in ([app(), workspace("Failed")],
                          [app(), workspace(), {}, ready(provisioningState="Canceled")]):
            with self.subTest(responses=responses):
                result, calls, _ = self.run_tool(responses)
                self.assert_failure(result, calls, "provisioning ended in")

    def test_timeout_is_bounded_and_retains_created_workspace(self):
        for responses, stage, count in (
            ([app(), {}, workspace("Creating")], "workspace", 63),
            ([app(), {}, workspace(), {}, app()], "OTLP", 65),
        ):
            with self.subTest(stage=stage):
                result, calls, sleeps = self.run_tool(responses, [APP])
                self.assert_failure(result, calls, f"Timed out waiting for {stage}")
                self.assertEqual(len(calls), count)
                self.assertEqual(sleeps, ["10"] * 60)
                self.assertEqual(sum(call["method"] == "put" for call in calls), 1)
                self.assertIn(calls[1]["url"].split("?")[0], result.stderr)

    def test_malformed_provisioning_outputs_fail(self):
        for responses in ([app(), {"properties": {}}],
                          [app(), workspace(), {}, ready(OTLPTracesEndpoint="http://unsafe")],
                          [app(), workspace(), {}, ready(DataCollectionRuleResourceId="/invalid")],
                          [app(), workspace(), {}, ready(OTLPTracesEndpoint=123)]):
            with self.subTest(responses=responses):
                result, calls, _ = self.run_tool(responses)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertLessEqual(len(calls), 4)


class BashTests(ToolBehavior, unittest.TestCase):
    shell = "bash"


class PowerShellTests(ToolBehavior, unittest.TestCase):
    shell = "powershell"


if __name__ == "__main__":
    unittest.main()
