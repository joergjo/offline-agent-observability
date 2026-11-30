#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 3 || -z ${1:-} || -z ${2:-} || -z ${3:-} ]]; then
    printf 'Usage: %s <resource-group> <parameters.bicepparam> <location>\n' "$0" >&2
    printf 'Example: %s offline-replay ./infra/03-development/replay.bicepparam swedencentral\n' "$0" >&2
    printf 'Copy infra/03-development/template.bicepparam to infra/03-development/replay.bicepparam and edit it first.\n' >&2
    printf 'Foundry + collector: %s offline-replay ./infra/01-foundry/replay.bicepparam swedencentral\n' "$0" >&2
    printf 'Copy infra/01-foundry/template.bicepparam and configure its location, model and stable naming seed.\n' >&2
    printf 'Collector-only: %s offline-replay ./infra/02-collector/replay.bicepparam swedencentral\n' "$0" >&2
    printf 'Copy infra/02-collector/template.bicepparam and supply the existing traces endpoint and DCR resource ID.\n' >&2
    exit 2
fi

if [[ $2 != *.bicepparam || ! -f $2 ]]; then
    printf 'Expected an existing .bicepparam file: %s\n' "$2" >&2
    exit 2
fi

fail() { echo "ERROR: $*" >&2; exit 1; }
for tool in az jq; do
    command -v "$tool" >/dev/null || fail "Required tool not found: $tool"
done
repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

get_output() {
    jq -er --arg name "$1" '.[$name].value | select(type == "string" and length > 0 and . != "None")' \
        <<< "$outputs" || fail "Deployment did not return a valid $1 output."
}
check_outputs() {
    jq -e 'type == "object"' >/dev/null <<< "$outputs" || fail "Invalid deployment output JSON."
}

az group create --name "$1" --location "$3" --output none
az group update --name "$1" --set tags.SecurityControl=Ignore --output none
echo "Deploying scenario selected by $2..." >&2
outputs=$(az deployment group create \
    --resource-group "$1" \
    --parameters "$2" \
    --query properties.outputs --output json)
check_outputs

if jq -e 'has("collectorNamePrefix")' >/dev/null <<< "$outputs"; then
    account_id=$(get_output foundryAccountResourceId)
    [[ $account_id == /subscriptions/* ]] || fail "Invalid Foundry account resource ID."
    prefix=$(get_output collectorNamePrefix)
    [[ ${#prefix} -ge 2 && ${#prefix} -le 22 &&
        $prefix =~ ^[a-z][a-z0-9-]*[a-z0-9]$ && $prefix != *--* ]] || fail "Invalid collector name prefix."
    endpoint=$(get_output traceEndpoint)
    [[ $endpoint == https://* ]] || fail "Invalid HTTPS traces endpoint."
    destination_rule=$(get_output dataCollectionRuleResourceId)
    [[ $destination_rule == /subscriptions/* ]] || fail "Invalid DCR resource ID."
    storage_name=$(get_output collectorStorageAccountName)
    [[ $storage_name =~ ^[a-z0-9]{3,24}$ ]] || fail "Invalid collector Storage account name."
    foundry_outputs=$outputs

    echo "Deploying collector against the Foundry monitoring destination..." >&2
    outputs=$(az deployment group create \
        --resource-group "$1" --name "${prefix}-collector-deployment" \
        --template-file "$repo_dir/infra/02-collector/main.bicep" \
        --parameters "namePrefix=$prefix" "tracesEndpoint=$endpoint" \
            "existingDataCollectionRuleResourceId=$destination_rule" \
            "storageAccountName=$storage_name" \
        --query properties.outputs --output json)
    check_outputs
    [[ $(get_output traceEndpoint) == "$endpoint" &&
        $(get_output dataCollectionRuleResourceId) == "$destination_rule" ]] \
        || fail "Collector outputs do not match the Foundry monitoring destination."
    [[ $(get_output storageAccountName) == "$storage_name" ]] \
        || fail "Collector Storage account does not match the Foundry naming contract."
    outputs=$(jq -n --argjson foundry "$foundry_outputs" --argjson collector "$outputs" \
        '$foundry * $collector')
fi

principal_id=$(get_output collectorPrincipalId)
rule_id=$(get_output dataCollectionRuleResourceId)
[[ $rule_id == /* ]] || fail "Invalid DCR resource ID."

echo "Granting collector publishing permission on the DCR..." >&2
az role assignment create \
    --assignee-object-id "$principal_id" \
    --assignee-principal-type ServicePrincipal \
    --role 3913510d-42f4-4e42-8a64-420c390055eb \
    --scope "$rule_id" --output none

summary=''
for name in foundryProjectEndpoint foundryModelEndpoint foundryModelDeploymentName foundryModelVersion \
    collectorAppName storageAccountName fileShareName applicationInsightsName traceEndpoint dataCollectionRuleResourceId; do
    if jq -e --arg name "$name" 'has($name)' >/dev/null <<< "$outputs"; then
        value=$(get_output "$name")
        printf -v summary '%s  %s: %s\n' "$summary" "$name" "$value"
    fi
done
printf 'Deployment complete. Values for subsequent steps:\n%s' "$summary" >&2
printf '%s\n' "$outputs"
