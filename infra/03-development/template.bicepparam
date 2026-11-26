// Copy this file to infra/03-development/replay.bicepparam and edit the values.
// From the repository root, run:
// bash ./deploy.sh <resource-group> ./infra/03-development/replay.bicepparam <location>
// or ./deploy.ps1 -ResourceGroup <resource-group> -ParametersFile ./infra/03-development/replay.bicepparam -Location <location>
using './main.bicep'

// Required. Prefix for the Azure resource names. Use 2-22 lowercase letters,
// digits, and nonconsecutive hyphens; start with a letter and end with a letter or digit.
param namePrefix = 'offline-replay'
