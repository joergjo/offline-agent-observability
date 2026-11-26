"""Evaluate compiled naming expressions offline, with Azure scope/hash stubs."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
GROUP_ID = "/subscriptions/test/resourceGroups/offline-full"


class NamingExpressions:
    def __init__(self, template, parameters):
        self.template = template
        self.parameters = parameters
        self.references = {}
        self.functions = {
            "parameters": self.parameter,
            "variables": lambda name: self.evaluate(template["variables"][name]),
            "resourceGroup": lambda: {"id": GROUP_ID, "location": "westeurope"},
            "deployer": lambda: {"objectId": "test-principal"},
            "resourceId": lambda kind, name: f"{GROUP_ID}/providers/{kind}/{name}",
            "subscriptionResourceId": lambda kind, name: f"/subscriptions/test/providers/{kind}/{name}",
            "reference": lambda resource_id, version: self.references[resource_id],
            # Not Azure's hash: only its deterministic, lowercase/alphanumeric contract.
            "uniqueString": lambda *args: hashlib.sha256(
                json.dumps(args).encode()).hexdigest()[:13],
            "toLower": str.lower,
            "substring": lambda value, start, length: value[start:start + length],
            "take": lambda value, count: value[:count],
            "replace": str.replace,
            "format": lambda pattern, *args: pattern.format(*args),
            "empty": lambda value: not value,
            "if": lambda condition, yes, no: yes if condition else no,
        }

    def parameter(self, name):
        if name in self.parameters:
            return self.parameters[name]
        return self.evaluate(self.template["parameters"][name]["defaultValue"])

    def evaluate(self, value):
        if not isinstance(value, str) or not value.startswith("["):
            return value
        expression = value[1:-1]
        pattern = r"'(?:''|[^'])*'|[a-zA-Z_]\w*|\d+|[(),.]"
        tokens = re.findall(pattern, expression)
        if re.sub(pattern + r"|\s+", "", expression):
            raise ValueError(f"Unsupported naming expression: {value}")
        position = 0

        def consume(expected):
            nonlocal position
            if tokens[position] != expected:
                raise ValueError(f"Expected {expected} in {value}")
            position += 1

        def parse():
            nonlocal position
            token = tokens[position]
            position += 1
            if token.startswith("'"):
                result = token[1:-1].replace("''", "'")
            elif token.isdigit():
                result = int(token)
            else:
                consume("(")
                args = []
                if tokens[position] != ")":
                    while True:
                        args.append(parse())
                        if tokens[position] == ")":
                            break
                        consume(",")
                consume(")")
                result = self.functions[token](*args)
            while position < len(tokens) and tokens[position] == ".":
                consume(".")
                result = result[tokens[position]]
                position += 1
            return result

        result = parse()
        if position != len(tokens):
            raise ValueError(f"Unconsumed naming expression: {value}")
        return result

    def child(self, module):
        properties = module["properties"]
        return NamingExpressions(properties["template"], {
            name: self.evaluate(entry["value"])
            for name, entry in properties["parameters"].items()
        })


def module_with(template, parameter):
    return next(resource for resource in template["resources"]
                if parameter in resource.get("properties", {}).get("parameters", {}))


def resource_name(context, resource_type):
    resource = next(resource for resource in context.template["resources"]
                    if resource["type"] == resource_type)
    return context.evaluate(resource["name"])


class InfrastructureNamingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = {}
        for scenario in ("01-foundry", "02-collector", "03-development"):
            result = subprocess.run(
                ["az", "bicep", "build", "--file", str(ROOT / "infra" / scenario / "main.bicep"),
                 "--stdout"], text=True, capture_output=True, check=True, timeout=120)
            cls.templates[scenario] = json.loads(result.stdout)

    def foundry(self, prefix, **parameters):
        outer = NamingExpressions(self.templates["01-foundry"], {
            "namePrefix": prefix, "location": "westeurope", **parameters,
        })
        module = module_with(outer.template, "deployApplicationInsights")
        return outer, module, outer.child(module)

    def test_deploying_user_receives_foundry_user_on_parent_account(self):
        for principal_id in ("11111111-1111-1111-1111-111111111111",
                             "22222222-2222-2222-2222-222222222222"):
            with self.subTest(principal=principal_id):
                outer, foundry_module, foundry = self.foundry("offline-replay")
                outer.functions["deployer"] = lambda: {"objectId": principal_id}
                account = foundry.child(module_with(foundry.template, "modelName"))
                account_name = resource_name(account, "Microsoft.CognitiveServices/accounts")
                account_id = outer.functions["resourceId"]("Microsoft.CognitiveServices/accounts", account_name)
                deployment_id = outer.functions["resourceId"](
                    "Microsoft.Resources/deployments", outer.evaluate(foundry_module["name"]))
                outer.references[deployment_id] = {"outputs": {"accountName": {"value": account_name}}}

                role = outer.child(module_with(outer.template, "currentUserPrincipalId"))
                assignment = next(resource for resource in role.template["resources"]
                                  if resource["type"] == "Microsoft.Authorization/roleAssignments")
                scope = role.evaluate(assignment["scope"])
                if not scope.startswith("/"):
                    scope = f"{GROUP_ID}/providers/{scope}"
                self.assertEqual(scope, account_id)
                self.assertEqual(role.evaluate(assignment["properties"]["principalId"]), principal_id)
                self.assertEqual(assignment["properties"]["principalType"], "User")
                self.assertEqual(role.evaluate(assignment["properties"]["roleDefinitionId"]),
                                 "/subscriptions/test/providers/Microsoft.Authorization/roleDefinitions/"
                                 "53ca6127-db72-4b80-b1b0-d745d6d5456d")

    def test_common_prefix_reaches_created_resources_and_replay_storage(self):
        for prefix in ("ab", "offline-replay", "abcdefghijklmnopqrstuv"):
            with self.subTest(prefix=prefix):
                outer, module, foundry = self.foundry(prefix)
                dependencies = module_with(foundry.template, "aiSearchExists")
                # These creation-name inputs do not depend on existing-resource lookups.
                dependency_context = NamingExpressions(dependencies["properties"]["template"], {
                    name: foundry.evaluate(dependencies["properties"]["parameters"][name]["value"])
                    for name in ("cosmosDBName", "aiSearchName", "azureStorageName")
                })
                account = foundry.child(module_with(foundry.template, "modelName"))
                for context, kind, role, maximum in (
                    (account, "Microsoft.CognitiveServices/accounts", "foundry", 64),
                    (dependency_context, "Microsoft.DocumentDB/databaseAccounts", "cosmos", 44),
                    (dependency_context, "Microsoft.Search/searchServices", "search", 60),
                ):
                    name = resource_name(context, kind)
                    self.assertTrue(name.startswith(f"{prefix}-{role}-"), name)
                    self.assertLessEqual(len(name), maximum)

                agent_storage = resource_name(dependency_context, "Microsoft.Storage/storageAccounts")
                replay_storage = foundry.evaluate(
                    foundry.template["outputs"]["collectorStorageAccountName"]["value"])
                for name in (agent_storage, replay_storage):
                    self.assertTrue(name.startswith(prefix.replace("-", "")[:17]), name)
                    self.assertRegex(name, r"^[a-z0-9]{3,24}$")
                self.assertNotEqual(agent_storage, replay_storage)
                if len(prefix) == 22:
                    self.assertEqual(len(agent_storage), 24)
                    self.assertEqual(len(replay_storage), 24)

                deployment_id = outer.functions["resourceId"](
                    "Microsoft.Resources/deployments", outer.evaluate(module["name"]))
                outer.references[deployment_id] = {
                    "outputs": {"collectorStorageAccountName": {"value": replay_storage}}}
                selected_name = outer.evaluate(
                    outer.template["outputs"]["collectorStorageAccountName"]["value"])
                collector = NamingExpressions(self.templates["02-collector"], {
                    "namePrefix": prefix, "storageAccountName": selected_name})
                storage = collector.child(module_with(collector.template, "currentUserPrincipalId"))
                self.assertEqual(resource_name(storage, "Microsoft.Storage/storageAccounts"), replay_storage)

    def test_project_name_is_independent_and_storage_suffix_uses_full_prefix(self):
        for parameters, expected in (({}, "offline-agents"),
                                     ({"firstProjectName": "custom-project"}, "custom-project")):
            for prefix in ("offline-replay", "other-replay"):
                _, _, foundry = self.foundry(prefix, **parameters)
                project = module_with(foundry.template, "projectName")
                values = project["properties"]["parameters"]
                account = foundry.child(module_with(foundry.template, "modelName"))
                account_name = resource_name(account, "Microsoft.CognitiveServices/accounts")
                project_context = NamingExpressions(project["properties"]["template"], {
                    "accountName": account_name,
                    "projectName": foundry.evaluate(values["projectName"]["value"]),
                    "displayName": foundry.evaluate(values["displayName"]["value"]),
                })
                self.assertEqual(resource_name(project_context, "Microsoft.CognitiveServices/accounts/projects"),
                                 f"{account_name}/{expected}")
                project_resource = next(resource for resource in project_context.template["resources"]
                                        if resource["type"] == "Microsoft.CognitiveServices/accounts/projects")
                self.assertEqual(project_context.evaluate(project_resource["properties"]["displayName"]), expected)

        def storage_name(prefix, seed="v1"):
            _, _, foundry = self.foundry(prefix, deploymentSeed=seed)
            return foundry.evaluate(foundry.template["outputs"]["collectorStorageAccountName"]["value"])

        prefix = "abcdefghijklmnopqrstu1"
        first = storage_name(prefix)
        self.assertEqual(first, storage_name(prefix))
        self.assertNotEqual(first, storage_name(prefix, "v2"))
        self.assertNotEqual(first, storage_name("abcdefghijklmnopqrstu2"))

    def test_standalone_and_development_keep_legacy_storage_identity(self):
        for scenario in ("02-collector", "03-development"):
            parent = NamingExpressions(self.templates[scenario], {"namePrefix": "offline-replay"})
            storage = parent.child(module_with(parent.template, "currentUserPrincipalId"))
            expected = "otr" + storage.functions["uniqueString"](GROUP_ID, "offline-replay")
            self.assertEqual(resource_name(storage, "Microsoft.Storage/storageAccounts"), expected)
