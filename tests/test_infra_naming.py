"""Evaluate compiled naming expressions offline, with Azure scope/hash stubs."""

import hashlib
import ipaddress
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
            "environment": lambda: {"suffixes": {"storage": "core.windows.net"}},
            "deployer": lambda: {"objectId": "test-principal"},
            "resourceId": lambda kind, *names: f"{GROUP_ID}/providers/{kind}/{'/'.join(names)}",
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
        pattern = r"'(?:''|[^'])*'|[a-zA-Z_]\w*|\d+|[(),.\[\]]"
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
            while position < len(tokens) and tokens[position] in (".", "["):
                if tokens[position] == ".":
                    consume(".")
                    result = result[tokens[position]]
                    position += 1
                else:
                    consume("[")
                    result = result[parse()]
                    consume("]")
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

    def test_model_defaults_and_overrides_reach_deployment_and_outputs(self):
        for parameters, name, version in (
            ({}, "gpt-5.2", "2025-12-11"),
            ({"modelName": "custom-model", "modelVersion": "custom-version",
              "firstProjectName": "custom-project"}, "custom-model", "custom-version"),
        ):
            with self.subTest(parameters=parameters):
                outer, _, foundry = self.foundry("offline-replay", **parameters)
                account = foundry.child(module_with(foundry.template, "modelName"))
                deployment = next(resource for resource in account.template["resources"]
                                  if resource["type"] == "Microsoft.CognitiveServices/accounts/deployments")
                self.assertEqual(account.evaluate(deployment["name"]),
                                 f"{resource_name(account, 'Microsoft.CognitiveServices/accounts')}/{name}")
                self.assertEqual(account.evaluate(deployment["properties"]["model"]["name"]), name)
                self.assertEqual(account.evaluate(deployment["properties"]["model"]["version"]), version)
                self.assertEqual(account.evaluate(deployment["sku"]["name"]), "GlobalStandard")
                self.assertEqual(account.evaluate(deployment["sku"]["capacity"]), 250)
                for output, expected in (
                    ("foundryModelDeploymentName", name), ("foundryModelVersion", version),
                    ("foundryProjectName", parameters.get("firstProjectName", "offline-agents")),
                ):
                    self.assertEqual(outer.evaluate(outer.template["outputs"][output]["value"]), expected)

        result = subprocess.run(
            ["az", "bicep", "build-params", "--file",
             str(ROOT / "infra/01-foundry/template.bicepparam"), "--stdout"],
            text=True, capture_output=True, check=True, timeout=120)
        compiled = json.loads(json.loads(result.stdout)["parametersJson"])
        self.assertEqual(compiled["parameters"]["modelName"]["value"], "gpt-5.2")
        self.assertEqual(compiled["parameters"]["modelVersion"]["value"], "2025-12-11")

    def test_foundry_endpoints_use_resource_response_and_propagate_to_outputs(self):
        outer, foundry_module, foundry = self.foundry("offline-replay")
        account = foundry.child(module_with(foundry.template, "modelName"))
        account_name = resource_name(account, "Microsoft.CognitiveServices/accounts")
        foundry_id = outer.functions["resourceId"](
            "Microsoft.Resources/deployments", outer.evaluate(foundry_module["name"]))
        outer.references[foundry_id] = {"outputs": {"accountName": {"value": account_name}}}
        endpoints_module = module_with(outer.template, "projectName")
        endpoints = outer.child(endpoints_module)
        self.assertEqual(endpoints.parameter("accountName"), account_name)
        self.assertEqual(endpoints.parameter("projectName"), "offline-agents")
        account_id = endpoints.functions["resourceId"]("Microsoft.CognitiveServices/accounts", account_name)
        project_id = endpoints.functions["resourceId"](
            "Microsoft.CognitiveServices/accounts/projects", account_name, "offline-agents")
        model_endpoint = "https://synthetic.openai.azure.com/"
        project_endpoint = "https://synthetic.services.ai.azure.com/api/projects/offline-agents"
        endpoints.references[account_id] = {
            "endpoints": {"OpenAI Language Model Instance API": model_endpoint}}
        endpoints.references[project_id] = {"endpoints": {"AI Foundry API": project_endpoint}}
        values = {name: {"value": endpoints.evaluate(entry["value"])}
                  for name, entry in endpoints.template["outputs"].items()}
        endpoints_id = outer.functions["resourceId"](
            "Microsoft.Resources/deployments", outer.evaluate(endpoints_module["name"]))
        outer.references[endpoints_id] = {"outputs": values}
        self.assertEqual(outer.evaluate(outer.template["outputs"]["foundryModelEndpoint"]["value"]),
                         model_endpoint)
        self.assertEqual(outer.evaluate(outer.template["outputs"]["foundryProjectEndpoint"]["value"]),
                         project_endpoint)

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

    def replay_network(self, scenario):
        parent = NamingExpressions(self.templates[scenario], {"namePrefix": "offline-replay"})
        storage_module = module_with(parent.template, "currentUserPrincipalId")
        storage = parent.child(storage_module)
        storage_id = parent.functions["resourceId"](
            "Microsoft.Resources/deployments", parent.evaluate(storage_module["name"]))
        parent.references[storage_id] = {"outputs": {
            name: {"value": storage.evaluate(output["value"])}
            for name, output in storage.template["outputs"].items()
        }}
        network_module = next(resource for resource in parent.template["resources"]
                              if any(child["type"] == "Microsoft.Network/virtualNetworks"
                                     for child in resource.get("properties", {})
                                     .get("template", {}).get("resources", [])))
        network = parent.child(network_module)
        network_id = parent.functions["resourceId"](
            "Microsoft.Resources/deployments", parent.evaluate(network_module["name"]))
        parent.references[network_id] = {"outputs": {
            name: {"value": network.evaluate(output["value"])}
            for name, output in network.template["outputs"].items()
        }}
        collector_module = module_with(parent.template, "infrastructureSubnetId")
        collector = NamingExpressions(collector_module["properties"]["template"], {
            name: parent.evaluate(collector_module["properties"]["parameters"][name]["value"])
            for name in ("namePrefix", "location", "storageAccountName",
                         "fileShareName", "infrastructureSubnetId")
        })
        return parent, storage, network_module, network, collector_module, collector

    def test_replay_vnet_allocates_separate_subnets_and_integrates_environment(self):
        for scenario in ("02-collector", "03-development"):
            with self.subTest(scenario=scenario):
                _, _, _, network, _, collector = self.replay_network(scenario)
                vnet = next(resource for resource in network.template["resources"]
                            if resource["type"] == "Microsoft.Network/virtualNetworks")
                address_space, = vnet["properties"]["addressSpace"]["addressPrefixes"]
                self.assertEqual(address_space, "10.50.0.0/22")
                subnets = {subnet["name"]: subnet["properties"]
                           for subnet in vnet["properties"]["subnets"]}
                apps = ipaddress.ip_network(subnets["container-apps"]["addressPrefix"])
                endpoints = ipaddress.ip_network(subnets["private-endpoints"]["addressPrefix"])
                self.assertEqual(str(apps), "10.50.0.0/24")
                self.assertEqual(str(endpoints), "10.50.1.0/27")
                vnet_range = ipaddress.ip_network(address_space)
                self.assertTrue(apps.subnet_of(vnet_range))
                self.assertTrue(endpoints.subnet_of(vnet_range))
                self.assertFalse(apps.overlaps(endpoints))
                self.assertLess(sum(ipaddress.ip_network(subnet["addressPrefix"]).num_addresses
                                    for subnet in subnets.values()), vnet_range.num_addresses)
                self.assertEqual([delegation["properties"]["serviceName"]
                                  for delegation in subnets["container-apps"]["delegations"]],
                                 ["Microsoft.App/environments"])
                self.assertFalse(subnets["private-endpoints"].get("delegations"))
                self.assertEqual(subnets["private-endpoints"]["privateEndpointNetworkPolicies"],
                                 "Disabled")
                environment = next(resource for resource in collector.template["resources"]
                                   if resource["type"] == "Microsoft.App/managedEnvironments")
                configuration = environment["properties"]["vnetConfiguration"]
                vnet_id = network.functions["resourceId"](
                    vnet["type"], network.evaluate(vnet["name"]))
                self.assertEqual(collector.evaluate(configuration["infrastructureSubnetId"]),
                                 f"{vnet_id}/subnets/container-apps")
                self.assertFalse(configuration["internal"])

    def test_replay_file_endpoint_and_private_dns_target_same_storage_and_vnet(self):
        for scenario in ("02-collector", "03-development"):
            with self.subTest(scenario=scenario):
                _, storage, _, network, _, _ = self.replay_network(scenario)
                resources = {resource["type"]: resource for resource in network.template["resources"]}
                vnet = resources["Microsoft.Network/virtualNetworks"]
                vnet_id = network.functions["resourceId"](vnet["type"], network.evaluate(vnet["name"]))
                endpoint = resources["Microsoft.Network/privateEndpoints"]
                self.assertEqual(network.evaluate(endpoint["properties"]["subnet"]["id"]),
                                 f"{vnet_id}/subnets/private-endpoints")
                connection, = endpoint["properties"]["privateLinkServiceConnections"]
                storage_id = network.functions["resourceId"](
                    "Microsoft.Storage/storageAccounts",
                    resource_name(storage, "Microsoft.Storage/storageAccounts"))
                self.assertEqual(network.evaluate(connection["properties"]["privateLinkServiceId"]),
                                 storage_id)
                self.assertEqual(connection["properties"]["groupIds"], ["file"])
                zone = resources["Microsoft.Network/privateDnsZones"]
                self.assertEqual(network.evaluate(zone["name"]), "privatelink.file.core.windows.net")
                zone_id = network.functions["resourceId"](zone["type"], network.evaluate(zone["name"]))
                link = resources["Microsoft.Network/privateDnsZones/virtualNetworkLinks"]
                self.assertFalse(link["properties"]["registrationEnabled"])
                self.assertNotEqual(link["properties"].get("resolutionPolicy"), "NxDomainRedirect")
                self.assertEqual(network.evaluate(link["properties"]["virtualNetwork"]["id"]), vnet_id)
                group = resources["Microsoft.Network/privateEndpoints/privateDnsZoneGroups"]
                dns_config, = group["properties"]["privateDnsZoneConfigs"]
                self.assertEqual(network.evaluate(dns_config["properties"]["privateDnsZoneId"]), zone_id)
                self.assertTrue(network.evaluate(group["name"]).startswith(
                    network.evaluate(endpoint["name"]) + "/"))

    def test_private_dns_precedes_collector_and_public_uploads_and_mounts_remain(self):
        for scenario in ("02-collector", "03-development"):
            with self.subTest(scenario=scenario):
                parent, storage, network_module, network, collector_module, collector = self.replay_network(scenario)
                storage_module = module_with(parent.template, "currentUserPrincipalId")
                storage_deployment_id = parent.functions["resourceId"](
                    "Microsoft.Resources/deployments", parent.evaluate(storage_module["name"]))
                self.assertIn(storage_deployment_id, [
                    parent.evaluate(value) for value in network_module["dependsOn"]])
                network_deployment_id = parent.functions["resourceId"](
                    "Microsoft.Resources/deployments", parent.evaluate(network_module["name"]))
                self.assertIn(network_deployment_id, [
                    parent.evaluate(value) for value in collector_module["dependsOn"]])
                network_resources = {resource["type"]: resource for resource in network.template["resources"]}
                for kind, prerequisites in (
                    ("Microsoft.Network/privateEndpoints", ["Microsoft.Network/virtualNetworks"]),
                    ("Microsoft.Network/privateDnsZones/virtualNetworkLinks",
                     ["Microsoft.Network/virtualNetworks", "Microsoft.Network/privateDnsZones"]),
                    ("Microsoft.Network/privateEndpoints/privateDnsZoneGroups",
                     ["Microsoft.Network/privateEndpoints", "Microsoft.Network/privateDnsZones"]),
                ):
                    dependencies = [network.evaluate(value)
                                    for value in network_resources[kind]["dependsOn"]]
                    for prerequisite in prerequisites:
                        resource = network_resources[prerequisite]
                        self.assertIn(network.functions["resourceId"](
                            prerequisite, network.evaluate(resource["name"])), dependencies)
                account = next(resource for resource in storage.template["resources"]
                               if resource["type"] == "Microsoft.Storage/storageAccounts")
                self.assertEqual(account["properties"]["publicNetworkAccess"], "Enabled")
                self.assertEqual(account["properties"]["networkAcls"]["defaultAction"], "Allow")
                self.assertFalse(account["properties"]["allowBlobPublicAccess"])
                self.assertTrue(account["properties"]["allowSharedKeyAccess"])
                self.assertTrue(account["properties"]["supportsHttpsTrafficOnly"])
                mounts = [resource for resource in collector.template["resources"]
                          if resource["type"] == "Microsoft.App/managedEnvironments/storages"]
                self.assertEqual({mount["properties"]["azureFile"]["accessMode"] for mount in mounts},
                                 {"ReadOnly", "ReadWrite"})
                for mount in mounts:
                    self.assertEqual(collector.evaluate(mount["properties"]["azureFile"]["accountName"]),
                                     resource_name(storage, "Microsoft.Storage/storageAccounts"))
                    self.assertEqual(collector.evaluate(mount["properties"]["azureFile"]["shareName"]),
                                     "replay")
                app = next(resource for resource in collector.template["resources"]
                           if resource["type"] == "Microsoft.App/containerApps")
                self.assertNotIn("ingress", app["properties"]["configuration"])
                self.assertEqual(app["properties"]["workloadProfileName"], "Consumption")
                container = app["properties"]["template"]["containers"][0]
                liveness = [probe for probe in container["probes"] if probe["type"] == "Liveness"]
                self.assertEqual(len(liveness), 1)
                config = (ROOT / "otel-collector-config" / "collector.aca.yaml").read_text()
                health_check = re.search(
                    r"^  health_check:\n    endpoint: 0\.0\.0\.0:(\d+)$", config, re.MULTILINE)
                self.assertIsNotNone(health_check, "collector.aca.yaml must bind health_check on 0.0.0.0")
                self.assertRegex(config, r"(?m)^  extensions: \[.*\bhealth_check\b.*\]$")
                self.assertEqual(liveness[0]["httpGet"],
                                 {"path": "/", "port": int(health_check.group(1)), "scheme": "HTTP"})
                for mount in mounts:
                    name = collector.evaluate(mount["name"]).split("/")
                    mount_id = collector.functions["resourceId"](mount["type"], *name)
                    self.assertIn(mount_id, [collector.evaluate(value) for value in app["dependsOn"]])

    def test_project_identity_gets_foundry_user_at_parent_account_scope(self):
        outer, foundry_module, _ = self.foundry("offline-replay")
        deployment_id = outer.functions["resourceId"](
            "Microsoft.Resources/deployments", outer.evaluate(foundry_module["name"]))
        outer.references[deployment_id] = {
            "outputs": {
                "accountName": {"value": "test-foundry"},
                "projectPrincipalId": {"value": "test-project-principal"},
            }
        }
        roles_module = next(resource for resource in outer.template["resources"]
                            if "foundry-project-role" in resource["name"])
        roles = outer.child(roles_module)
        assignment = roles.template["resources"][0]
        role_guid = "53ca6127-db72-4b80-b1b0-d745d6d5456d"
        roles.functions["guid"] = lambda *args: hashlib.sha256(json.dumps(args).encode()).hexdigest()
        roles.functions["subscriptionResourceId"] = lambda kind, name: f"/subscriptions/test/providers/{kind}/{name}"
        account_id = f"{GROUP_ID}/providers/Microsoft.CognitiveServices/accounts/test-foundry"
        self.assertEqual(roles.evaluate(assignment["scope"]), account_id)
        self.assertEqual(roles.evaluate(assignment["properties"]["principalId"]), "test-project-principal")
        self.assertEqual(assignment["properties"]["principalType"], "ServicePrincipal")
        self.assertEqual(roles.evaluate(assignment["properties"]["roleDefinitionId"]),
                         f"/subscriptions/test/providers/Microsoft.Authorization/roleDefinitions/{role_guid}")
        expected_name = roles.functions["guid"]("test-project-principal", role_guid, account_id)
        self.assertEqual(roles.evaluate(assignment["name"]), expected_name)
        roles.parameters["projectPrincipalId"] = "different-principal"
        self.assertNotEqual(roles.evaluate(assignment["name"]), expected_name)
        roles.parameters["projectPrincipalId"] = "test-project-principal"
        roles.parameters["accountName"] = "different-account"
        self.assertNotEqual(roles.evaluate(assignment["name"]), expected_name)
