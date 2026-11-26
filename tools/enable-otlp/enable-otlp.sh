#!/usr/bin/env bash
set -euo pipefail
shopt -s nocasematch

usage() {
    echo "Usage: $0 <application-insights-resource-id> [azure-monitor-workspace-resource-id]"
}
fail() { echo "ERROR: $*" >&2; exit 1; }
validate_id() {
    local pattern="^/subscriptions/([[:xdigit:]]{8}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{4}-[[:xdigit:]]{12})/resourceGroups/([^/?#%[:space:][:cntrl:]]+)/providers/$2/([^/?#%[:space:][:cntrl:]]+)$"
    [[ $1 =~ $pattern ]] || fail "Invalid $3 resource ID: $1"
}

if [[ $# == 1 && ($1 == --help || $1 == -h) ]]; then usage; exit 0; fi
if (( $# < 1 || $# > 2 )); then usage >&2; exit 1; fi
app_id=$1
workspace_id=${2-}
validate_id "$app_id" 'Microsoft\.Insights/components' 'Application Insights'
subscription=${BASH_REMATCH[1]}
resource_group=${BASH_REMATCH[2]}
if (( $# == 2 )); then
    validate_id "$workspace_id" 'Microsoft\.Monitor/accounts' 'Azure Monitor workspace'
fi
for tool in az jq; do
    command -v "$tool" >/dev/null || fail "Required tool not found: $tool"
done

body_file=$(mktemp)
created_workspace_id=''
cleanup() {
    local status=$?
    rm -f "$body_file"
    if (( status != 0 )) && [[ -n $created_workspace_id ]]; then
        echo "No resources were deleted. Workspace creation was attempted at: $created_workspace_id" >&2
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

arm() {
    local method=$1 id=$2 version=$3 resource_subscription
    IFS=/ read -r _ _ resource_subscription _ <<< "$id"
    local args=(rest --method "$method" --url "$id?api-version=$version"
        --subscription "$resource_subscription" --only-show-errors)
    if [[ $method == get ]]; then
        args+=(--output json)
    else
        args+=(--body "@$body_file" --output none)
    fi
    az "${args[@]}" || fail "Azure REST $method failed for $id"
}
read_resource() {
    local response
    response=$(arm get "$1" "$2") || exit 1
    jq -e 'type == "object" and (.properties | type == "object")' \
        >/dev/null <<< "$response" || fail "Invalid Azure resource response for $1"
    printf '%s\n' "$response"
}
check_state() {
    case "$1" in
        Failed|Canceled|Cancelled) fail "$2 provisioning ended in $1" ;;
    esac
}
wait_workspace() {
    local attempt response state remaining deadline=$((SECONDS + 600))
    for ((attempt=0; attempt<=60; attempt++)); do
        response=$(read_resource "$workspace_id" '2025-10-03') || exit 1
        state=$(jq -er '.properties.provisioningState | select(type == "string" and length > 0)' \
            <<< "$response") || fail "Missing workspace provisioning state"
        check_state "$state" 'Azure Monitor workspace'
        [[ $state == Succeeded ]] && return
        remaining=$((deadline - SECONDS))
        (( attempt < 60 && remaining > 0 )) || fail "Timed out waiting for workspace provisioning (10 minutes)"
        (( remaining > 10 )) && remaining=10
        sleep "$remaining"
    done
}

app=$(read_resource "$app_id" '2020-02-02') || exit 1
location=$(jq -er '.location | select(type == "string") | select(test("\\S"))' <<< "$app") \
    || fail "Application Insights response has no location"
if [[ -z $workspace_id ]]; then
    workspace_id=$(jq -er '.properties.AzureMonitorWorkspaceResourceId
        | if . == null then "" elif type == "string" then . else error("invalid workspace link") end' \
        <<< "$app") || fail "Invalid Application Insights workspace link"
    if [[ -z $workspace_id ]]; then
        name="amw-$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
        workspace_id="/subscriptions/$subscription/resourceGroups/$resource_group/providers/Microsoft.Monitor/accounts/$name"
        created_workspace_id=$workspace_id
        echo "Creating Azure Monitor workspace: $workspace_id" >&2
        jq -n --arg location "$location" \
            '{location: $location, properties: {publicNetworkAccess: "Enabled"}}' > "$body_file"
        arm put "$workspace_id" '2025-10-03'
    fi
fi
validate_id "$workspace_id" 'Microsoft\.Monitor/accounts' 'Azure Monitor workspace'
echo "Waiting for Azure Monitor workspace: $workspace_id" >&2
wait_workspace

jq -n --arg id "$workspace_id" \
    '{properties: {AzureMonitorWorkspaceResourceId: $id}}' > "$body_file"
echo "Linking Application Insights: $app_id" >&2
arm patch "$app_id" '2020-02-02'

echo "Waiting for the OTLP traces endpoint and DCR..." >&2
deadline=$((SECONDS + 600))
for ((attempt=0; attempt<=60; attempt++)); do
    app=$(read_resource "$app_id" '2020-02-02') || exit 1
    state=$(jq -er '.properties.provisioningState
        | if . == null then "" elif type == "string" then . else error("invalid provisioning state") end' \
        <<< "$app") || fail "Invalid Application Insights provisioning state"
    check_state "$state" 'Application Insights'
    link=$(jq -er '.properties.AzureMonitorWorkspaceResourceId
        | if . == null then "" elif type == "string" then . else error("invalid workspace link") end' \
        <<< "$app") || fail "Invalid Application Insights workspace link"
    endpoint=$(jq -er '.properties.OTLPTracesEndpoint
        | if . == null then "" elif type == "string" then . else error("invalid traces endpoint") end' \
        <<< "$app") || fail "Invalid OTLP traces endpoint"
    dcr=$(jq -er '.properties.DataCollectionRuleResourceId
        | if . == null then "" elif type == "string" then . else error("invalid DCR ID") end' \
        <<< "$app") || fail "Invalid DCR resource ID"
    if [[ $link == "$workspace_id" && -n $endpoint && -n $dcr &&
        (-z $state || $state == Succeeded) ]]; then
        [[ $endpoint =~ ^https://[^/?#[:space:]]+(/[^[:space:]]*)?$ ]] || fail "Invalid HTTPS traces endpoint: $endpoint"
        validate_id "$dcr" 'Microsoft\.Insights/dataCollectionRules' 'DCR'
        jq -n --arg app "$app_id" --arg workspace "$workspace_id" \
            --arg endpoint "$endpoint" --arg dcr "$dcr" \
            '{applicationInsightsResourceId: $app, azureMonitorWorkspaceResourceId: $workspace,
              traceEndpoint: $endpoint, dataCollectionRuleResourceId: $dcr}'
        exit 0
    fi
    remaining=$((deadline - SECONDS))
    (( attempt < 60 && remaining > 0 )) || fail "Timed out waiting for OTLP provisioning (10 minutes)"
    (( remaining > 10 )) && remaining=10
    sleep "$remaining"
done
