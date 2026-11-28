#requires -Version 7.0
<#
.SYNOPSIS
Creates a short-lived, HTTPS-only Azure Files user-delegation share SAS.
.EXAMPLE
$sas = ./create-upload-sas.ps1 -StorageAccount testaccount -Share replay -ValidityMinutes 60
Capture the token securely; do not enable transcripts or debug logging.
#>
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[a-z0-9]{3,24}\z', Options = 'None')]
    [string]$StorageAccount,

    [Parameter(Mandatory)]
    [ValidatePattern('^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]\z', Options = 'None')]
    [string]$Share,

    [ValidatePattern('^[1-9][0-9]{0,4}\z')]
    [string]$ValidityMinutes = '60'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ([int]$ValidityMinutes -gt 10080) {
    throw 'User-delegation keys cannot be valid for more than seven days (10080 minutes).'
}
if (-not (Get-Command az -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Required tool not found: az'
}

$expiry = [DateTime]::UtcNow.AddMinutes([int]$ValidityMinutes).ToString(
    "yyyy-MM-dd'T'HH:mm:ss'Z'", [Globalization.CultureInfo]::InvariantCulture)
$credentials = @{}
foreach ($name in 'AZURE_STORAGE_SAS_TOKEN', 'AZURE_STORAGE_KEY', 'AZURE_STORAGE_CONNECTION_STRING') {
    $credentials[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
try {
    # Issuance must authenticate the issuer, not inherited Shared Key credentials.
    foreach ($name in $credentials.Keys) {
        if (-not [string]::IsNullOrEmpty($credentials[$name])) {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
    }
    $token = az storage share generate-sas `
        --account-name $StorageAccount --name $Share --auth-mode login --as-user --backup-intent `
        --permissions rw --https-only --expiry $expiry --output tsv --only-show-errors
    if ($LASTEXITCODE -ne 0) {
        throw 'SAS generation failed; use an Azure CLI with --as-user support and sign in with file delegation and data-access permissions.'
    }
}
finally {
    foreach ($name in $credentials.Keys) {
        if (-not [string]::IsNullOrEmpty($credentials[$name])) {
            [Environment]::SetEnvironmentVariable($name, $credentials[$name], 'Process')
        }
    }
}

if ($token -isnot [string] -or
    $token -cnotmatch '^[a-zA-Z0-9%&=+._~:/-]+\z' -or
    "&$token&" -cnotlike '*&sp=rw&*' -or
    "&$token&" -cnotlike '*&sr=s&*' -or
    "&$token&" -cnotlike '*&spr=https&*' -or
    "&$token&" -cnotlike '*&sks=f&*' -or
    $token -cnotmatch '(^|&)skoid=[^&]+' -or
    $token -cmatch '(^|&)sduoid=' -or
    $token -cnotmatch '(^|&)sig=[^&]+') {
    throw 'Azure CLI did not return an unbound, HTTPS-only, read/write File service user-delegation share SAS token.'
}
$token
