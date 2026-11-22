#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
    printf 'Usage: bash %s <storage-account> <share> [validity-minutes=60]\n' "$0" >&2
    exit 2
fi

account=$1
share=$2
minutes=${3:-60}
if [[ ! $account =~ ^[a-z0-9]{3,24}$ ||
      ! $share =~ ^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$ ||
      ! $minutes =~ ^[1-9][0-9]{0,4}$ ]]; then
    printf 'Expected a valid storage account, share, and validity of 1-10080 minutes.\n' >&2
    exit 2
fi
if (( minutes > 10080 )); then
    printf 'User-delegation keys cannot be valid for more than seven days (10080 minutes).\n' >&2
    exit 2
fi
for tool in az jq; do
    if ! command -v "$tool" > /dev/null; then
        printf 'Required tool not found: %s\n' "$tool" >&2
        exit 2
    fi
done

expiry=$(jq -nr --arg minutes "$minutes" \
    '(now + ($minutes | tonumber) * 60) | strftime("%Y-%m-%dT%H:%M:%SZ")')

# Do not let inherited Shared Key credentials bypass issuer identity authentication.
if ! token=$(AZURE_STORAGE_SAS_TOKEN='' AZURE_STORAGE_KEY='' AZURE_STORAGE_CONNECTION_STRING='' \
    az storage share generate-sas \
    --account-name "$account" --name "$share" --auth-mode login --as-user --backup-intent \
    --permissions rw --https-only --expiry "$expiry" \
    --output tsv --only-show-errors); then
    printf 'SAS generation failed; use an Azure CLI with --as-user support and sign in with file delegation and data-access permissions.\n' >&2
    exit 1
fi

if [[ ! $token =~ ^[a-zA-Z0-9%\&=+._~:/-]+$ ||
      "&$token&" != *"&sp=rw&"* ||
      "&$token&" != *"&sr=s&"* ||
      "&$token&" != *"&spr=https&"* ||
      "&$token&" != *"&sks=f&"* ||
      ! $token =~ (^|\&)skoid=[^\&]+ ||
      $token =~ (^|\&)sduoid= ||
      ! $token =~ (^|\&)sig=[^\&]+ ]]; then
    printf 'Azure CLI did not return an unbound, HTTPS-only, read/write File service user-delegation share SAS token.\n' >&2
    exit 1
fi
printf '%s\n' "$token"
