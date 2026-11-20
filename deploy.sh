#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 3 || -z ${1:-} || -z ${2:-} || -z ${3:-} ]]; then
    printf 'Usage: bash %s <resource-group> <parameters.bicepparam> <location>\n' "$0" >&2
    exit 2
fi

if [[ $2 != *.bicepparam || ! -f $2 ]]; then
    printf 'Expected an existing .bicepparam file: %s\n' "$2" >&2
    exit 2
fi

az group create --name "$1" --location "$3" --output none

az deployment group create \
    --resource-group "$1" \
    --parameters "$2" \
    --query properties.outputs --output json
