using System.Globalization;

namespace DemoAgent;

/// <summary>Command-line settings for the maintenance demo.</summary>
/// <param name="Healthy">Whether to run the healthy control.</param>
/// <param name="Runs">The number of sequential runs.</param>
/// <param name="Model">The local Ollama model name.</param>
public sealed record DemoOptions(bool Healthy, int Runs, string Model = OllamaModel.DefaultName)
{
    /// <summary>Parses the variant, positive run count, and model name.</summary>
    /// <param name="args">Command-line arguments.</param>
    /// <returns>The requested settings, defaulting to ten flawed runs.</returns>
    /// <exception cref="ArgumentException">An argument is unknown, repeated, or invalid.</exception>
    public static DemoOptions Parse(string[] args)
    {
        var healthy = false;
        var runs = 10;
        var seenRuns = false;
        var model = OllamaModel.DefaultName;
        var seenModel = false;
        for (var index = 0; index < args.Length; index++)
        {
            switch (args[index])
            {
                case "--healthy" when !healthy:
                    healthy = true;
                    break;
                case "--runs" when !seenRuns:
                    if (++index >= args.Length ||
                        !int.TryParse(args[index], NumberStyles.None, CultureInfo.InvariantCulture, out runs) || runs < 1)
                    {
                        throw new ArgumentException("--runs requires a positive integer.");
                    }
                    seenRuns = true;
                    break;
                case "--model" when !seenModel:
                    if (++index >= args.Length || string.IsNullOrEmpty(args[index]))
                    {
                        throw new ArgumentException("--model requires a non-empty name.");
                    }
                    model = args[index];
                    seenModel = true;
                    break;
                default:
                    throw new ArgumentException($"Unknown or repeated argument '{args[index]}'.");
            }
        }
        return new DemoOptions(healthy, runs, model);
    }
}
