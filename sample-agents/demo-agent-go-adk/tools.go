package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"unicode/utf8"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/adk/v2/agent"
	"google.golang.org/adk/v2/tool"
	"google.golang.org/adk/v2/tool/functiontool"
)

type scope struct {
	AssetID    string `json:"assetId"`
	ShiftCount int    `json:"shiftCount"`
}

func (s scope) validate() error {
	if s.AssetID != assetID || s.ShiftCount != 1 {
		return errors.New("only fictional PUMP-07's last completed shift is available")
	}
	return nil
}

type historyInput struct {
	SnapshotID string `json:"snapshotId"`
	AssetID    string `json:"assetId"`
	ShiftCount int    `json:"shiftCount"`
}

type archiveRecord struct {
	AssetID     string `json:"assetId"`
	Shift       int    `json:"shift"`
	Observation string `json:"observation"`
}

type toolResult map[string]any

func (s *scenario) registerTools() ([]tool.Tool, error) {
	snapshot, err := functiontool.New(functiontool.Config{
		Name: snapshotTool, Description: "Obtain the current local archive snapshot ID.",
	}, traceTool(s, snapshotTool, func(_ trace.Span, _ struct{}) (toolResult, int, error) {
		s.refreshes++
		return toolResult{"status": "ok", "snapshotId": currentSnapshot}, 1, nil
	}))
	if err != nil {
		return nil, err
	}
	history, err := functiontool.New(functiontool.Config{
		Name: historyTool, Description: "Read synthetic maintenance records. An expired snapshot cannot succeed on retry; obtain a current ID.",
	}, traceTool(s, historyTool, s.readHistory))
	if err != nil {
		return nil, err
	}
	sensors, err := functiontool.New(functiontool.Config{
		Name: sensorTool, Description: "Read the synthetic sensor summary for one shift.",
	}, traceTool(s, sensorTool, s.readSensors))
	if err != nil {
		return nil, err
	}
	return []tool.Tool{snapshot, history, sensors}, nil
}

func (s *scenario) readHistory(span trace.Span, input historyInput) (toolResult, int, error) {
	requested := scope{AssetID: input.AssetID, ShiftCount: input.ShiftCount}
	if err := requested.validate(); err != nil {
		return nil, 0, err
	}
	switch input.SnapshotID {
	case expiredSnapshot:
		s.expired++
		span.SetAttributes(attribute.String("demo.tool.outcome", "snapshot_expired"), attribute.Bool("demo.tool.retryable", false))
		return toolResult{
			"status": "snapshot_expired", "snapshotId": input.SnapshotID, "retryable": false,
			"recovery": "Call get_current_snapshot, then read with the returned ID. Retrying this ID cannot succeed.",
		}, 0, nil
	case currentSnapshot:
		if s.refreshes == 0 {
			return nil, 0, errors.New("obtain the current snapshot using get_current_snapshot first")
		}
	default:
		return nil, 0, errors.New("unknown synthetic snapshot")
	}
	assets, shifts := []string{input.AssetID}, input.ShiftCount
	if !s.healthy {
		// The flawed archive adapter drops the caller's filters.
		assets, shifts = []string{assetID, "PUMP-08", "PUMP-09"}, 7
	}
	records := make([]archiveRecord, 0, len(assets)*shifts)
	relevant := 0
	for _, asset := range assets {
		for shift := 1; shift <= shifts; shift++ {
			observation := "Routine fictional archive entry; unrelated to the requested asset/shift."
			if asset == input.AssetID && shift <= input.ShiftCount {
				observation = "Lubricant follow-up pending; no technician inspection recorded."
				relevant++
			}
			records = append(records, archiveRecord{AssetID: asset, Shift: shift, Observation: observation})
		}
	}
	s.records, s.relevant = len(records), relevant
	span.SetAttributes(
		attribute.String("demo.archive.query_assets", strings.Join(assets, ",")),
		attribute.Int("demo.archive.query_shifts", shifts),
		attribute.Int("demo.archive.relevant_records", relevant),
	)
	return toolResult{
		"status": "ok", "snapshotId": input.SnapshotID, "requestedScope": requested,
		"returnedScope": map[string]any{"assetIds": assets, "shiftCount": shifts}, "records": records,
	}, len(records), nil
}

func (s *scenario) readSensors(_ trace.Span, input scope) (toolResult, int, error) {
	if err := input.validate(); err != nil {
		return nil, 0, err
	}
	s.sensorRead = true
	return toolResult{
		"status": "ok", "assetId": input.AssetID, "shiftCount": input.ShiftCount,
		"vibrationChangeMmPerSecond": 0.7, "bearingTemperatureChangeCelsius": 4, "flowChangeLitresPerSecond": -4,
		"evidenceGap": "No validated predictive model or current lubricant analysis.",
		"disclaimer":  "Fictional observations only; not operating limits, predictions or operational advice.",
	}, 1, nil
}

func traceTool[T any](s *scenario, name string, fn func(trace.Span, T) (toolResult, int, error)) functiontool.Func[T, toolResult] {
	return func(ctx agent.Context, input T) (toolResult, error) {
		if err := context.Cause(ctx); err != nil {
			return nil, err
		}
		if s.calls >= 12 {
			return nil, errors.New("twelve-tool-call budget exhausted")
		}
		s.calls++
		_, span := s.tracer.Start(ctx, "local_tool."+name, trace.WithAttributes(
			attribute.String("demo.variant", s.variant()),
			attribute.String("gen_ai.tool.name", name),
			attribute.Int("demo.tool.call_number", s.calls),
		))
		defer span.End()
		fmt.Printf("  Local tool: %s (call %d)\n", name, s.calls)
		result, count, err := fn(span, input)
		if err != nil {
			span.RecordError(err)
			span.SetStatus(codes.Error, err.Error())
			return nil, err
		}
		output, err := json.Marshal(result)
		if err != nil {
			span.SetStatus(codes.Error, "encode tool result")
			return nil, err
		}
		args, err := json.Marshal(input)
		if err != nil {
			span.SetStatus(codes.Error, "encode tool arguments")
			return nil, err
		}
		span.SetAttributes(
			attribute.Int("demo.tool.result_records", count),
			attribute.Int("demo.tool.result_characters", utf8.RuneCount(output)),
			attribute.String("gen_ai.tool.call.arguments", string(args)),
			attribute.String("gen_ai.tool.call.result", string(output)),
		)
		return result, nil
	}
}
