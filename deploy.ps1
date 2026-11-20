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
az @azArgs
exit $LASTEXITCODE
