#requires -Version 7.0
<#
.SYNOPSIS
Deploys the IaC selected by a Bicep parameter file and grants collector access.
.PARAMETER ParametersFile
Path to an existing .bicepparam file. For development, copy
infra/03-development/template.bicepparam to infra/03-development/replay.bicepparam
and edit the values before deploying.
For collector-only, copy infra/02-collector/template.bicepparam to
infra/02-collector/replay.bicepparam and supply the existing traces endpoint
and DCR resource ID.
For Foundry + collector, copy infra/01-foundry/template.bicepparam to
infra/01-foundry/replay.bicepparam and configure location, model and naming seed.
.EXAMPLE
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/03-development/replay.bicepparam -Location swedencentral
Run from the repository root to deploy the development setup without Foundry.
.EXAMPLE
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/02-collector/replay.bicepparam -Location swedencentral
Run from the repository root to deploy the collector against an existing destination.
.EXAMPLE
./deploy.ps1 -ResourceGroup offline-replay -ParametersFile ./infra/01-foundry/replay.bicepparam -Location swedencentral
Deploys Foundry and monitoring first, then reuses the collector template.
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
$PSNativeCommandUseErrorActionPreference = $false
if ($ParametersFile -notlike '*.bicepparam' -or
    -not (Test-Path -LiteralPath $ParametersFile -PathType Leaf)) {
    throw "Expected an existing .bicepparam file: $ParametersFile"
}
if (-not (Get-Command az -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Required tool not found: az'
}

function Invoke-Azure([string[]]$Arguments) {
    $response = az @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Azure CLI failed: $($Arguments[0]) $($Arguments[1])"
    }
    return $response
}
function Read-Outputs($Json) {
    $result = ($Json -join "`n") | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($result -isnot [Collections.IDictionary]) {
        throw 'Invalid deployment output JSON.'
    }
    return $result
}
function Get-OutputValue($Outputs, [string]$Name) {
    $entry = $Outputs[$Name]
    if ($entry -isnot [Collections.IDictionary] -or
        $entry['value'] -isnot [string] -or
        [string]::IsNullOrWhiteSpace($entry['value']) -or $entry['value'] -eq 'None') {
        throw "Deployment did not return a valid $Name output."
    }
    return $entry['value']
}

Invoke-Azure @('group', 'create', '--name', $ResourceGroup, '--location', $Location, '--output', 'none')
Invoke-Azure @('group', 'update', '--name', $ResourceGroup, '--set', 'tags.SecurityControl=Ignore', '--output', 'none')
[Console]::Error.WriteLine("Deploying scenario selected by $ParametersFile...")
$azArgs = @(
    'deployment', 'group', 'create'
    '--resource-group', $ResourceGroup
    '--parameters', $ParametersFile
    '--query', 'properties.outputs', '--output', 'json'
)
$outputs = Read-Outputs (Invoke-Azure $azArgs)

if ($outputs.Contains('collectorNamePrefix')) {
    $accountId = Get-OutputValue $outputs 'foundryAccountResourceId'
    if ($accountId -notlike '/subscriptions/*') {
        throw 'Invalid Foundry account resource ID.'
    }
    $prefix = Get-OutputValue $outputs 'collectorNamePrefix'
    if ($prefix.Length -lt 2 -or $prefix.Length -gt 22 -or
        $prefix -cnotmatch '^[a-z][a-z0-9-]*[a-z0-9]$' -or $prefix.Contains('--')) {
        throw 'Invalid collector name prefix.'
    }
    $endpoint = Get-OutputValue $outputs 'traceEndpoint'
    if ($endpoint -cnotlike 'https://*') {
        throw 'Invalid HTTPS traces endpoint.'
    }
    $destinationRule = Get-OutputValue $outputs 'dataCollectionRuleResourceId'
    if ($destinationRule -notlike '/subscriptions/*') {
        throw 'Invalid DCR resource ID.'
    }
    $storageName = Get-OutputValue $outputs 'collectorStorageAccountName'
    if ($storageName -cnotmatch '^[a-z0-9]{3,24}$') {
        throw 'Invalid collector Storage account name.'
    }
    $foundryOutputs = $outputs

    [Console]::Error.WriteLine('Deploying collector against the Foundry monitoring destination...')
    $azArgs = @(
        'deployment', 'group', 'create'
        '--resource-group', $ResourceGroup, '--name', "${prefix}-collector-deployment"
        '--template-file', (Join-Path $PSScriptRoot 'infra/02-collector/main.bicep')
        '--parameters', "namePrefix=$prefix", "tracesEndpoint=$endpoint",
            "existingDataCollectionRuleResourceId=$destinationRule", "storageAccountName=$storageName"
        '--query', 'properties.outputs', '--output', 'json'
    )
    $outputs = Read-Outputs (Invoke-Azure $azArgs)
    if ((Get-OutputValue $outputs 'traceEndpoint') -cne $endpoint -or
        (Get-OutputValue $outputs 'dataCollectionRuleResourceId') -cne $destinationRule) {
        throw 'Collector outputs do not match the Foundry monitoring destination.'
    }
    if ((Get-OutputValue $outputs 'storageAccountName') -cne $storageName) {
        throw 'Collector Storage account does not match the Foundry naming contract.'
    }
    foreach ($key in $outputs.Keys) {
        $foundryOutputs[$key] = $outputs[$key]
    }
    $outputs = $foundryOutputs
}

$principalId = Get-OutputValue $outputs 'collectorPrincipalId'
$ruleId = Get-OutputValue $outputs 'dataCollectionRuleResourceId'
if ($ruleId -notlike '/*') {
    throw 'Invalid DCR resource ID.'
}

[Console]::Error.WriteLine('Granting collector publishing permission on the DCR...')
Invoke-Azure @('role', 'assignment', 'create', '--assignee-object-id', $principalId,
    '--assignee-principal-type', 'ServicePrincipal', '--role', '3913510d-42f4-4e42-8a64-420c390055eb',
    '--scope', $ruleId, '--output', 'none')
$summary = @()
foreach ($name in @(
    'foundryProjectEndpoint', 'foundryModelEndpoint', 'foundryModelDeploymentName', 'foundryModelVersion'
    'collectorAppName', 'storageAccountName', 'fileShareName', 'applicationInsightsName'
    'traceEndpoint', 'dataCollectionRuleResourceId'
)) {
    if ($outputs.Contains($name)) {
        $summary += "  ${name}: $(Get-OutputValue $outputs $name)"
    }
}
[Console]::Error.WriteLine('Deployment complete. Values for subsequent steps:')
foreach ($line in $summary) {
    [Console]::Error.WriteLine($line)
}
$outputs | ConvertTo-Json -Depth 10
