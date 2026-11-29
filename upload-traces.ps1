#requires -Version 7.4
param(
    [Parameter(Mandatory)]
    [string]$StorageAccount,

    [Parameter(Mandatory)]
    [string]$Share,

    [Parameter(Mandatory)]
    [string]$SourceId,

    [Parameter(Mandatory)]
    [string[]]$Backup
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($StorageAccount -cnotmatch '^[a-z0-9]{3,24}$' -or
    $Share -cnotmatch '^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$' -or
    $SourceId -cnotmatch '^[a-zA-Z0-9_-]{1,64}$') {
    throw 'Invalid storage account, share, or source ID.'
}
if ([string]::IsNullOrWhiteSpace($env:AZURE_STORAGE_SAS_TOKEN)) {
    throw 'Set AZURE_STORAGE_SAS_TOKEN to a SAS token for the existing SMB file share.'
}
foreach ($tool in @('jq', 'az')) {
    if (-not (Get-Command $tool -CommandType Application -ErrorAction SilentlyContinue)) {
        throw "Required tool not found: $tool"
    }
}

$sas = $env:AZURE_STORAGE_SAS_TOKEN -replace '^\?', ''
if ($sas -cnotmatch '^[a-zA-Z0-9%&=+._~:/-]+$') {
    throw 'SAS token contains invalid URL query characters.'
}
$azUsesCmd = $IsWindows -and (Get-Command az).Source -match '\.(cmd|bat)$'
$sasArgument = $sas
if ($azUsesCmd) {
    # PowerShell's legacy batch-file marshalling does not quote ampersands.
    $sasArgument = '"' + $sas + '"'
}
$baseUrl = "https://$StorageAccount.file.core.windows.net/$Share"
$storageApiVersion = '2026-10-06'
$staged = [System.IO.Path]::GetTempFileName()
try {
    if (-not $IsWindows) {
        [System.IO.File]::SetUnixFileMode($staged,
            [System.IO.UnixFileMode]::UserRead -bor [System.IO.UnixFileMode]::UserWrite)
    }
    $filter = @'
inputs
| select(test("\\S"))
| fromjson
| if type != "object" then error("expected a JSON object")
  elif (tojson | utf8bytelength) > 921600 then
    error("record exceeds the 900 KiB export batch maximum")
  else .
  end
'@

    foreach ($pattern in $Backup) {
        $files = @(Get-Item -Path $pattern)
        if ($files.Count -eq 0) {
            throw "No backups matched: $pattern"
        }
        foreach ($file in $files) {
            if ($file -isnot [System.IO.FileInfo] -or $file.Name -cnotlike 'traces-*-size.jsonl') {
                throw "Expected a closed, size-rotated traces backup: $($file.FullName)"
            }

            Write-Host "Validating $($file.FullName)"
            # PowerShell 7.4 preserves native stdout bytes; jq --binary keeps LF on Windows.
            & jq --binary -Rnc $filter $file.FullName > $staged
            if ($LASTEXITCODE -ne 0) {
                throw "Validation failed; nothing uploaded for $($file.FullName)"
            }
            if ((Get-Item -LiteralPath $staged).Length -eq 0) {
                Write-Host "No JSON records in $($file.FullName); skipping."
                continue
            }

            $digest = (Get-FileHash -LiteralPath $staged -Algorithm SHA256).Hash.ToLowerInvariant()
            $name = "traces-$SourceId-$digest.jsonl"
            $finalUrl = "$baseUrl/$name"
            $azArgs = @(
                'storage', 'file', 'exists'
                '--account-name', $StorageAccount, '--share-name', $Share, '--path', $name
                '--sas-token', $sasArgument, '--auth-mode', 'key', '--backup-intent', '--timeout', '60'
                '--query', 'exists', '--output', 'tsv', '--only-show-errors'
            )
            $exists = az @azArgs
            if ($LASTEXITCODE -ne 0) {
                throw "Cannot check destination $name; upload aborted."
            }
            if ($exists -ceq 'true') {
                Write-Host "Already published: $name"
                continue
            }
            if ($exists -cne 'false') {
                throw "Unexpected existence-check response for ${name}: $exists"
            }

            $temporaryUrl = "$finalUrl.tmp"
            Write-Host "Uploading $name"
            $azArgs = @(
                'storage', 'file', 'upload'
                '--account-name', $StorageAccount, '--share-name', $Share, '--path', "$name.tmp"
                '--source', $staged, '--sas-token', $sasArgument, '--auth-mode', 'key', '--backup-intent'
                '--validate-content', '--no-progress', '--timeout', '60'
                '--output', 'none', '--only-show-errors'
            )
            az @azArgs
            if ($LASTEXITCODE -ne 0) {
                throw "Upload failed; unpublished .tmp file may remain for $name"
            }

            $date = [DateTime]::UtcNow.ToString('R', [Globalization.CultureInfo]::InvariantCulture)
            $renameUrl = "${finalUrl}?comp=rename&api-version=$storageApiVersion&$sas"
            if ($azUsesCmd) {
                $renameUrl = '"' + $renameUrl + '"'
            }
            $azArgs = @(
                'rest', '--method', 'put', '--skip-authorization-header'
                '--url', $renameUrl
                '--headers', "x-ms-version=$storageApiVersion", "x-ms-date=$date"
                'x-ms-file-request-intent=backup'
                "x-ms-file-rename-source=$temporaryUrl", 'x-ms-file-rename-replace-if-exists=false'
                '--output', 'none', '--only-show-errors'
            )
            az @azArgs
            if ($LASTEXITCODE -ne 0) {
                throw "Publication failed or its outcome is uncertain for $name; inspect the share before retrying."
            }
            Write-Host "Published: $name"
        }
    }
}
finally {
    Remove-Item -LiteralPath $staged -Force
}
