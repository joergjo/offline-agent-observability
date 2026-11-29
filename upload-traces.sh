#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# -lt 4 ]]; then
    printf 'Usage: %s <storage-account> <share> <source-id> <closed-backup.jsonl> [...]\n' "$0" >&2
    exit 2
fi

account=$1
share=$2
source_id=$3
shift 3

if [[ ! $account =~ ^[a-z0-9]{3,24}$ ||
      ! $share =~ ^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$ ||
      ! $source_id =~ ^[a-zA-Z0-9_-]{1,64}$ ]]; then
    printf 'Invalid storage account, share, or source ID.\n' >&2
    exit 2
fi

if [[ -z ${AZURE_STORAGE_SAS_TOKEN:-} ]]; then
    printf 'Set AZURE_STORAGE_SAS_TOKEN to a SAS token for the existing SMB file share.\n' >&2
    exit 2
fi
for tool in jq az shasum; do
    if ! command -v "$tool" > /dev/null; then
        printf 'Required tool not found: %s\n' "$tool" >&2
        exit 2
    fi
done

sas=${AZURE_STORAGE_SAS_TOKEN#\?}
if [[ ! $sas =~ ^[a-zA-Z0-9%\&=+._~:/-]+$ ]]; then
    printf 'SAS token contains invalid URL query characters.\n' >&2
    exit 2
fi
base_url="https://${account}.file.core.windows.net/${share}"
storage_api_version=2026-10-06
staged=$(mktemp "${TMPDIR:-/tmp}/upload-traces.XXXXXX")
trap 'rm -f "$staged"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

for backup in "$@"; do
    if [[ ! -f $backup || ${backup##*/} != traces-*-size.jsonl ]]; then
        printf 'Expected a closed, size-rotated traces backup: %s\n' "$backup" >&2
        exit 2
    fi

    printf 'Validating %s\n' "$backup"
    # Match the replay exporter's 900 KiB batch maximum, so no record forces a
    # request above 1 MB (ADR 0007).
    if ! jq --binary -Rnc '
        inputs
        | select(test("\\S"))
        | fromjson
        | if type != "object" then error("expected a JSON object")
          elif (tojson | utf8bytelength) > 921600 then
            error("record exceeds the 900 KiB export batch maximum")
          else .
          end
    ' "$backup" > "$staged"; then
        printf 'Validation failed; nothing uploaded for %s\n' "$backup" >&2
        exit 1
    fi
    if [[ ! -s $staged ]]; then
        printf 'No JSON records in %s; skipping.\n' "$backup"
        continue
    fi

    digest=$(shasum -a 256 "$staged")
    digest=${digest%% *}
    name="traces-${source_id}-${digest}.jsonl"
    final_url="${base_url}/${name}"
    if ! exists=$(az storage file exists \
        --account-name "$account" --share-name "$share" --path "$name" \
        --sas-token "$sas" --auth-mode key --backup-intent --timeout 60 \
        --query exists --output tsv --only-show-errors); then
        printf 'Cannot check destination %s; upload aborted.\n' "$name" >&2
        exit 1
    fi
    case "$exists" in
        true)
            printf 'Already published: %s\n' "$name"
            continue
            ;;
        false) ;;
        *)
            printf 'Unexpected existence-check response for %s: %s\n' "$name" "$exists" >&2
            exit 1
            ;;
    esac

    temporary_url="${final_url}.tmp"
    printf 'Uploading %s\n' "$name"
    if ! az storage file upload \
        --account-name "$account" --share-name "$share" --path "${name}.tmp" \
        --source "$staged" --sas-token "$sas" --auth-mode key --backup-intent \
        --validate-content --no-progress --timeout 60 \
        --output none --only-show-errors; then
        printf 'Upload failed; unpublished .tmp file may remain for %s\n' "$name" >&2
        exit 1
    fi

    # Publish with a server-side rename, never a second copy to a watched name.
    if ! az rest --method put --skip-authorization-header \
        --url "${final_url}?comp=rename&api-version=${storage_api_version}&${sas}" \
        --headers "x-ms-version=${storage_api_version}" \
            'x-ms-file-request-intent=backup' \
            "x-ms-date=$(LC_ALL=C date -u '+%a, %d %b %Y %H:%M:%S GMT')" \
            "x-ms-file-rename-source=${temporary_url}" \
            'x-ms-file-rename-replace-if-exists=false' \
        --output none --only-show-errors; then
        printf 'Publication failed or its outcome is uncertain for %s; inspect the share before retrying.\n' "$name" >&2
        exit 1
    fi
    printf 'Published: %s\n' "$name"
done
