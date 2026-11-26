#requires -Version 7.0
<#
.SYNOPSIS
Deploys the IaC selected by a Bicep parameter file and grants collector access.
.PARAMETER ParametersFile
Path to an existing .bicepparam file. For development, copy
infra/03-development/template.bicepparam to infra/03-development/replay.bicepparam
and edit the values before deploying.
For collector-only, copy infra/02-collector-only/template.bicepparam to
infra/02-collector-only/replay.bicepparam and supply the existing traces endpoint
and DCR resource ID.
.EXAMPLE
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/03-development/replay.bicepparam -Location westeurope
Run from the repository root to deploy the development setup without Foundry.
.EXAMPLE
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/02-collector-only/replay.bicepparam -Location westeurope
Run from the repository root to deploy the collector against an existing destination.
#>
param(
    [Parameter(Mandatory)]
    [string]$ResourceGroup,

    [Parameter(Mandatory)]
    [string]$ParametersFile,

    [Parameter(Mandatory)]
    [string]$Location
)

$ErrorActionPreference = 'Stop'
if ($ParametersFile -notlike '*.bicepparam' -or
    -not (Test-Path -LiteralPath $ParametersFile -PathType Leaf)) {
    throw "Expected an existing .bicepparam file: $ParametersFile"
}

az group create --name $ResourceGroup --location $Location --output none
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$azArgs = @(
    'deployment', 'group', 'create'
    '--resource-group', $ResourceGroup
    '--parameters', $ParametersFile
    '--query', 'properties.outputs', '--output', 'json'
)
$outputsJson = az @azArgs
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$outputs = $outputsJson | ConvertFrom-Json
$principalId = $outputs.collectorPrincipalId.value
$ruleId = $outputs.dataCollectionRuleResourceId.value
if ([string]::IsNullOrWhiteSpace($principalId) -or $ruleId -notlike '/*') {
    throw 'Deployment did not return the collector principal ID and managed DCR resource ID.'
}

az role assignment create --assignee-object-id $principalId `
    --assignee-principal-type ServicePrincipal `
    --role 3913510d-42f4-4e42-8a64-420c390055eb `
    --scope $ruleId --output none
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$outputsJson
