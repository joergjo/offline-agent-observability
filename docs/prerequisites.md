# Prerequisites

## Hardware

To try out the solution accelerator end to end, you need either a Windows PC or a Mac. 
  
  - Windows: Windows 10 (22H2) or newer, 20 GB of free disk space for model downloads, and a graphics card with at least 24 GB of VRAM, such as an NVIDIA RTX 3090, 4090 or 5090, or a Radeon RX 7900 XTX.
  - Mac: Apple Silicon running macOS 27 with at least 32 GB of unified memory and 20 GB of free disk space for model downloads.

> [!NOTE] 
> The hardware requirements above target the default model, Google's `gemma4:26b`. We also provide sample trace files for each agent, so you can try the solution accelerator without running one of the sample agents. The sample trace files are located in the [`sample-traces`](../sample-traces) folder; [quickstart step 5c](quickstart.md#5c-or-use-the-sample-traces) shows how to use them.<br/>If your PC or Mac does not fulfill the prerequisites but has at least 16 GB of RAM, you can try a smaller model such as `gemma4:e4b`. Pull it with `ollama pull gemma4:e4b` and pass `--model gemma4:e4b` to the agent; see [model selection](sample-agents.md#model-selection) for commands and limitations. Ollama can run models on CPU only, but performance may suffer significantly.

## Software

- [Git](https://git-scm.com/downloads) to clone the repository.
- The [Azure CLI](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli?view=azure-cli-latest) installed and logged in to your Azure subscription. The deployment scripts compile the Bicep templates with the Azure CLI's built-in [Bicep](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/install#azure-cli) support, which the CLI installs on first use.
- [jq](https://jqlang.org/download/) 1.8.2 or later, which the Bash deployment/SAS scripts and both upload scripts use to process JSON.
- [Ollama](https://ollama.com/download) to run the selected model locally for the sample agents.
- The [uv](https://docs.astral.sh/uv/getting-started/installation/) Python package and project manager to run Python-based tools and sample agents.
- [Docker Desktop](https://docs.docker.com/desktop/) to run the local OpenTelemetry collector.
- A shell to run the scripts in the repository root:
  - On Windows, [PowerShell 7.4 or later](https://learn.microsoft.com/en-us/powershell/scripting/install/installing-powershell-on-windows).
  - On macOS, Bash, which ships out of the box. The upload script also uses `shasum`, which ships with macOS.

> [!NOTE]
> We have tested the solution accelerator with Docker Desktop only. The following alternatives provide the `docker` CLI and `docker compose`, so they should also work, but we haven't tested them all:
>
> - [Rancher Desktop](https://rancherdesktop.io/) on Windows and macOS. Select the `dockerd (moby)` container engine.
> - [Podman Desktop](https://podman-desktop.io/) on Windows and macOS. Enable Docker compatibility. On older Podman versions, the `:z` volume options in the Compose files can fail on macOS and Windows.
> - [OrbStack](https://orbstack.dev/) on macOS. Commercial use requires a paid license.
> - [Colima](https://github.com/abiosoft/colima) on macOS, with the Docker CLI and Compose plugin installed separately.
> - [Docker Engine](https://docs.docker.com/engine/install/) inside a WSL 2 distribution on Windows. Run the Compose commands from within WSL.

The following software components are only required if you want to run sample agents that are built with the corresponding programming languages:

- [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0) for .NET-based agents.
- [Go 1.27](https://go.dev/dl/) for Go-based agents.
