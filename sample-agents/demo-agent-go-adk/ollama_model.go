package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"iter"
	"net/http"
	"strings"

	"google.golang.org/adk/v2/model"
	"google.golang.org/genai"
)

const defaultModelName = "gemma4:26b"

// ollamaModel adapts ADK's text/function-call protocol to Ollama's native API.
type ollamaModel struct {
	client *http.Client
	name   string
}

var _ model.LLM = (*ollamaModel)(nil)

type ollamaFunction struct {
	Name      string         `json:"name"`
	Arguments map[string]any `json:"arguments"`
}

type ollamaToolCall struct {
	Function ollamaFunction `json:"function"`
}

type ollamaMessage struct {
	Role      string           `json:"role"`
	Content   string           `json:"content"`
	ToolName  string           `json:"tool_name,omitempty"`
	ToolCalls []ollamaToolCall `json:"tool_calls,omitempty"`
}

type ollamaTool struct {
	Type     string `json:"type"`
	Function struct {
		Name        string `json:"name"`
		Description string `json:"description"`
		Parameters  any    `json:"parameters"`
	} `json:"function"`
}

type ollamaRequest struct {
	Model    string          `json:"model"`
	Messages []ollamaMessage `json:"messages"`
	Tools    []ollamaTool    `json:"tools,omitempty"`
	Stream   bool            `json:"stream"`
	Think    bool            `json:"think"`
	Options  struct {
		Temperature float64 `json:"temperature"`
		NumCtx      int     `json:"num_ctx"`
		NumPredict  int32   `json:"num_predict"`
	} `json:"options"`
}

type ollamaResponse struct {
	Message         ollamaMessage `json:"message"`
	Done            bool          `json:"done"`
	DoneReason      string        `json:"done_reason"`
	Error           string        `json:"error"`
	PromptEvalCount *int32        `json:"prompt_eval_count"`
	EvalCount       *int32        `json:"eval_count"`
}

func (m *ollamaModel) Name() string { return m.name }

func (m *ollamaModel) GenerateContent(ctx context.Context, req *model.LLMRequest, stream bool) iter.Seq2[*model.LLMResponse, error] {
	return func(yield func(*model.LLMResponse, error) bool) {
		if stream {
			yield(nil, errors.New("this Ollama adapter supports nonstreaming requests only"))
			return
		}
		response, err := m.generate(ctx, req)
		yield(response, err)
	}
}

func (m *ollamaModel) generate(ctx context.Context, req *model.LLMRequest) (*model.LLMResponse, error) {
	request, err := toOllamaRequest(req, m.name)
	if err != nil {
		return nil, err
	}
	body, err := json.Marshal(request)
	if err != nil {
		return nil, fmt.Errorf("encode Ollama request: %w", err)
	}
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://127.0.0.1:11434/api/chat", bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	httpReq.Header.Set("Content-Type", "application/json")
	response, err := m.client.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("call local Ollama: %w", err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		detail, readErr := io.ReadAll(io.LimitReader(response.Body, 4096))
		return nil, errors.Join(fmt.Errorf("Ollama HTTP %d: %s", response.StatusCode, strings.TrimSpace(string(detail))), readErr)
	}
	var result ollamaResponse
	if err := json.NewDecoder(io.LimitReader(response.Body, 2<<20)).Decode(&result); err != nil {
		return nil, fmt.Errorf("decode Ollama response: %w", err)
	}
	if result.Error != "" {
		return nil, fmt.Errorf("Ollama: %s", result.Error)
	}
	if !result.Done || result.Message.Role != "assistant" {
		return nil, errors.New("Ollama returned an incomplete or non-assistant response")
	}
	finish := genai.FinishReasonStop
	switch result.DoneReason {
	case "stop":
	case "length":
		finish = genai.FinishReasonMaxTokens
	default:
		return nil, fmt.Errorf("unsupported Ollama finish reason %q", result.DoneReason)
	}
	parts := make([]*genai.Part, 0, len(result.Message.ToolCalls)+1)
	if result.Message.Content != "" {
		parts = append(parts, genai.NewPartFromText(result.Message.Content))
	}
	for _, call := range result.Message.ToolCalls {
		parts = append(parts, genai.NewPartFromFunctionCall(call.Function.Name, call.Function.Arguments))
	}
	llmResponse := &model.LLMResponse{
		Content: &genai.Content{Role: genai.RoleModel, Parts: parts}, FinishReason: finish,
	}
	// Omit usage rather than substituting character counts when Ollama omits counts.
	if result.PromptEvalCount != nil && result.EvalCount != nil {
		llmResponse.UsageMetadata = &genai.GenerateContentResponseUsageMetadata{
			PromptTokenCount: *result.PromptEvalCount, CandidatesTokenCount: *result.EvalCount,
		}
	}
	return llmResponse, nil
}

func toOllamaRequest(req *model.LLMRequest, modelName string) (*ollamaRequest, error) {
	if req == nil || req.Config == nil || req.Config.MaxOutputTokens <= 0 {
		return nil, errors.New("Ollama requires a request with a positive output limit")
	}
	result := &ollamaRequest{Model: modelName}
	result.Options.NumCtx = 4096
	result.Options.NumPredict = req.Config.MaxOutputTokens
	if req.Config.SystemInstruction != nil {
		result.Messages = append(result.Messages, ollamaMessage{Role: "system", Content: contentText(req.Config.SystemInstruction)})
	}
	for _, content := range req.Contents {
		if content == nil {
			return nil, errors.New("nil conversation content")
		}
		role := content.Role
		if role == genai.RoleModel {
			role = "assistant"
		}
		if role != "assistant" && role != genai.RoleUser {
			return nil, fmt.Errorf("unsupported conversation role %q", content.Role)
		}
		message := ollamaMessage{Role: role}
		for _, part := range content.Parts {
			switch {
			case part == nil:
				return nil, errors.New("nil conversation part")
			case part.FunctionCall != nil:
				message.ToolCalls = append(message.ToolCalls, ollamaToolCall{Function: ollamaFunction{
					Name: part.FunctionCall.Name, Arguments: part.FunctionCall.Args,
				}})
			case part.FunctionResponse != nil:
				if len(content.Parts) != 1 {
					return nil, errors.New("expected one function response per message")
				}
				body, err := json.Marshal(part.FunctionResponse.Response)
				if err != nil {
					return nil, fmt.Errorf("encode function response: %w", err)
				}
				message = ollamaMessage{Role: "tool", ToolName: part.FunctionResponse.Name, Content: string(body)}
			case part.Text != "" && !part.Thought:
				message.Content += part.Text
			default:
				return nil, errors.New("this Ollama adapter supports text and function parts only")
			}
		}
		result.Messages = append(result.Messages, message)
	}
	for _, group := range req.Config.Tools {
		for _, declaration := range group.FunctionDeclarations {
			if declaration.ParametersJsonSchema == nil {
				return nil, fmt.Errorf("tool %s requires a JSON parameter schema", declaration.Name)
			}
			definition := ollamaTool{Type: "function"}
			definition.Function.Name = declaration.Name
			definition.Function.Description = declaration.Description
			definition.Function.Parameters = declaration.ParametersJsonSchema
			result.Tools = append(result.Tools, definition)
		}
	}
	return result, nil
}
