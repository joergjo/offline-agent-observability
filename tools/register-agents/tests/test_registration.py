import json
import time
from unittest.mock import Mock, call

import pytest
from azure.ai.projects import AIProjectClient
from azure.core.credentials import AccessToken
from azure.core.exceptions import HttpResponseError, ServiceRequestError
from azure.core.pipeline.transport import HttpResponse, HttpTransport

import register_agent
import register_sample_agents

ENDPOINT = "https://example.services.ai.azure.com/api/projects/test-project"
NAME = "MiningMaintenanceAgent-cs-maf-flawed"
AGENT_ID = "urn:demo:agent:mining-maintenance:cs:maf:flawed"


class MemoryResponse(HttpResponse):
    def __init__(self, request, status, payload):
        super().__init__(request, None)
        self.status_code = status
        self.headers = {"content-type": "application/json"}
        self.reason = str(status)
        self._body = json.dumps(payload).encode()

    def body(self):
        return self._body

    def text(self, encoding=None):
        return self._body.decode(encoding or "utf-8")

    def json(self):
        return json.loads(self._body)


class MemoryTransport(HttpTransport):
    def __init__(self):
        self.responses = []
        self.requests = []
        self.closed = False

    def open(self):
        pass

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def send(self, request, **kwargs):
        self.requests.append(request)
        assert self.responses, f"Unexpected request: {request.method} {request.url}"
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        status, payload = response
        return MemoryResponse(request, status, payload)


class MemoryCredential:
    def __init__(self):
        self.closed = False

    def get_token(self, *scopes, **kwargs):
        return AccessToken("test-token", int(time.time()) + 3600)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True


@pytest.fixture
def sdk(monkeypatch):
    transport = MemoryTransport()
    credential = MemoryCredential()
    monkeypatch.setattr(register_agent, "DefaultAzureCredential", lambda: credential)
    monkeypatch.setattr(
        register_agent,
        "AIProjectClient",
        lambda **kwargs: AIProjectClient(**kwargs, transport=transport, retry_total=0),
    )
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT)
    yield transport, credential
    assert not transport.responses, "Not all expected requests were sent"
    if transport.requests:
        assert transport.closed
        assert credential.closed


def version(definition=None):
    return {
        "object": "agent.version",
        "id": f"{NAME}:1",
        "name": NAME,
        "version": "1",
        "created_at": 1,
        "metadata": {},
        "definition": definition if definition is not None else {"kind": "external", "otel_agent_id": AGENT_ID},
    }


def existing_agent(definition=None):
    return {
        "object": "agent",
        "id": NAME,
        "name": NAME,
        "state": "enabled",
        "configuration_state": "enabled",
        "versions": {"latest": version(definition)},
    }


def test_missing_agent_creates_external_definition_with_exact_urn(sdk, capsys):
    transport, _ = sdk
    transport.responses.extend(
        [
            (404, {"error": {"code": "not_found", "message": "Agent not found"}}),
            (200, version()),
        ]
    )

    register_agent.register_agent(NAME, AGENT_ID)

    lookup, creation = transport.requests
    assert lookup.method == "GET"
    assert lookup.url.startswith(f"{ENDPOINT}/agents/{NAME}?")
    assert creation.method == "POST"
    assert creation.url.startswith(f"{ENDPOINT}/agents/{NAME}/versions?")
    assert json.loads(creation.body)["definition"] == {"kind": "external", "otel_agent_id": AGENT_ID}
    assert "Registered:" in capsys.readouterr().out


def test_existing_matching_agent_is_skipped_without_a_new_revision(sdk, capsys):
    transport, _ = sdk
    transport.responses.append((200, existing_agent()))

    register_agent.register_agent(NAME, AGENT_ID)

    assert [request.method for request in transport.requests] == ["GET"]
    assert "Skipped (already registered)" in capsys.readouterr().out


@pytest.mark.parametrize(
    "definition",
    [
        {"kind": "external", "otel_agent_id": "urn:demo:different"},
        {"kind": "prompt", "model": "test-model", "instructions": "test"},
    ],
)
def test_existing_conflict_is_never_overwritten(sdk, definition, capsys):
    transport, _ = sdk
    transport.responses.append((200, existing_agent(definition)))

    with pytest.raises(ValueError, match="refusing to overwrite"):
        register_agent.register_agent(NAME, AGENT_ID)

    assert len(transport.requests) == 1
    assert not capsys.readouterr().out


def test_existing_agent_without_latest_revision_is_not_overwritten(sdk):
    transport, _ = sdk
    payload = existing_agent()
    payload["versions"]["latest"] = None
    transport.responses.append((200, payload))

    with pytest.raises(ValueError, match="without a latest registration"):
        register_agent.register_agent(NAME, AGENT_ID)

    assert len(transport.requests) == 1


def test_different_returned_agent_name_is_rejected(sdk):
    transport, _ = sdk
    payload = existing_agent()
    payload["name"] = "different-agent"
    transport.responses.append((200, payload))

    with pytest.raises(ValueError, match="instead of"):
        register_agent.register_agent(NAME, AGENT_ID)

    assert len(transport.requests) == 1


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_lookup_errors_do_not_trigger_creation(sdk, status, capsys):
    transport, _ = sdk
    transport.responses.append((status, {"error": {"code": "failure", "message": "Lookup failed"}}))

    with pytest.raises(HttpResponseError):
        register_agent.register_agent(NAME, AGENT_ID)

    assert len(transport.requests) == 1
    assert not capsys.readouterr().out


def test_connection_error_is_not_treated_as_missing_registration(sdk):
    transport, _ = sdk
    transport.responses.append(ServiceRequestError("Connection failed"))

    with pytest.raises(ServiceRequestError, match="Connection failed"):
        register_agent.register_agent(NAME, AGENT_ID)

    assert len(transport.requests) == 1


def test_creation_failure_is_not_reported_as_success(sdk, capsys):
    transport, _ = sdk
    transport.responses.extend(
        [
            (404, {"error": {"code": "not_found", "message": "Agent not found"}}),
            (403, {"error": {"code": "forbidden", "message": "Creation denied"}}),
        ]
    )

    with pytest.raises(HttpResponseError, match="Creation denied"):
        register_agent.register_agent(NAME, AGENT_ID)

    assert not capsys.readouterr().out


def test_explicit_endpoint_overrides_environment(sdk):
    transport, _ = sdk
    transport.responses.append((200, existing_agent()))

    register_agent.register_agent(NAME, AGENT_ID, ENDPOINT + "-override")

    assert transport.requests[0].url.startswith(ENDPOINT + "-override/agents/")


@pytest.mark.parametrize("endpoint", [None, "", "   "])
@pytest.mark.parametrize("helper", [register_agent, register_sample_agents])
def test_missing_endpoint_fails_before_authentication(monkeypatch, endpoint, helper):
    monkeypatch.delenv("FOUNDRY_PROJECT_ENDPOINT", raising=False)
    if endpoint is not None:
        monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", endpoint)
    credential = Mock()
    monkeypatch.setattr(register_agent, "DefaultAzureCredential", credential)

    with pytest.raises(ValueError, match="FOUNDRY_PROJECT_ENDPOINT"):
        if helper is register_agent:
            helper.register_agent(NAME, AGENT_ID)
        else:
            helper.register_sample_agents()

    credential.assert_not_called()


@pytest.mark.parametrize(("name", "agent_id"), [("", AGENT_ID), (NAME, " "), (" ", AGENT_ID)])
def test_empty_identifier_fails_before_authentication(monkeypatch, name, agent_id):
    credential = Mock()
    monkeypatch.setattr(register_agent, "DefaultAzureCredential", credential)

    with pytest.raises(ValueError, match="must not be empty"):
        register_agent.register_agent(name, agent_id, ENDPOINT)

    credential.assert_not_called()


def test_batch_delegates_only_flawed_sample_identifiers_with_environment_endpoint(monkeypatch):
    register = Mock()
    monkeypatch.setattr(register_sample_agents, "register_agent", register)
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", ENDPOINT)

    register_sample_agents.register_sample_agents()

    expected = [
        call(
            f"MiningMaintenanceAgent-{language}-{framework}-flawed",
            f"urn:demo:agent:mining-maintenance:{language}:{framework}:flawed",
            ENDPOINT,
        )
        for language, framework in [("cs", "maf"), ("go", "genkit"), ("go", "adk"), ("py", "langchain")]
    ]
    assert register.call_args_list == expected


def test_batch_stops_on_first_failure(monkeypatch):
    register = Mock(side_effect=[None, ValueError("Identifier conflict")])
    monkeypatch.setattr(register_sample_agents, "register_agent", register)

    with pytest.raises(ValueError, match="Identifier conflict"):
        register_sample_agents.register_sample_agents(ENDPOINT)

    assert register.call_count == 2


@pytest.mark.parametrize("helper", [register_agent, register_sample_agents])
def test_cli_exits_nonzero_on_configuration_error(monkeypatch, capsys, helper):
    monkeypatch.delenv("FOUNDRY_PROJECT_ENDPOINT", raising=False)
    argv = ["register_agent.py", NAME, AGENT_ID] if helper is register_agent else ["register_sample_agents.py"]
    monkeypatch.setattr("sys.argv", argv)

    with pytest.raises(SystemExit) as error:
        helper.main()

    assert error.value.code == 1
    output = capsys.readouterr()
    assert "Registration failed:" in output.err
    assert "FOUNDRY_PROJECT_ENDPOINT" in output.err
    assert not output.out
