using System.ComponentModel;
using System.Diagnostics;
using System.Text.Json;
using Microsoft.Extensions.AI;

namespace DemoAgent;

public sealed class DemoTools(bool healthy = false, bool captureContent = false)
{
    public const string ExpiredSnapshot = "snapshot-previous-shift";
    private readonly string _currentSnapshot = $"snapshot-{Guid.NewGuid():N}";
    private int _calls;

    public bool Healthy { get; } = healthy;
    public bool CaptureContent { get; } = captureContent;
    public string Variant => Healthy ? "healthy" : "flawed";
    public int Calls => Volatile.Read(ref _calls);
    public int ExpiredSnapshotAttempts { get; private set; }
    public int SnapshotRefreshes { get; private set; }
    public int ArchiveRecords { get; private set; }
    public int RelevantArchiveRecords { get; private set; }
    public bool SensorSummaryRead { get; private set; }

    public IList<AITool> CreateFunctions() =>
    [
        AIFunctionFactory.Create(GetCurrentSnapshot, name: "get_current_snapshot"),
        AIFunctionFactory.Create(ReadMaintenanceHistory, name: "read_maintenance_history"),
        AIFunctionFactory.Create(ReadSensorSummary, name: "read_sensor_summary")
    ];

    [Description("Obtain the current local maintenance-archive snapshot ID. Use this to recover from snapshot_expired.")]
    public string GetCurrentSnapshot(CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        using var activity = StartTool("get_current_snapshot", new { });
        SnapshotRefreshes++;
        return RecordResult(activity, new { status = "ok", snapshotId = _currentSnapshot }, 1);
    }

    [Description("Read synthetic maintenance records using a current snapshot. An expired ID cannot succeed on retry; obtain a current ID first.")]
    public string ReadMaintenanceHistory(
        [Description("Snapshot ID from the cached context or get_current_snapshot.")] string snapshotId,
        [Description("The requested fictional equipment identifier: PUMP-07.")] string assetId,
        [Description("Number of completed shifts requested; this fixture supports only 1 (the last shift).")] int shiftCount,
        CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ValidateScope(assetId, shiftCount);
        if (snapshotId != ExpiredSnapshot && snapshotId != _currentSnapshot)
        {
            throw new ArgumentException("Unknown synthetic snapshot. Obtain its ID using get_current_snapshot.", nameof(snapshotId));
        }
        using var activity = StartTool("read_maintenance_history", new { snapshotId, assetId, shiftCount });
        if (snapshotId == ExpiredSnapshot)
        {
            ExpiredSnapshotAttempts++;
            activity?.SetTag("demo.tool.outcome", "snapshot_expired");
            activity?.SetTag("demo.tool.retryable", false);
            return RecordResult(activity, new
            {
                status = "snapshot_expired",
                snapshotId,
                retryable = false,
                recovery = "Call get_current_snapshot, then read with the returned ID. Retrying this ID cannot succeed."
            }, 0);
        }

        // Deliberate adapter bug: discard the requested filters when building the local archive query.
        var queryAssets = Healthy ? new[] { assetId } : ["PUMP-07", "PUMP-08", "PUMP-09"];
        var queryShifts = Healthy ? shiftCount : 7;
        var records = queryAssets.SelectMany(asset => Enumerable.Range(1, queryShifts).Select(shift => new
        {
            assetId = asset,
            shift,
            observation = asset == "PUMP-07" && shift == 1
                ? "Lubricant follow-up pending; no technician inspection recorded."
                : "Routine fictional archive entry; unrelated to the requested asset/shift."
        })).ToArray();
        ArchiveRecords = records.Length;
        RelevantArchiveRecords = records.Count(record => record.assetId == assetId && record.shift <= shiftCount);
        activity?.SetTag("demo.archive.query_assets", string.Join(",", queryAssets));
        activity?.SetTag("demo.archive.query_shifts", queryShifts);
        activity?.SetTag("demo.archive.relevant_records", RelevantArchiveRecords);
        return RecordResult(activity, new
        {
            status = "ok",
            snapshotId,
            requestedScope = new { assetId, shiftCount },
            returnedScope = new { assetIds = queryAssets, shiftCount = queryShifts },
            records
        }, records.Length);
    }

    [Description("Read a compact synthetic sensor summary for the requested asset and completed shifts.")]
    public string ReadSensorSummary(
        [Description("The requested fictional equipment identifier: PUMP-07.")] string assetId,
        [Description("Number of completed shifts requested; this fixture supports only 1 (the last shift).")] int shiftCount,
        CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        ValidateScope(assetId, shiftCount);
        using var activity = StartTool("read_sensor_summary", new { assetId, shiftCount });
        SensorSummaryRead = true;
        return RecordResult(activity, new
        {
            status = "ok",
            assetId,
            shiftCount,
            vibrationChangeMmPerSecond = 0.7,
            bearingTemperatureChangeCelsius = 4,
            flowChangeLitresPerSecond = -4,
            evidenceGap = "No validated predictive model or current lubricant analysis.",
            disclaimer = "Fictional observations only; not operating limits, predictions or operational advice."
        }, 1);
    }

    private Activity? StartTool(string name, object arguments)
    {
        if (Interlocked.Increment(ref _calls) > 12)
        {
            throw new InvalidOperationException("The demo's 12-tool-call safety limit was exceeded.");
        }

        var activity = DemoTelemetry.Source.StartActivity($"local_tool.{name}");
        activity?.SetTag("demo.variant", Variant);
        activity?.SetTag("demo.tool.call_number", Calls);
        activity?.SetTag("gen_ai.tool.name", name);
        if (CaptureContent)
        {
            activity?.SetTag("gen_ai.tool.call.arguments", JsonSerializer.Serialize(arguments));
        }
        Console.WriteLine($"  Local tool: {name} (call {Calls})");
        return activity;
    }

    private string RecordResult(Activity? activity, object value, int records)
    {
        var result = JsonSerializer.Serialize(value);
        activity?.SetTag("demo.tool.result_characters", result.Length);
        activity?.SetTag("demo.tool.result_records", records);
        if (CaptureContent)
        {
            activity?.SetTag("gen_ai.tool.call.result", result);
        }
        return result;
    }

    private static void ValidateScope(string assetId, int shiftCount)
    {
        if (assetId != "PUMP-07")
        {
            throw new ArgumentException("Only the synthetic target PUMP-07 is available.", nameof(assetId));
        }
        if (shiftCount != 1)
        {
            throw new ArgumentOutOfRangeException(nameof(shiftCount), "The synthetic task supports only the last completed shift (1).");
        }
    }
}
