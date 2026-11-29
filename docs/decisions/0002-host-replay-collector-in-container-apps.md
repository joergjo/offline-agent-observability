# ADR 0002: Host the replay collector as a single-replica Azure Container Apps app

- Status: Accepted
- Recorded: 2026-11-28, against commit `ebb9344`

## Decision

The collector that replays trace files in Azure runs as an always-on Azure Container Apps app with exactly one replica.

## Context

The `otlp_json_file` receiver (ADR 0001) is a long-running component: it polls its directory every 10 seconds and keeps its read position between polls. The collector itself runs continuously, like a Windows service or a UNIX daemon. The host must mount the file share (ADR 0003), give the collector an identity that can publish to Azure Monitor, and need no servers or clusters to manage.

Container Apps meets these needs as a managed service for containers, and they have the ability to mount Azure Files.

## Decision details

`infra/modules/collector.bicep` defines the app:

- The Consumption workload profile, 0.25 vCPU and 0.5 GiB of memory.
- `minReplicas: 1` and `maxReplicas: 1`, with `activeRevisionsMode: Single`.
- No ingress. The collector only reads files and sends traces out.
- A system-assigned managed identity. The deployment scripts grant it Monitoring Metrics Publisher on the data collection rule, and the `azure_auth` extension uses it to authenticate the OTLP/HTTP exporter.
- The collector image pinned by digest, and its configuration loaded from `otel-collector-config/collector.aca.yaml` into an environment variable at deployment time.
- An environment in a custom virtual network, so the file share mounts use a private endpoint. The [setup guide](../user-guide.md) owns the network layout.

## Consequences

- There is no VM, cluster or operating system to patch.
- The replica runs and is billed while no files arrive.
- One replica sets the replay throughput limit. That limit has not been measured.
- A single replica keeps one reader per file and one owner of the checkpoint store. Scaling out would let several replicas read the same files and send duplicate traces.
- Scaling out can be achieved by deploying another collector and file share. 
- Changing the configuration needs a redeployment, because the configuration is part of the app definition.

## Alternatives considered

Container Apps jobs fit the batch shape of store and forward, but were rejected because the collector and its receivers are built to run continuously. A job would also need an external rule for when to stop the collector.

Azure Kubernetes Service can mount Blob Storage through its CSI driver (ADR 0003) but adds a cluster to operate. It remains an option for teams that already run AKS.

Azure Container Instances can mount Azure Files, use a managed identity and join a virtual network, so it can run the collector. It was rejected because a single container in a container group allocates 1 full vCore and 1 GB RAM. With Azure Container Apps, the collector can run on 0.25 vCPU and 0.5 GiB RAM, which is more cost-effective for a single replica.

Azure App Service for containers was rejected because it is built for HTTP applications. The platform waits up to 230 seconds by default for the container to become ready, and readiness means answering HTTP on one exposed port ([Configure a custom container for Azure App Service](https://learn.microsoft.com/azure/app-service/configure-custom-container), checked 2026-11-28). The replay collector has no ingress; it would need its `health_check` extension enabled and exposed only to satisfy that check. App Service bills per App Service plan rather than per container.

## Evidence

- `infra/modules/collector.bicep:84-149`: app definition, scale rule, identity, mounts.
- `infra/modules/network.bicep`: virtual network and Azure Files private endpoint.
- `deploy.sh`: role assignment on the data collection rule.
- `otel-collector-config/collector.aca.yaml:19-31`: `azure_auth` and the OTLP/HTTP exporter.
