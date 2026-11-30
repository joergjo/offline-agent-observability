from langchain_ollama import ChatOllama

DEFAULT_MODEL_NAME = "gemma4:26b"
OLLAMA_BASE_URL = "http://127.0.0.1:11434"
CONTEXT_TOKENS = 4096
TEMPERATURE = 0


def create_model(model_name: str = DEFAULT_MODEL_NAME) -> ChatOllama:
    return ChatOllama(
        model=model_name,
        base_url=OLLAMA_BASE_URL,
        temperature=TEMPERATURE,
        num_ctx=CONTEXT_TOKENS,
        num_predict=384,
        reasoning=False,
        client_kwargs={"timeout": 180},
        sync_client_kwargs={"timeout": 180},
    )


def request_options(num_predict: int) -> dict[str, int]:
    return {
        "num_ctx": CONTEXT_TOKENS,
        "num_predict": num_predict,
        "temperature": TEMPERATURE,
    }
