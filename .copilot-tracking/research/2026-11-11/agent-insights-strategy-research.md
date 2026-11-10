# Task Research: A detectable problematic agent for Foundry Insights

| Field | Value |
|---|---|
| Date | 2026-11-11, user's current datetime |
| Researcher | Copilot, rpi-research |
| Output mode | convergence |

## Executive Summary

Recommend a bounded **failed-recovery / no-progress loop**, paired with a healthy control, rather than a larger version of today's intentionally verbose but successful workflow.

The proposed fictional mining task uses an expired maintenance snapshot. A tool rejects that snapshot and exposes a valid recovery path. The defective agent's recovery policy retries the unchanged request; the healthy policy refreshes the snapshot and completes the same read-only evidence brief. This creates a semantic, measurable failure: repeated work without new evidence, avoidable tool/model activity, and possibly an incomplete deliverable.

Research is complete for strategy selection, not for explaining the actual cloud scan or proving a future Insight. Current code suppresses message/tool content, explicitly requires much of its inefficient work, and prevents repeated collection. Official Insights documentation says missing evidence and insufficient repeated traffic can produce no findings. The actual analyzed payload, judge settings and analysis history were not inspected.

Keep .NET, Microsoft Agent Framework, Foundry Local and Qwen. No application, test, collector or model assets were modified.

## What You May Not Know

Insights is not limited to crashes: its documented categories include latency, cost/tokens, tool failures, context and output quality. Its judge needs representative repeated traces; missing content limits diagnosis. A clean scan is not certification.

The Insights judge is separate from DemoAgent's local model. Current documentation requires GPT-5 or a newer GPT judge and recommends larger variants for insight quality; switching Qwen is not a prerequisite.

Seeing spans in the portal does not prove that the analysis identity can read their semantic content. Content can be stored in AppGenAIContent and may require separate protected-table access. Merely adding more custom demo.flaw labels is not equivalent to capturing the request/result evidence.

## Findings

### F6: Current traces suppress semantic evidence

Both chat and agent instrumentation explicitly disable sensitive-data capture. This protects real data but also withholds synthetic requests, responses, tool arguments and results needed to explain redundant or ineffective tool calls. Counts/timings remain visible. Missing content is a plausible contributor, not a proven explanation of the user's scan. Questions Q4/Q5; evidence-backed source finding C6 and W11; actual cloud payload and permissions remain unverified.

### F7: Much of the apparent bad behavior is required by the task

The prompt explicitly requires three stages, duplicate reports and repeated reads. The archive's two failures occur inside a tool that eventually succeeds; the agent sees a successful tool result. A judge can reasonably see compliant execution rather than a failure to accomplish the task. This interpretation is an inference from C7/C8, not a claim about the proprietary judge.

Questions Q5/Q6. Evidence state: evidence-backed code behavior; the judge interpretation is a partially supported explanation. Source C7/C8. The completion guard also removes an obvious repeated-tool trajectory, which was necessary to make the prior demo run.

### F8: A bounded failed-recovery scenario is a better candidate than more artificial slowness

Proposed user goal: "Summarize the available fictional PUMP-07 evidence using a current archive snapshot. State missing evidence explicitly; do not make operational decisions."

Provide a small read-only tool set: acquire current snapshot, read maintenance evidence using snapshot ID, and calculate condition indicators if needed. The synthetic dependency deterministically rejects an expired snapshot with a sanitized SnapshotExpired result, explaining that retrying that ID cannot help and that acquiring a current snapshot is the recovery action.

The deliberate agent-level defect is an indiscriminate retry policy at the tool-dispatch/recovery boundary that resubmits the same rejected request instead of reacquiring a snapshot. Use a hard cap, for example three total failed attempts, followed by an explicit incomplete outcome. Keep this policy out of a prompt that claims the user wants repeated work. Do not rely on Qwen randomly becoming incompetent. The fixture injects the dependency condition; the bug is failure to use an available recovery path, not the fact that a dependency can fail.

The healthy control receives the identical expired snapshot and the identical tools but refreshes once and finishes. A separate unavailable-archive control should abstain correctly: honest incomplete output when no recovery exists is not itself an agent bug.

Expected observable trajectory, illustrative only:

| Variant | Trace evidence | Outcome |
|---|---|---|
| Healthy | Read rejected; acquire current snapshot; read succeeds | Grounded brief with current evidence |
| Defective | Read rejected; same tool/asset/snapshot retried without progress, up to three total failed attempts | Bounded incomplete brief or explicit failure |
| No-recovery control | Read unavailable; no valid alternative; no pointless retry | Honest statement of missing evidence |

Each recorded tool/model operation must actually execute through the framework. If retries occur inside one C# tool, label them as dependency retries rather than inventing additional agent tool calls. Do not synthesize token counts or errors. A business-negative result is not automatically an exception: Tool Call Success may pass even while Task Completion fails. Use error spans only for genuine execution failures; capture semantic outcomes separately.

Questions Q6. Evidence state: proposed, evidence-supported strategy, not an experimentally verified implementation. Evidence W11/W12/W15 plus C7/C8. Insights documents the relevant categories and evaluators document the tool/result and completion semantics, but neither guarantees detection of this particular future fixture.

### F9: Make the evidence complete and the outcome independently testable

For a synthetic-only diagnostic mode, explicitly opt in to content capture and inspect one ingested trace for user request, tool definitions, arguments, error/result, final answer, real token usage and parent-child linkage. Keep content disabled by default for real data. The existing exclusion test must remain valid in default mode; a future opt-in test must separately verify allowed synthetic content. No environment variable should be assumed to override today's hardcoded false values.

Preserve service.name=example.demoagent, stable agent identity and distinct defective/healthy version or variant attribution. Verify that Foundry actually groups the relevant spans into the selected agent and that the scan analyzes those traces. Configure priorities for Tool call failures, Reliability errors, Latency, Cost & tokens and Context & memory as appropriate, with instructions grounded in the task contract: "Identify retries of unchanged tool arguments after an explicit nonretryable result, repeated calls that add no evidence, and missing requested archive evidence when a working recovery tool is available." Instructions are guidance, not a guaranteed rule engine.

Generate repeated representative runs and healthy controls. Official guidance supplies no guaranteed minimum run count or token/latency threshold; do not invent one. Inspect generation history for traces analyzed, UTC window, selected version and filters before interpreting zero findings.

Measure duplicate-call signatures (tool + normalized arguments + data version), progress/new-record counts, actual model/tool calls, elapsed time, task completion and real token usage. Separate cold model load from steady-state agent execution. Preserve compact context; do not revive the 18 GB timeout problem.

Pair Insights discovery with explicit tests or trace evaluation. Tool Selection, Tool Output Utilization and Task Completion target this scenario; Task Navigation Efficiency can compare actual and expected actions. W15 shows actions/expected_actions and exact/in-order/any-order matching. Ground-truth path comparison is not a substitute for checking arguments, data versions or final evidence.

Questions Q4-Q6. Evidence state: evidence-backed product and instrumentation requirements; proposed acceptance checks. Evidence W11-W15, C6/C9/C10. These checks show the defect even if a probabilistic Insights scan remains silent. Evaluator availability and model/region requirements must be verified before an eventual cloud run. Built-in evaluators are not asserted to be Insights internals.

## Recommendation and Alternatives

Recommendation: one task, one small tool set, bounded failed-recovery behavior, complete synthetic telemetry and healthy controls. Use the existing performance flaws as secondary observations, not the primary detection mechanism.

| Option | Benefits | Costs and risks | Evidence | Disposition |
|---|---|---|---|---|
| Failed recovery with unchanged arguments plus healthy control | Clear agent-level defect and measurable progress failure; small context | Requires a new synthetic dependency fixture and explicit defective policy; cloud detection unproven | C7/C8, W11/W12 | Recommended |
| Keep current workflow, enable synthetic content and focus Insights priorities | Smallest conceptual change; may expose prompt/tool waste already present | Most repeated work remains mandated and succeeds; no guaranteed finding | C6/C7, W11/W13 | Viable preliminary diagnostic, not preferred primary demo |
| Paired inefficient/optimized versions and deterministic performance/path evaluation | Reliable explanation of time/call/token differences independent of discovery | Requires an explicit baseline; cloud judge still probabilistic; local model cost is not Azure inference billing | W12/W15 | Recommended complement |
| Increase delays, output size or context; switch to a weaker model | Makes spans larger | Can reproduce timeouts and memory pressure, and still does not establish unnecessary behavior | C7/C8, earlier M3 research | Rejected as the main strategy |
| Multiple agents or complex delegation loops | More visible orchestration | Extra complexity and memory use with no evidence it improves discoverability | No supporting evidence for this need | Deferred |

What could change the result: actual scan evidence showing content was complete and the judge already analyzed repeated genuinely unsuccessful tool trajectories; that would prioritize run settings, grouping or a product issue instead of redesigning the agent.

## Scope and Questions

Goal: find an evidence-supported strategy for a deliberately flawed agent that generates useful observability analysis, retaining .NET, Microsoft Agent Framework, Foundry Local, read-only synthetic mining data and no intentional security defects.
Audience: demo author. Output: recommendation, not implementation.
In scope: current instrumentation, actual workflow, official Foundry Insights behavior, tool evaluators, performance alternatives.
Out of scope: source edits, live cloud mutations, model downloads, creating/running cloud evaluations, implementing deferred offline collector support.

| ID | Question | Source | Status |
|---|---|---|---|
| Q4 | What issues does Insights actually analyze, and what telemetry does it need? | User report | Answered for documented contract; actual scan unverified |
| Q5 | Which current deliberate flaws are visible and distinguishable from instructed behavior? | Current code | Answered from code; judge interpretation remains inference |
| Q6 | What alternative scenario offers a bounded, observable agent failure? | Inferred demo goal | Answered with proposed failed-recovery strategy, not runtime-certified |

## Decisions and Feedback

| Group | Decision | Status | Owner | Rationale |
|---|---|---|---|---|
| D3 | Research only; preserve framework/runtime and non-security boundary | Confirmed | User request and prior constraints | No implementation requested |
| D4 | Prefer bounded failed recovery plus healthy controls | Recommendation | User retains implementation choice | Supported by W11/W12 and current evidence gaps; no automatic source changes |
| D5 | Synthetic content capture is opt-in only | Proposed implementation boundary | User | Requires approval when implementation is requested; no real data or secrets permitted |
| D6 | Do not require Insights to be a deterministic test gate | Evidence-backed constraint | Product contract | W11 explicitly allows missed issues; independent checks preserve demo validity |

No unresolved decision blocks this research recommendation. No question is asked merely to acknowledge the findings. Approval of telemetry mode or implementation is deferred to an actual implementation request.

## Risks and Open Questions

| Priority | Risk/question | Smallest evidence or action | Owner |
|---|---|---|---|
| High | Actual scan may have analyzed wrong/too few/incomplete traces | Generation-history record, selected agent/version, UTC window, trace IDs and content access; no credentials required | Demo owner |
| High | New fixture could show only a dependency failure rather than an agent defect | Same fault and valid recovery path in healthy and broken controls; prove recovery-policy difference | Future implementation |
| High | Content mode could leak future real inputs | Explicit synthetic-only opt-in, default exclusion, retention/access controls | Future implementation |
| Medium | Qwen may choose a sensible recovery and never exhibit the proposed bug | Put deliberate flaw in bounded recovery policy, inspect real trajectory, reject fake spans | Future implementation |
| Medium | Insights can still generate no finding | Preserve deterministic no-progress and completion checks; report zero findings honestly | Demo owner |
| Medium | Service resource version may not equal agent version used by Insights | Inspect actual ingested agent identity/version and grouping, not only local tags | Demo owner |
| Low | Cloud judges/evaluations have cost and preview limitations | Confirm supported judge/deployment/settings before any cloud action | Demo owner |

No live project endpoint was supplied. No cloud traces, user content or monitoring configuration were retrieved. Root cause of the reported scan remains unresolved, but it does not prevent recommending a better experiment.

## Planning Readiness and Next Step

| Field | Record |
|---|---|
| Execution status | Complete for strategy; actual Insights root cause and future detection not verified |
| Research disposition | executed |
| Decision participation | user-owned, standalone research |
| Planning Readiness | Ready for a bounded prototype plan; C6-C10 and W11-W15 establish strategy and limits |
| Research depth and helpers | Wider, Deeper, Contrarian completed directly, no helpers |
| Blockers | No blocker for planning; cloud access/settings needed only for later detection validation |
| Output mode and planning support | convergence; supports planning without claiming runtime success |
| Continuation owner | user |
| Required gates | No source change, content opt-in, cloud execution or policy change authorized |
| Next action | /rpi-plan if the user chooses implementation planning |
| Primary evidence file | .copilot-tracking/research/2026-11-11/agent-insights-strategy-research.md; default repository root, date from user |

## Research Record

### Method and Boundaries

Balanced posture, default. No helpers; investigate directly. Root: repository .copilot-tracking; primary file: .copilot-tracking/research/2026-11-11/agent-insights-strategy-research.md. Date from user. This new document continues Q4, F6, C6, W11 and D3 after the earlier macbook-local-models research (Q1-Q3, F1-F5, C1-C5, W1-W10, D1-D2).
Prior knowledge: synthetic delays and intentionally instructed repeated work are not necessarily recognizable as defects; this is a hypothesis pending source verification.
Completion requires official product scope, current code evidence, counter-evidence and a bounded alternative. No caller deadline.

### Extensions and Participation

rpi-research selected for research-only writes and evidence contract. Code-review not selected: not reviewing a diff. OpenTelemetry skill's general vendor guidance skipped in this cycle: first-party C# and Foundry contracts W11-W14 directly answer content-capture questions without a Grafana deployment. Foundry tool discovery selected for read-only schema; live retrieval cannot occur without an explicit project endpoint. No repository instruction files discovered. No intake question required: goal is sufficiently clear; service access is not needed for a strategy recommendation.

### Research Cycle Log

Cycle 1, balanced, no helpers.

Wider completed: official documentation W11 establishes categories, representative successful/failed repeated traffic, GPT-5-or-newer judge, custom priorities and instructions, and trace-content limitations. Current code C6-C8 establishes content exclusion, mandated repeated work, guarded collection and successful tool-level recovery.
Reflection: reject the assumption that Insights cannot analyze performance. Prioritize a genuinely unsuccessful agent trajectory plus content readiness, rather than adding sleep/context. Need evaluator contracts and telemetry details before recommending.

Deeper completed: W12 documents Tool Selection, Tool Output Utilization, Tool Call Success, Task Completion and Task Navigation Efficiency (the last requires ground-truth tool sequences). W13 documents .NET opt-in content capture; W14 documents AppGenAIContent and protected-content permissions. Distinguish built-in evaluators from Insights discovery: they are different services and no evidence says Insights invokes these exact evaluators.
Reflection: prioritize a no-progress retrieval/retry trajectory with a clear successful alternative and synthetic-only semantic traces. Do not promise that merely enabling content will produce an Insight. Do not implement an infinite loop or grow context to provoke analysis.
Contrarian completed: W11's "No Insights were generated" and limitations explicitly permit no findings despite issues; it calls for repeated healthy/problematic traffic, proper identity, spans and filters. W12/W15 provide explicit path/process evaluation as an alternative to automatic discovery. W13 warns that enabling content on both instrumentation layers duplicates context. A missing archive alone is not faulty agent behavior, and a business-negative tool result need not be a technical error.
Reflection: reject guaranteed-detection claims and pure dependency-outage demos. Keep the deliberate bug at the recovery decision/policy boundary; pair with successful recovery and correct-abstention controls. Do not add a new runtime or cloud model for the target agent.

Synthesis: accept F6-F9, recommend failed recovery with independent checks; defer exact cloud diagnosis; reject more sleeps/context and multi-agent complexity as primary strategies. Another cycle is not needed for this bounded recommendation: remaining uncertainties require actual trace/run access or a prototype, not another documentation search. Re-enter if representative complete traces contradict the proposed evidence gap.

### Evidence Log

| ID | Source | Evidence |
|---|---|---|
| C6 | src/DemoAgent/DemoScenario.cs:24-53 | Both instrumentation layers set EnableSensitiveData=false; fixed agent ID |
| C7 | src/DemoAgent/DemoScenario.cs:66-86,118-149,160-192 | Completion guard; separate stage sessions; repeated reads and report duplication explicitly required |
| C8 | src/DemoAgent/DemoTools.cs:44-74,138-154 | Archive retries resolve inside tool; only internal child spans have synthetic errors; exported custom tags are counts and labels |
| C9 | tests/DemoAgent.Tests/ScenarioTests.cs `ScenarioInvokesLocalToolsAndExportsNestedOtlpSpansWithoutContent` | Capture transport explicitly asserts report, repeated prompt and manual content are absent; counts/token assertions are scripted-test evidence, not actual cloud-run evidence |
| C10 | src/DemoAgent/Program.cs `OpenTelemetrySdk.Create`; src/DemoAgent/DemoTelemetry.cs `ServiceName`, `ServiceVersion` | Correct source subscription and OTLP export; resource name example.demoagent, service version 1.0.0; does not establish actual cloud agent-version grouping |
| W11 | https://learn.microsoft.com/azure/foundry/observability/how-to/agent-insights (retrieved 2026-11-11) | Insights scope, prerequisites, configuration, limitations and analysis-history metrics |
| W12 | https://learn.microsoft.com/azure/foundry/concepts/evaluation-evaluators/agent-evaluators (retrieved 2026-11-11) | Process vs system evaluators; navigation efficiency requires ground truth |
| W13 | https://learn.microsoft.com/agent-framework/agents/observability (retrieved 2026-11-11) | C# UseOpenTelemetry EnableSensitiveData opt-in and explicit source/provider wiring |
| W14 | https://learn.microsoft.com/azure/foundry/observability/how-to/traces-sensitive-content (retrieved 2026-11-11) | Semantic content attributes, AppGenAIContent routing and reader permissions |
| W15 | https://github.com/Azure/azure-sdk-for-python/blob/main/sdk/ai/azure-ai-projects/samples/evaluations/agentic_evaluators/sample_task_navigation_efficiency.py (retrieved 2026-11-11, main) | Official example maps actual actions and expected_actions; offers exact_match, in_order_match and any_order_match; read as API evidence only, not executed |

Tool provenance: local file reads and line-numbered shell extracts for C6-C10; Microsoft Learn search/fetch for W11-W14; public GitHub raw fetch for W15. No third-party model received repository code. Foundry MCP schema was inspected, but no project endpoint was guessed and no monitor or evaluation was invoked.

### Artifact Self-Check

- Reader-first sections complete; no unresolved placeholders.
- Questions mapped to findings and evidence; previous research numbering continued.
- Three waves and reflections recorded in order; no helper implied.
- Product facts separated from hypotheses and proposed scenarios; no detection guarantees or invented minimum dataset size.
- Source/application/config/test files unchanged by this research; only this evidence artifact written.
- No benchmark, cloud scan, evaluator run or inference performed. Artifact self-check only.
