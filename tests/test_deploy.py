"""Exercise deployment orchestration with a fake Azure CLI, never Azure."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]
SUBSCRIPTION = "11111111-1111-1111-1111-111111111111"
ACCOUNT = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/offline-full/providers/Microsoft.CognitiveServices/accounts/offline-replay-foundry-1234"
DCR = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/managed-monitor/providers/Microsoft.Insights/dataCollectionRules/traces"
ENDPOINT = "https://example.monitor.azure.com/otlp/v1/traces"
PRINCIPAL = "22222222-2222-2222-2222-222222222222"


def outputs(**values):
    return {name: {"type": "String", "value": value} for name, value in values.items()}


FOUNDRY = outputs(
    foundryAccountResourceId=ACCOUNT,
    foundryProjectResourceId=ACCOUNT + "/projects/offline-agents",
    applicationInsightsName="offline-foundry-appi",
    collectorNamePrefix="offline-replay",
    collectorStorageAccountName="offlinereplayrpl1234",
    traceEndpoint=ENDPOINT,
    dataCollectionRuleResourceId=DCR,
    foundryProjectEndpoint="https://offline-foundry.services.ai.azure.com/api/projects/offline-agents",
    foundryModelEndpoint="https://offline-foundry.openai.azure.com/",
    foundryModelDeploymentName="gpt-5.2",
    foundryModelVersion="2025-12-11",
)
COLLECTOR = outputs(
    collectorPrincipalId=PRINCIPAL,
    collectorAppName="offline-replay-collector",
    storageAccountName="otrsynthetic",
    fileShareName="replay",
    logAnalyticsWorkspaceName="offline-replay-law",
    traceEndpoint=ENDPOINT,
    dataCollectionRuleResourceId=DCR,
)
FOUNDRY_COLLECTOR = {**COLLECTOR, **outputs(storageAccountName="offlinereplayrpl1234")}
MOCK_AZ = """#!/bin/sh
set -eu
dir=$MOCK_AZ_DIR
n=$(cat "$dir/counter")
n=$((n + 1))
printf '%s' "$n" > "$dir/counter"
printf '%s\\0' "$@" > "$dir/$n.args"
if [ ! -f "$dir/$n.out" ]; then
    echo "Unexpected Azure CLI call" >&2
    exit 99
fi
cat "$dir/$n.out"
cat "$dir/$n.err" >&2
exit "$(cat "$dir/$n.code")"
"""
PS_WRAPPER = """$ErrorActionPreference = 'Stop'
$parameters = Get-Content -Raw -LiteralPath "$env:MOCK_AZ_DIR/parameters.json" |
    ConvertFrom-Json -AsHashtable
& $env:TARGET_SCRIPT @parameters
"""


class DeploymentBehavior:
    shell = None

    def run_script(self, responses, invalid_file=False):
        with tempfile.TemporaryDirectory(prefix="foundry-deploy-test-") as directory:
            mock = Path(directory)
            (mock / "counter").write_text("0")
            for index, response in enumerate(responses, 1):
                code, value = response if isinstance(response, tuple) else (0, response)
                (mock / f"{index}.out").write_text(
                    value if isinstance(value, str) else json.dumps(value))
                (mock / f"{index}.err").write_text("mock Azure failure\n" if code else "")
                (mock / f"{index}.code").write_text(str(code))
            az = mock / "az"
            az.write_text(MOCK_AZ)
            az.chmod(0o755)
            parameter_file = mock / ("invalid.json" if invalid_file else "custom.bicepparam")
            parameter_file.write_text("using none\n")
            env = {**os.environ, "PATH": str(mock) + os.pathsep + os.environ["PATH"],
                   "MOCK_AZ_DIR": str(mock)}
            command = [str(ROOT / "deploy.sh"), "offline-full", str(parameter_file), "westeurope"]
            template_path = str(ROOT / "infra/02-collector/main.bicep")
            container = None
            if self.shell == "powershell":
                env["TARGET_SCRIPT"] = str(ROOT / "deploy.ps1")
                (mock / "run.ps1").write_text(PS_WRAPPER)
                if shutil.which("pwsh"):
                    command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive",
                               "-File", str(mock / "run.ps1")]
                else:
                    image = os.environ.get("POWERSHELL_TEST_IMAGE")
                    if not image:
                        self.skipTest("Install pwsh or set POWERSHELL_TEST_IMAGE")
                    container = "foundry-deploy-test-" + uuid.uuid4().hex
                    template_path = "/repo/infra/02-collector/main.bicep"
                    parameter_file = Path("/mock") / parameter_file.name
                    command = [
                        "docker", "run", "--rm", "--name", container, "--network", "none",
                        "--platform", "linux/amd64",
                        "-v", f"{ROOT / 'deploy.ps1'}:/repo/deploy.ps1:ro",
                        "-v", f"{ROOT / 'infra/02-collector/main.bicep'}:{template_path}:ro",
                        "-v", f"{mock}:/mock",
                        "-e", "MOCK_AZ_DIR=/mock", "-e", "TARGET_SCRIPT=/repo/deploy.ps1",
                        "--entrypoint", "/bin/sh", image, "-c",
                        'export PATH="/mock:$PATH"; exec pwsh -NoLogo -NoProfile -NonInteractive -File /mock/run.ps1',
                    ]
                (mock / "parameters.json").write_text(json.dumps({
                    "ResourceGroup": "offline-full", "Location": "westeurope",
                    "ParametersFile": str(parameter_file),
                }))
            try:
                result = subprocess.run(command, cwd=mock, env=env, text=True,
                                        capture_output=True, timeout=120)
            finally:
                if container:
                    subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=30)
            calls = [(mock / f"{index}.args").read_bytes().decode().split("\0")[:-1]
                     for index in range(1, int((mock / "counter").read_text()) + 1)]
            return result, calls, template_path

    def assert_failed(self, result, calls, count):
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(calls), count, result.stderr)
        self.assertNotIn("rest", [call[0] for call in calls])
        self.assertTrue(all("delete" not in call for call in calls))
        self.assertNotIn("Deployment complete.", result.stderr)

    def assert_group_tagged(self, calls):
        self.assertEqual(calls[0], [
            "group", "create", "--name", "offline-full", "--location", "westeurope",
            "--output", "none",
        ])
        self.assertEqual(calls[1], [
            "group", "update", "--name", "offline-full",
            "--set", "tags.SecurityControl=Ignore", "--output", "none",
        ])

    def test_full_reuses_collector_and_merges_outputs(self):
        result, calls, template = self.run_script(["", "", FOUNDRY, FOUNDRY_COLLECTOR, ""])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {**FOUNDRY, **FOUNDRY_COLLECTOR})
        self.assertEqual(len(calls), 5)
        self.assert_group_tagged(calls)
        self.assertEqual(calls[2][:3], ["deployment", "group", "create"])
        self.assertNotIn("--template-file", calls[2])
        self.assertEqual(calls[3][:3], ["deployment", "group", "create"])
        self.assertEqual(calls[3][calls[3].index("--template-file") + 1], template)
        self.assertEqual(calls[3][calls[3].index("--name") + 1], "offline-replay-collector-deployment")
        self.assertIn("namePrefix=offline-replay", calls[3])
        self.assertIn("tracesEndpoint=" + ENDPOINT, calls[3])
        self.assertIn("existingDataCollectionRuleResourceId=" + DCR, calls[3])
        self.assertIn("storageAccountName=offlinereplayrpl1234", calls[3])
        self.assertEqual(calls[4][:3], ["role", "assignment", "create"])
        self.assertEqual(calls[4][calls[4].index("--scope") + 1], DCR)
        self.assertEqual(calls[4][calls[4].index("--assignee-object-id") + 1], PRINCIPAL)
        self.assertEqual(calls[4][calls[4].index("--role") + 1],
                         "3913510d-42f4-4e42-8a64-420c390055eb")
        self.assertNotIn("rest", [call[0] for call in calls])
        for name in ("foundryProjectEndpoint", "foundryModelEndpoint",
                     "foundryModelDeploymentName", "foundryModelVersion"):
            self.assertIn(f"  {name}: {FOUNDRY[name]['value']}\n", result.stderr)
        self.assertIn("  storageAccountName: offlinereplayrpl1234\n", result.stderr)
        self.assertEqual(result.stderr.count("Deployment complete."), 1)

    def test_existing_scenarios_remain_single_stage(self):
        development = {**COLLECTOR, **outputs(applicationInsightsName="offline-appi")}
        for response in (COLLECTOR, development):
            with self.subTest(response=response):
                result, calls, _ = self.run_script(["", "", response, ""])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), response)
                self.assertEqual(len(calls), 4)
                self.assert_group_tagged(calls)
                self.assertEqual(calls[2][:3], ["deployment", "group", "create"])
                self.assertEqual(calls[-1][:3], ["role", "assignment", "create"])
                self.assertNotIn("foundryModel", result.stderr)
                self.assertIn("  fileShareName: replay\n", result.stderr)
                self.assertIn(f"  traceEndpoint: {ENDPOINT}\n", result.stderr)

    def test_summary_is_allowlisted_and_preserves_custom_model(self):
        response = {**FOUNDRY, **outputs(
            foundryModelDeploymentName="custom-model",
            foundryModelVersion="custom-version",
            connectionString="synthetic-secret-must-not-appear-in-summary",
        )}
        result, _, _ = self.run_script(["", "", response, FOUNDRY_COLLECTOR, ""])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {**response, **FOUNDRY_COLLECTOR})
        self.assertIn("  foundryModelDeploymentName: custom-model\n", result.stderr)
        self.assertNotIn("synthetic-secret", result.stderr)

    def test_invalid_summary_value_does_not_report_success(self):
        response = {**COLLECTOR, **outputs(applicationInsightsName="")}
        result, calls, _ = self.run_script(["", "", response, ""])
        self.assert_failed(result, calls, 4)

    def test_no_later_stage_after_cli_failure(self):
        for responses in ([(42, "")], ["", (42, "")],
                          ["", "", (42, "")], ["", "", FOUNDRY, (42, "")],
                          ["", "", FOUNDRY, FOUNDRY_COLLECTOR, (42, "")]):
            with self.subTest(stage=len(responses)):
                result, calls, _ = self.run_script(responses)
                self.assert_failed(result, calls, len(responses))
                self.assertIn("mock Azure failure", result.stderr)

    def test_tagging_failure_stops_before_deployment(self):
        result, calls, _ = self.run_script(["", (42, "")])
        self.assert_failed(result, calls, 2)
        self.assert_group_tagged(calls)
        self.assertIn("mock Azure failure", result.stderr)
        self.assertNotIn("Deploying scenario", result.stderr)

    def test_incomplete_foundry_outputs_stop_before_collector(self):
        for name, value in (("traceEndpoint", ""), ("traceEndpoint", "http://unsafe"),
                            ("dataCollectionRuleResourceId", ""),
                            ("foundryAccountResourceId", "/invalid"),
                            ("collectorNamePrefix", "bad--prefix"),
                            ("collectorNamePrefix", "BadPrefix"),
                            ("collectorStorageAccountName", ""),
                            ("collectorStorageAccountName", "bad-name"),
                            ("collectorStorageAccountName", "x" * 25)):
            with self.subTest(name=name, value=value):
                response = copy.deepcopy(FOUNDRY)
                response[name]["value"] = value
                result, calls, _ = self.run_script(["", "", response])
                self.assert_failed(result, calls, 3)

    def test_bad_collector_destination_or_missing_principal_blocks_role(self):
        for name, value in (("traceEndpoint", ENDPOINT + "/other"),
                            ("dataCollectionRuleResourceId", DCR + "-other"),
                            ("collectorPrincipalId", ""), ("collectorPrincipalId", "None"),
                            ("storageAccountName", "otrsynthetic")):
            with self.subTest(name=name):
                response = copy.deepcopy(FOUNDRY_COLLECTOR)
                response[name]["value"] = value
                result, calls, _ = self.run_script(["", "", FOUNDRY, response])
                self.assert_failed(result, calls, 4)

    def test_malformed_or_missing_outputs_do_not_assign_roles(self):
        for response in ("not-json", [], [COLLECTOR], {}, outputs(collectorPrincipalId="")):
            with self.subTest(response=response):
                result, calls, _ = self.run_script(["", "", response])
                self.assert_failed(result, calls, 3)

    def test_invalid_parameter_file_does_not_contact_azure(self):
        result, calls, _ = self.run_script([], invalid_file=True)
        self.assert_failed(result, calls, 0)


class BashDeploymentTests(DeploymentBehavior, unittest.TestCase):
    shell = "bash"


class PowerShellDeploymentTests(DeploymentBehavior, unittest.TestCase):
    shell = "powershell"


if __name__ == "__main__":
    unittest.main()
