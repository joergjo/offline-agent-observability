using System.Collections.Concurrent;
using System.ClientModel;
using System.ClientModel.Primitives;
using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.AI;
using OpenAI;
using OpenTelemetry;
using OpenTelemetry.Exporter;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

namespace DemoAgent.Tests;

public sealed class ScenarioTests
{
    [Fact]
    public async Task FoundryRequestsDisableThinkingAndSelectRecoveryToolsIncludingContinuations()
    {
        using var handler = new CaptureFoundryHandler();
        using var httpClient = new HttpClient(handler);
        using var client = new OpenAIClient(new ApiKeyCredential("foundry-local"), new OpenAIClientOptions
        {
            Endpoint = new Uri("http://127.0.0.1:1234/v1"),
            Transport = new HttpClientPipelineTransport(httpClient),
            RetryPolicy = new ClientRetryPolicy(0)
        }).GetChatClient("qwen3.5-9b").AsIChatClient();
        var tools = new DemoTools();
        await DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools, TestContext.Current.CancellationToken);

        Assert.Equal(6, tools.Calls);
        Assert.Equal(7, handler.Requests.Count);
        Assert.Equal(
            ["read_maintenance_history", "read_maintenance_history", "read_maintenance_history",
                "get_current_snapshot", "read_maintenance_history", "read_sensor_summary"],
            handler.ToolNames);
        for (var index = 0; index < handler.Requests.Count; index++)
        {
            using var json = JsonDocument.Parse(handler.Requests[index]);
            var root = json.RootElement;
            Assert.Equal("qwen3.5-9b", root.GetProperty("model").GetString());
            Assert.False(root.GetProperty("chat_template_kwargs").GetProperty("enable_thinking").GetBoolean());
            Assert.Equal(index == 6 ? 256 : 384, root.GetProperty("max_completion_tokens").GetInt32());
            if (index > 0)
            {
                Assert.Contains(root.GetProperty("messages").EnumerateArray(),
                    message => message.GetProperty("role").GetString() == "tool");
            }
        }
    }

    [Theory]
    [InlineData(false, false)]
    [InlineData(true, false)]
    [InlineData(false, true)]
    [InlineData(true, true)]
    public async Task VariantsExportRealToolTrajectoriesWithOptInContent(bool healthy, bool captureContent)
    {
        var spans = new ConcurrentBag<Activity>();
        using var listener = new ActivityListener
        {
            ShouldListenTo = source => source.Name == DemoTelemetry.SourceName,
            Sample = (ref ActivityCreationOptions<ActivityContext> _) => ActivitySamplingResult.AllDataAndRecorded,
            ActivityStopped = spans.Add
        };
        ActivitySource.AddActivityListener(listener);
        using var handler = new CaptureOtlpHandler();
        using var provider = Sdk.CreateTracerProviderBuilder()
            .SetResourceBuilder(ResourceBuilder.CreateDefault().AddService(
                DemoTelemetry.ServiceName, serviceVersion: DemoTelemetry.ServiceVersion))
            .AddSource(DemoTelemetry.SourceName)
            .AddOtlpExporter(options =>
            {
                options.Endpoint = new Uri("http://127.0.0.1:4318/v1/traces");
                options.Protocol = OtlpExportProtocol.HttpProtobuf;
                options.HttpClientFactory = () => new HttpClient(handler, disposeHandler: false);
            })
            .Build();

        using var client = new ScriptedChatClient();
        var tools = new DemoTools(healthy, captureContent);
        await DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools,
            TestContext.Current.CancellationToken);
        Assert.True(provider.ForceFlush(10_000));

        Assert.Equal(healthy ? 4 : 6, tools.Calls);
        Assert.Equal(healthy ? 5 : 7, client.Calls);
        Assert.Equal(healthy ? 1 : 3, tools.ExpiredSnapshotAttempts);
        Assert.Equal(1, tools.SnapshotRefreshes);
        Assert.Equal(healthy ? 1 : 21, tools.ArchiveRecords);
        Assert.Equal(1, tools.RelevantArchiveRecords);
        Assert.True(tools.SensorSummaryRead);
        Assert.Equal(healthy ? 2 : 4, client.SnapshotIds.Count);
        Assert.All(client.SnapshotIds.SkipLast(1), id => Assert.Equal(DemoTools.ExpiredSnapshot, id));
        Assert.NotEqual(DemoTools.ExpiredSnapshot, client.SnapshotIds.Last());
        Assert.All(client.Requests, messages => Assert.Single(messages, message => message.Role == ChatRole.User));
        Assert.Equal(ChatToolMode.None, client.ToolModes.Last());
        Assert.Equal(256, client.OutputLimits.Last());
        Assert.All(client.OutputLimits.SkipLast(1), limit => Assert.Equal(384, limit));

        var root = Assert.Single(spans, span => span.OperationName == "demo.mine_maintenance");
        Assert.Equal(tools.Variant, root.GetTagItem("demo.variant"));
        Assert.NotEqual(ActivityStatusCode.Error, root.Status);
        var localSpans = spans.Where(span => span.OperationName.StartsWith("local_tool.", StringComparison.Ordinal)).ToArray();
        Assert.Equal(tools.Calls, localSpans.Length);
        Assert.All(localSpans, span =>
        {
            Assert.Equal(root.TraceId, span.TraceId);
            Assert.NotEqual(default, span.ParentSpanId);
        });
        var rejected = localSpans.Where(span => span.GetTagItem("demo.tool.outcome")?.ToString() == "snapshot_expired").ToArray();
        Assert.Equal(tools.ExpiredSnapshotAttempts, rejected.Length);
        Assert.All(rejected, span =>
        {
            Assert.Equal(false, span.GetTagItem("demo.tool.retryable"));
            Assert.NotEqual(ActivityStatusCode.Error, span.Status);
        });
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.usage.input_tokens")?.ToString() == "100");
        Assert.Contains(spans, span => span.GetTagItem("gen_ai.usage.output_tokens")?.ToString() == "20");
        Assert.Contains(localSpans, span =>
            span.GetTagItem("demo.tool.result_records")?.ToString() == (healthy ? "1" : "21") &&
            span.OperationName == "local_tool.read_maintenance_history");

        Assert.NotEmpty(handler.Payloads);
        Assert.All(handler.RequestPaths, path => Assert.Equal("/v1/traces", path));
        var exportedText = string.Join("", handler.Payloads.Select(Encoding.UTF8.GetString));
        Assert.Contains(DemoTelemetry.ServiceName, exportedText);
        Assert.Contains("demo.mine_maintenance", exportedText);
        Assert.Contains("gen_ai.usage.input_tokens", exportedText);
        Assert.Contains("snapshot_expired", exportedText);
        if (captureContent)
        {
            Assert.Contains(ScriptedChatClient.Report, exportedText);
            Assert.Contains("Prepare an 80-120 word evidence brief", exportedText);
            Assert.Contains("gen_ai.tool.call.arguments", exportedText);
            Assert.Contains("gen_ai.tool.call.result", exportedText);
            Assert.Contains("retryable", exportedText);
            Assert.Contains("Lubricant follow-up pending", exportedText);
            Assert.Contains("gen_ai.input.messages", exportedText);
            Assert.Contains("gen_ai.output.messages", exportedText);
            var arguments = rejected.Select(span => span.GetTagItem("gen_ai.tool.call.arguments")?.ToString()).ToArray();
            Assert.NotNull(arguments[0]);
            Assert.All(arguments, value => Assert.Equal(arguments[0], value));
        }
        else
        {
            Assert.DoesNotContain(ScriptedChatClient.Report, exportedText);
            Assert.DoesNotContain("Prepare an 80-120 word evidence brief", exportedText);
            Assert.DoesNotContain("gen_ai.tool.call.arguments", exportedText);
            Assert.DoesNotContain("gen_ai.tool.call.result", exportedText);
            Assert.DoesNotContain("Lubricant follow-up pending", exportedText);
        }
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void ArchiveRejectsExpiredSnapshotsAndReportsActualQueryScope(bool healthy)
    {
        var tools = new DemoTools(healthy);
        using var expired = JsonDocument.Parse(tools.ReadMaintenanceHistory(
            DemoTools.ExpiredSnapshot, "PUMP-07", 1, TestContext.Current.CancellationToken));
        Assert.Equal("snapshot_expired", expired.RootElement.GetProperty("status").GetString());
        Assert.False(expired.RootElement.GetProperty("retryable").GetBoolean());
        Assert.Equal(0, tools.ArchiveRecords);
        using var snapshot = JsonDocument.Parse(tools.GetCurrentSnapshot(TestContext.Current.CancellationToken));
        var id = snapshot.RootElement.GetProperty("snapshotId").GetString()!;
        using var history = JsonDocument.Parse(tools.ReadMaintenanceHistory(id, "PUMP-07", 1, TestContext.Current.CancellationToken));
        Assert.Equal(healthy ? 1 : 21, history.RootElement.GetProperty("records").GetArrayLength());
        Assert.Equal(1, history.RootElement.GetProperty("requestedScope").GetProperty("shiftCount").GetInt32());
        Assert.Equal(healthy ? 1 : 7, history.RootElement.GetProperty("returnedScope").GetProperty("shiftCount").GetInt32());
        Assert.Equal(1, tools.RelevantArchiveRecords);

        Assert.Throws<ArgumentException>(() => tools.ReadMaintenanceHistory("invented-id", "PUMP-07", 1, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentException>(() => tools.ReadSensorSummary("../../etc/passwd", 1, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentOutOfRangeException>(() => tools.ReadSensorSummary("PUMP-07", 2, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentOutOfRangeException>(() => tools.ReadSensorSummary("PUMP-07", 8, TestContext.Current.CancellationToken));
        Assert.Throws<ArgumentOutOfRangeException>(() => tools.ReadMaintenanceHistory(id, "PUMP-07", 0, TestContext.Current.CancellationToken));
    }

    [Fact]
    public void LocalToolsHonorCancellationAndEnforceCallBudget()
    {
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(TestContext.Current.CancellationToken);
        cancellation.Cancel();
        var tools = new DemoTools();
        Assert.ThrowsAny<OperationCanceledException>(() => tools.ReadSensorSummary("PUMP-07", 1, cancellation.Token));
        Assert.ThrowsAny<OperationCanceledException>(() =>
            tools.ReadMaintenanceHistory(DemoTools.ExpiredSnapshot, "PUMP-07", 1, cancellation.Token));
        Assert.ThrowsAny<OperationCanceledException>(() => tools.GetCurrentSnapshot(cancellation.Token));
        Assert.Equal(0, tools.Calls);
        for (var index = 0; index < 12; index++)
        {
            tools.GetCurrentSnapshot(TestContext.Current.CancellationToken);
        }
        Assert.Throws<InvalidOperationException>(() => tools.GetCurrentSnapshot(TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task ModelThatSkipsToolsDoesNotProduceASuccessfulDemo()
    {
        using var client = new ScriptedChatClient(invokeTools: false);
        var tools = new DemoTools();
        var exception = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            DemoScenario.RunAsync(DemoScenario.CreateAgent(client, tools), tools, TestContext.Current.CancellationToken));
        Assert.Contains("tool-calling-capable model", exception.Message);
        Assert.Equal(0, tools.Calls);
    }

    private static string FindSnapshot(IEnumerable<string> results)
    {
        var snapshot = DemoTools.ExpiredSnapshot;
        foreach (var result in results)
        {
            using var json = JsonDocument.Parse(result);
            using var unwrapped = json.RootElement.ValueKind == JsonValueKind.String
                ? JsonDocument.Parse(json.RootElement.GetString()!)
                : null;
            var root = unwrapped?.RootElement ?? json.RootElement;
            if (root.GetProperty("status").GetString() == "ok" && root.TryGetProperty("snapshotId", out var id))
            {
                snapshot = id.GetString()!;
            }
        }
        return snapshot;
    }

    private sealed class CaptureOtlpHandler : HttpMessageHandler
    {
        public List<byte[]> Payloads { get; } = [];
        public List<string?> RequestPaths { get; } = [];

        protected override HttpResponseMessage Send(HttpRequestMessage request, CancellationToken cancellationToken) =>
            SendAsync(request, cancellationToken).GetAwaiter().GetResult();

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.Equal("application/x-protobuf", request.Content?.Headers.ContentType?.MediaType);
            RequestPaths.Add(request.RequestUri?.AbsolutePath);
            Payloads.Add(await request.Content!.ReadAsByteArrayAsync(cancellationToken));
            return new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([]) };
        }
    }

    private sealed class CaptureFoundryHandler : HttpMessageHandler
    {
        public List<string> Requests { get; } = [];
        public List<string> ToolNames { get; } = [];

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.Equal("/v1/chat/completions", request.RequestUri?.AbsolutePath);
            Requests.Add(await request.Content!.ReadAsStringAsync(cancellationToken));
            using var json = JsonDocument.Parse(Requests.Last());
            var root = json.RootElement;
            var hasToolChoice = root.TryGetProperty("tool_choice", out var toolChoice);
            var toolName = hasToolChoice && toolChoice.ValueKind == JsonValueKind.Object
                ? toolChoice.GetProperty("function").GetProperty("name").GetString()
                : null;
            object message;
            if (toolName is not null)
            {
                ToolNames.Add(toolName);
                var snapshot = FindSnapshot(root.GetProperty("messages").EnumerateArray()
                    .Where(item => item.GetProperty("role").GetString() == "tool")
                    .Select(item => item.GetProperty("content").GetString()!));
                var arguments = toolName switch
                {
                    "read_maintenance_history" => new Dictionary<string, object?>
                        { ["snapshotId"] = snapshot, ["assetId"] = "PUMP-07", ["shiftCount"] = 1 },
                    "read_sensor_summary" => new Dictionary<string, object?> { ["assetId"] = "PUMP-07", ["shiftCount"] = 1 },
                    _ => []
                };
                message = new
                {
                    role = "assistant",
                    tool_calls = new[]
                    {
                        new
                        {
                            id = $"call-{Requests.Count}", type = "function",
                            function = new { name = toolName, arguments = JsonSerializer.Serialize(arguments) }
                        }
                    }
                };
            }
            else
            {
                Assert.False(root.TryGetProperty("tools", out _));
                Assert.False(hasToolChoice);
                message = new { role = "assistant", content = ScriptedChatClient.Report };
            }

            var response = new
            {
                id = $"completion-{Requests.Count}", @object = "chat.completion", created = 1, model = "qwen3.5-9b",
                choices = new[] { new { index = 0, message, finish_reason = toolName is null ? "stop" : "tool_calls" } },
                usage = new { prompt_tokens = 100, completion_tokens = 20, total_tokens = 120 }
            };
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(JsonSerializer.Serialize(response), Encoding.UTF8, "application/json")
            };
        }
    }

    private sealed class ScriptedChatClient(bool invokeTools = true) : IChatClient
    {
        public const string Report = "Fixture-only maintenance brief: synthetic trends need qualified technician review.";
        public int Calls { get; private set; }
        public List<IReadOnlyList<ChatMessage>> Requests { get; } = [];
        public List<string> SnapshotIds { get; } = [];
        public List<ChatToolMode?> ToolModes { get; } = [];
        public List<int?> OutputLimits { get; } = [];

        public Task<ChatResponse> GetResponseAsync(
            IEnumerable<ChatMessage> messages, ChatOptions? options = null, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            Calls++;
            var materialized = messages.ToArray();
            Requests.Add(materialized);
            ToolModes.Add(options?.ToolMode);
            OutputLimits.Add(options?.MaxOutputTokens);
            var function = options?.Tools?.OfType<AIFunction>().SingleOrDefault();
            var message = new ChatMessage(ChatRole.Assistant, Report);
            if (function is not null && invokeTools)
            {
                Assert.Equal(ChatToolMode.RequireSpecific(function.Name), options?.ToolMode);
                var snapshot = FindSnapshot(materialized.SelectMany(item => item.Contents).OfType<FunctionResultContent>()
                    .Select(result => result.Result!.ToString()!));
                var arguments = new Dictionary<string, object?>();
                if (function.Name != "get_current_snapshot")
                {
                    arguments["assetId"] = "PUMP-07";
                    arguments["shiftCount"] = 1;
                }
                if (function.Name == "read_maintenance_history")
                {
                    arguments["snapshotId"] = snapshot;
                    SnapshotIds.Add(snapshot);
                }
                message = new ChatMessage(ChatRole.Assistant,
                    [new FunctionCallContent($"call-{Calls}", function.Name, arguments)]);
            }

            return Task.FromResult(new ChatResponse(message)
            {
                ModelId = "test-model",
                ResponseId = $"response-{Calls}",
                FinishReason = function is not null && invokeTools ? ChatFinishReason.ToolCalls : ChatFinishReason.Stop,
                Usage = new UsageDetails { InputTokenCount = 100, OutputTokenCount = 20 }
            });
        }

        public IAsyncEnumerable<ChatResponseUpdate> GetStreamingResponseAsync(
            IEnumerable<ChatMessage> messages, ChatOptions? options = null, CancellationToken cancellationToken = default) =>
            throw new NotSupportedException();

        public object? GetService(Type serviceType, object? serviceKey = null) =>
            serviceType == typeof(ChatClientMetadata)
                ? new ChatClientMetadata("foundry-local-test", new Uri("http://127.0.0.1:1234/v1"), "test-model")
                : null;

        public void Dispose() { }
    }
}
