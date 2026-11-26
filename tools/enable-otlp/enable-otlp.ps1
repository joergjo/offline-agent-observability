#requires -Version 7.4
<#
.SYNOPSIS
Enable OTLP on an existing Application Insights resource.
.DESCRIPTION
Use a supplied Azure Monitor workspace, reuse the current link, or create a
workspace in the same resource group/location. Print endpoint/DCR details as JSON.
.EXAMPLE
./enable-otlp.ps1 -ApplicationInsightsResourceId /subscriptions/.../resourceGroups/.../providers/Microsoft.Insights/components/app
#>
param(
    [Parameter(Mandatory)]
    [ValidateNotNullOrEmpty()]
    [string]$ApplicationInsightsResourceId,

    [ValidateNotNullOrEmpty()]
    [string]$AzureMonitorWorkspaceResourceId
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
Set-StrictMode -Version Latest

function Assert-ResourceId([string]$Id, [string]$Type, [string]$Label) {
    $pattern = '^/subscriptions/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/resourceGroups/([^/?#%\s\x00-\x1f]+)/providers/' +
        $Type + '/([^/?#%\s\x00-\x1f]+)$'
    if ($Id -notmatch $pattern) {
        throw "Invalid $Label resource ID: $Id"
    }
}
Assert-ResourceId $ApplicationInsightsResourceId 'Microsoft\.Insights/components' 'Application Insights'
if ($PSBoundParameters.ContainsKey('AzureMonitorWorkspaceResourceId')) {
    Assert-ResourceId $AzureMonitorWorkspaceResourceId 'Microsoft\.Monitor/accounts' 'Azure Monitor workspace'
}
if (-not (Get-Command az -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Required tool not found: az'
}

$bodyFile = [IO.Path]::GetTempFileName()
$createdWorkspaceId = $null
function Invoke-Arm([string]$Method, [string]$Id, [string]$Version, $Body = $null) {
    $azArgs = @('rest', '--method', $Method, '--url', "${Id}?api-version=$Version",
        '--subscription', $Id.Split('/')[2], '--only-show-errors')
    if ($Method -eq 'get') {
        $azArgs += @('--output', 'json')
    } else {
        [IO.File]::WriteAllText($bodyFile, ($Body | ConvertTo-Json -Depth 10 -Compress),
            [Text.UTF8Encoding]::new($false))
        $azArgs += @('--body', "@$bodyFile", '--output', 'none')
    }
    $response = az @azArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Azure REST $Method failed for $Id"
    }
    if ($Method -eq 'get') {
        $resource = ($response -join "`n") | ConvertFrom-Json -AsHashtable
        if ($resource -isnot [Collections.IDictionary] -or
            $resource['properties'] -isnot [Collections.IDictionary]) {
            throw "Invalid Azure resource response for $Id"
        }
        return $resource
    }
}
function Get-OptionalString($Properties, [string]$Name) {
    $value = $Properties[$Name]
    if ($null -eq $value) { return '' }
    if ($value -isnot [string]) { throw "Invalid Application Insights property: $Name" }
    return $value
}
function Assert-ProvisioningState([string]$State, [string]$Label) {
    if ($State -in @('Failed', 'Canceled', 'Cancelled')) {
        throw "$Label provisioning ended in $State"
    }
}
function Wait-Poll([Diagnostics.Stopwatch]$Timer, [int]$Attempt, [string]$Label) {
    $remaining = 600 - $Timer.Elapsed.TotalSeconds
    if ($Attempt -ge 60 -or $remaining -le 0) {
        throw "Timed out waiting for $Label provisioning (10 minutes)"
    }
    Start-Sleep -Seconds ([Math]::Min(10, [Math]::Ceiling($remaining)))
}

try {
    if (-not $IsWindows) {
        [IO.File]::SetUnixFileMode($bodyFile,
            [IO.UnixFileMode]::UserRead -bor [IO.UnixFileMode]::UserWrite)
    }
    $app = Invoke-Arm 'get' $ApplicationInsightsResourceId '2020-02-02'
    $location = $app['location']
    if ($location -isnot [string] -or [string]::IsNullOrWhiteSpace($location)) {
        throw 'Application Insights response has no location'
    }
    $workspaceId = $AzureMonitorWorkspaceResourceId
    if (-not $workspaceId) {
        $workspaceId = Get-OptionalString $app['properties'] 'AzureMonitorWorkspaceResourceId'
        if (-not $workspaceId) {
            $parts = $ApplicationInsightsResourceId.Split('/')
            $name = 'amw-' + [Guid]::NewGuid().ToString('N')
            $workspaceId = "/subscriptions/$($parts[2])/resourceGroups/$($parts[4])/providers/Microsoft.Monitor/accounts/$name"
            $createdWorkspaceId = $workspaceId
            [Console]::Error.WriteLine("Creating Azure Monitor workspace: $workspaceId")
            Invoke-Arm 'put' $workspaceId '2025-10-03' @{
                location = $location
                properties = @{ publicNetworkAccess = 'Enabled' }
            }
        }
    }
    Assert-ResourceId $workspaceId 'Microsoft\.Monitor/accounts' 'Azure Monitor workspace'
    [Console]::Error.WriteLine("Waiting for Azure Monitor workspace: $workspaceId")
    $timer = [Diagnostics.Stopwatch]::StartNew()
    for ($attempt = 0; ; $attempt++) {
        $workspace = Invoke-Arm 'get' $workspaceId '2025-10-03'
        $state = $workspace['properties']['provisioningState']
        if ($state -isnot [string] -or [string]::IsNullOrWhiteSpace($state)) {
            throw 'Missing workspace provisioning state'
        }
        Assert-ProvisioningState $state 'Azure Monitor workspace'
        if ($state -eq 'Succeeded') { break }
        Wait-Poll $timer $attempt 'workspace'
    }

    [Console]::Error.WriteLine("Linking Application Insights: $ApplicationInsightsResourceId")
    Invoke-Arm 'patch' $ApplicationInsightsResourceId '2020-02-02' @{
        properties = @{ AzureMonitorWorkspaceResourceId = $workspaceId }
    }

    [Console]::Error.WriteLine('Waiting for the OTLP traces endpoint and DCR...')
    $timer.Restart()
    for ($attempt = 0; ; $attempt++) {
        $app = Invoke-Arm 'get' $ApplicationInsightsResourceId '2020-02-02'
        $properties = $app['properties']
        $state = Get-OptionalString $properties 'provisioningState'
        Assert-ProvisioningState $state 'Application Insights'
        $link = Get-OptionalString $properties 'AzureMonitorWorkspaceResourceId'
        $endpoint = Get-OptionalString $properties 'OTLPTracesEndpoint'
        $dcr = Get-OptionalString $properties 'DataCollectionRuleResourceId'
        if ($link -eq $workspaceId -and $endpoint -and $dcr -and
            (-not $state -or $state -eq 'Succeeded')) {
            if ($endpoint -notmatch '^https://[^/?#\s]+(/[^\s]*)?$') {
                throw "Invalid HTTPS traces endpoint: $endpoint"
            }
            Assert-ResourceId $dcr 'Microsoft\.Insights/dataCollectionRules' 'DCR'
            [ordered]@{
                applicationInsightsResourceId = $ApplicationInsightsResourceId
                azureMonitorWorkspaceResourceId = $workspaceId
                traceEndpoint = $endpoint
                dataCollectionRuleResourceId = $dcr
            } | ConvertTo-Json
            break
        }
        Wait-Poll $timer $attempt 'OTLP'
    }
} catch {
    if ($createdWorkspaceId) {
        [Console]::Error.WriteLine("No resources were deleted. Workspace creation was attempted at: $createdWorkspaceId")
    }
    throw
} finally {
    Remove-Item -LiteralPath $bodyFile -Force
}
