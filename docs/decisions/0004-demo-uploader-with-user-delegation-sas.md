# ADR 0004: Ship demo upload scripts that use a user delegation SAS

- Status: Accepted
- Recorded: 2026-11-28, against commit `ebb9344`

## Decision

The accelerator includes Bash and PowerShell scripts that upload closed trace files to the `replay` share (ADR 0003) with the Azure CLI. They authenticate with a short-lived user delegation SAS token, signed with the uploader's Microsoft Entra identity. The scripts exist to demonstrate the end-to-end flow; they are not a recommended production transfer.

## Context

A real disconnected site is likely to have a secure file exchange already, and its operators decide how files leave the site. The accelerator still needs a transfer step that a developer can run on one machine. That step must be safe to repeat after a partial failure, and must never let the replay collector read a half-written file.

## Decision details

`create-upload-sas.sh` and `create-upload-sas.ps1` request a share-scoped SAS token with read and write permissions, HTTPS only, valid for 60 minutes by default and at most 10080 minutes (seven days, the limit for user delegation keys).

`upload-traces.sh` and `upload-traces.ps1` then process each file:

1. Accept only closed, rotated files named `traces-*-size.jsonl`.
2. Check that every line is a JSON object of at most 1 MiB, and upload nothing from a file that fails.
3. Name the upload `traces-<source-id>-<sha256 of the content>.jsonl`, and skip it if that name already exists.
4. Upload the content as `<name>.tmp`, then publish it with a server-side rename that refuses to overwrite an existing file.

The `.tmp` name does not match the receiver's `traces-*.jsonl` pattern, so the collector sees each file only after it is complete.

## Consequences

- The site never holds a storage account key; a token expires after its validity period.
- Repeating an upload is safe: the content hash makes the name stable, and existing files are skipped.
- The uploader needs the Azure CLI and an Entra sign-in with file data permissions when it creates the token.
- A failed rename can leave a `.tmp` file on the share, and the script reports it. Cleaning it up is manual.
- The scripts check records against 1 MiB, the receiver's default record limit, while `otel-collector-config/collector.aca.yaml` raises `max_log_size` to 16 MiB. The scripts are therefore stricter than the deployed receiver.
- Uploads use the storage account's public endpoint, so public network access stays enabled (ADR 0003).

## Alternatives considered

Integrating the site's existing file exchange is the expected production approach. It may need automation that copies files from the exchange to the share, or a mount of a share that the exchange provides. [Adapting and extending](../adapting-extending.md) describes an Azure Storage-only variant with Blob SFTP uploads.

## Evidence

- `create-upload-sas.sh:11-36`: validity limits and SAS parameters.
- `upload-traces.sh:46-112`: file name check, validation, content-hash naming, `.tmp` upload and rename.
- `tests/test_upload_traces.py`: offline tests of the upload script.
