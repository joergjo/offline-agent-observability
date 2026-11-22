using Microsoft.Extensions.AI;
using OllamaSharp.Models;
using OllamaSharp.Models.Chat;

namespace DemoAgent;

/// <summary>Configures the local Ollama model independently of the maintenance scenario.</summary>
public static class OllamaModel
{
    /// <summary>The same model used by the Go sample.</summary>
    public const string Name = "gemma4:26b";

    /// <summary>Creates provider options that disable thinking and bound the context size.</summary>
    /// <returns>Fresh options for an Ollama-backed agent.</returns>
    public static ChatOptions CreateChatOptions() => new()
    {
        Temperature = 0,
        RawRepresentationFactory = _ => new ChatRequest
        {
            Think = false,
            Options = new RequestOptions { NumCtx = 4096 }
        }
    };
}
