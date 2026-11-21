#requires -Version 7.0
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
