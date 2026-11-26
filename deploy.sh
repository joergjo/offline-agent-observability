#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 3 || -z ${1:-} || -z ${2:-} || -z ${3:-} ]]; then
    printf 'Usage: bash %s <resource-group> <parameters.bicepparam> <location>\n' "$0" >&2
    printf 'Example: bash %s offline-replay ./infra/03-development/replay.bicepparam westeurope\n' "$0" >&2
    printf 'Copy infra/03-development/template.bicepparam to infra/03-development/replay.bicepparam and edit it first.\n' >&2
    printf 'Collector-only: bash %s offline-replay ./infra/02-collector-only/replay.bicepparam westeurope\n' "$0" >&2
    printf 'Copy infra/02-collector-only/template.bicepparam to infra/02-collector-only/replay.bicepparam and supply the existing traces endpoint and DCR resource ID.\n' >&2
    exit 2
fi

if [[ $2 != *.bicepparam || ! -f $2 ]]; then
    printf 'Expected an existing .bicepparam file: %s\n' "$2" >&2
    exit 2
fi

az group create --name "$1" --location "$3" --output none

deployment=$(az deployment group create \
    --resource-group "$1" \
    --parameters "$2" \
    --query '[[name, properties.outputs.collectorPrincipalId.value, properties.outputs.dataCollectionRuleResourceId.value]]' \
    --output tsv)

IFS=$'\t' read -r deployment_name principal_id rule_id <<< "$deployment"
if [[ -z "$deployment_name" || -z "$principal_id" || "$principal_id" == None || "$rule_id" != /* ]]; then
    printf 'Deployment did not return the collector principal ID and managed DCR resource ID.\n' >&2
    exit 1
fi

az role assignment create \
    --assignee-object-id "$principal_id" \
    --assignee-principal-type ServicePrincipal \
    --role 3913510d-42f4-4e42-8a64-420c390055eb \
    --scope "$rule_id" --output none

az deployment group show --resource-group "$1" --name "$deployment_name" \
    --query properties.outputs --output json
