# ADR 0010: Limit uploaded trace records to 900 KiB

- Status: Accepted
- Recorded: 2026-11-29, against commit `72853a3`

## Decision

The upload scripts reject any trace file that contains a record larger than 900 KiB (921,600 bytes of compact JSON), and upload nothing from that file. This matches the replay exporter's batch maximum, so no uploaded record forces an export request above 1 MB. This record changes the record limit in [ADR 0004](0004-demo-uploader-with-user-delegation-sas.md), which was 1 MiB; the rest of ADR 0004 stands.

## Context

ADR 0004 checks every record against 1 MiB, the receiver's default `max_log_size`. [ADR 0007](0007-persist-the-replay-export-queue.md) later set the replay exporter's batch maximum to 900 KiB, on the deliberate assumption that requests to Azure Monitor should stay below 1 MB. The exporter cannot split a single span, so a record between 900 KiB and 1 MiB would pass the upload check and still produce a request above the batch maximum.

The receiver itself accepts records up to 16 MiB (`max_log_size` in `otel-collector-config/collector.aca.yaml`), so the upload check is the only place where the 900 KiB limit can be enforced before a record reaches the share.

## Decision details

Both scripts apply the same `jq` filter to every non-blank line before staging the file:

- The line must parse as a JSON object.
- `tojson | utf8bytelength`, the size of the record re-serialized as compact JSON in UTF-8, must not exceed 921,600 bytes. A larger record fails with "record exceeds the 900 KiB export batch maximum".

The check applies to the re-serialized form that is uploaded, not to the original line, so whitespace in the source file does not count.

## Consequences

- No uploaded record can by itself make the replay collector send a request above 1 MB.
- Files with records between 900 KiB and 1 MiB, which ADR 0004 accepted, are now rejected as a whole. The operator has to split or shrink those records at the source.
- The scripts are stricter than the deployed receiver by a wider margin: 900 KiB against its 16 MiB `max_log_size`.
- The upload limit and the exporter's `max_size` must change together. Nothing enforces that; both point to ADR 0007 in comments.
- Records that reach the share by other means, such as the Blob Storage SFTP extension in the [adapting and extending guide](../adapting-extending.md), are not checked and can still exceed the batch maximum.
- The Bash tests cover the boundary: a record of exactly 921,600 bytes uploads, one byte more is rejected. The PowerShell variants of these tests run only where `pwsh` or a PowerShell test image is available.

## Alternatives considered

Keeping the 1 MiB limit leaves a gap between 900 KiB and 1 MiB in which an uploaded record exceeds the batch maximum. It was rejected because it undermines the 1 MB assumption in ADR 0007.

Raising the exporter's batch maximum back to 1 MiB would remove the mismatch from the other side, but gives up the headroom below 1 MB that ADR 0007 chose.

Lowering the receiver's `max_log_size` to 900 KiB would also reject large records in the collector. It was not evaluated for this decision. The receiver acknowledges records it cannot process (ADR 0007), so a record rejected there would be lost rather than kept at the site.

## Evidence

- `upload-traces.sh:52-60`, `upload-traces.ps1:44-52`: the record filter and its 921,600-byte limit.
- `tests/test_upload_traces.py:147-159`: rejection one byte above the limit and acceptance at the limit.
- `otel-collector-config/collector.aca.yaml:8, 56-58`: the receiver's 16 MiB `max_log_size` and the exporter's 900 KiB `max_size`.
- ADR 0004, Decision details step 2 and Consequences: the 1 MiB limit this record replaces.
- ADR 0007, Consequences: the deliberate 1 MB assumption and the unsplittable single span.
