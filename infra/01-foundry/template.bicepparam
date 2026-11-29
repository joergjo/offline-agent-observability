// Copy to infra/01-foundry/replay.bicepparam and edit the values.
// The root scripts deploy Foundry/monitoring, then reuse infra/02-collector.
// ./deploy.sh <resource-group> ./infra/01-foundry/replay.bicepparam <location>
// ./deploy.ps1 -ResourceGroup <resource-group> -ParametersFile ./infra/01-foundry/replay.bicepparam -Location <location>
using './main.bicep'

// Required. Common resource prefix: 2-22 lowercase letters, digits and
// nonconsecutive hyphens; start with a letter and end with a letter or digit.
// Storage removes hyphens and takes at most 17 prefix characters.
param namePrefix = 'offline-replay'

// Required by the pinned sample's region constraints. Normally match the
// resource-group location passed to the root deployment script.
param location = 'swedencentral'

// Keep unchanged on reruns. Changing this selects new Foundry resource names.
param deploymentSeed = 'v1'
// Independent project name, with no prefix or uniqueness suffix.
param firstProjectName = 'offline-agents'

// Verify model availability and quota in the chosen resource-group region.
param modelName = 'gpt-5.2'
param modelFormat = 'OpenAI'
param modelVersion = '2025-12-11'
param modelSkuName = 'GlobalStandard'
// Rate limit in units of 1,000 tokens per minute: 250 = 250,000 TPM.
param modelCapacity = 250
