using System.Diagnostics;
using System.Diagnostics.Tracing;
using OpenTelemetry;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

namespace DemoAgent;

public static class DemoTelemetry
{
    public const string SourceName = "DemoAgent";

    public const string ServiceName = "example.demoagent";

    public const string ServiceVersion = "1.0.0";

    public static readonly ActivitySource Source = new(SourceName);

    public static void RecordFailure(Activity? activity, Exception exception)
    {
        activity?.SetStatus(ActivityStatusCode.Error);
        activity?.SetTag("error.type", exception.GetType().FullName);
    }
}

internal sealed class ExporterDiagnostics : EventListener
{
    protected override void OnEventSourceCreated(EventSource eventSource)
    {
        if (eventSource.Name == "OpenTelemetry-Exporter-OpenTelemetryProtocol")
        {
            EnableEvents(eventSource, EventLevel.Warning);
        }
    }

    protected override void OnEventWritten(EventWrittenEventArgs eventData) =>
        Console.Error.WriteLine(
            $"OTLP exporter {eventData.Level}: {eventData.EventName}. Check the collector endpoint, protocol and authentication.");
}
