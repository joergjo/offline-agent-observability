// Copy this file to infra/02-collector-only/replay.bicepparam and edit the values.
// From the repository root, run:
// bash ./deploy.sh <resource-group> ./infra/02-collector-only/replay.bicepparam <location>
// or ./deploy.ps1 -ResourceGroup <resource-group> -ParametersFile ./infra/02-collector-only/replay.bicepparam -Location <location>
using './main.bicep'

// Required. Prefix for the Azure resource names. Use 2-22 lowercase letters,
// digits, and nonconsecutive hyphens; start with a letter and end with a letter or digit.
param namePrefix = 'offline-replay'

// Required. Replace this synthetic placeholder with the full HTTPS OTLP traces
// endpoint from the existing Application Insights resource (OTLPTracesEndpoint).
param tracesEndpoint = 'https://replace-me.invalid/v1/traces'

// Required. Replace this synthetic placeholder with the same destination's
// DataCollectionRuleResourceId. The deployer must be able to assign roles there.
param existingDataCollectionRuleResourceId = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/replace-me/providers/Microsoft.Insights/dataCollectionRules/replace-me'
