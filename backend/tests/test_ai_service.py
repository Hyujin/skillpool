"""Run independently with pytest --noconftest tests/test_ai_service.py."""
import ast
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, ConfigDict

from app.modules.ai import ollama, service
from app.modules.ai.contracts import InferenceError


def fake_transport(monkeypatch,status=200,body=None,error=None):
    calls=[]
    class Connection:
        def __init__(self,host,port,timeout):
            calls.append((host,port,timeout));self.sock=SimpleNamespace(settimeout=lambda t:None)
        def connect(self):
            if error:raise error
        def request(self,*args,**kwargs):calls.append((args,kwargs))
        def getresponse(self):
            stream=io.BytesIO(body if isinstance(body,bytes) else json.dumps(body).encode())
            return SimpleNamespace(status=status,read1=stream.read1)
        def close(self):calls.append('closed')
    monkeypatch.setattr(ollama.http.client,'HTTPConnection',Connection)
    return calls


def test_local_transport_literal_endpoint_no_proxy_redirect_or_model_override(monkeypatch):
    monkeypatch.setenv('HTTP_PROXY','http://external.invalid:9999')
    monkeypatch.setenv('GEMMA_MODEL','cloud-model')
    calls=fake_transport(monkeypatch,body={'model':'gemma3:4b','done':True,'message':{'content':'{}'}})
    assert ollama.chat_local([{'role':'user','content':'fictional'}],{})=='{}'
    assert calls[0][:2]==('127.0.0.1',11434)
    args,kwargs=calls[1]
    assert args==('POST','/api/chat')
    body=json.loads(kwargs['body'])
    assert body['model']=='gemma3:4b' and body['format']=={} and not body['stream']
    assert body['options']['num_predict']==1024


@pytest.mark.parametrize('error',[ConnectionRefusedError(),TimeoutError()])
def test_transport_connection_failure_and_timeout(monkeypatch,error):
    fake_transport(monkeypatch,error=error)
    with pytest.raises(InferenceError) as failure:
        ollama.chat_local([],{})
    assert failure.value.code == ("timeout" if isinstance(error, TimeoutError) else "transport")


@pytest.mark.parametrize('status,body',[(302,{}),(500,{}),(200,b'not json'),(200,[]),
    (200,b'['*2000+b']'*2000),
    (200,{'model':'invented','done':True}),(200,{'model':'gemma3:4b','done':True,'done_reason':'length'}),
    (200,b'x'*65537)])
def test_transport_invalid_response_redirect_and_size_limits(monkeypatch,status,body):
    fake_transport(monkeypatch,status=status,body=body)
    with pytest.raises(InferenceError):ollama.chat_local([],{})


def test_input_limit(monkeypatch):
    monkeypatch.setattr(ollama.http.client,'HTTPConnection',lambda *a,**kw:pytest.fail('Oversize request connected'))
    with pytest.raises(InferenceError):ollama.chat_local([{'content':'x'*24000}],{})


class Example(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str


def test_structured_parsing_and_fail_fast_concurrency(monkeypatch, caplog):
    caplog.set_level("DEBUG", logger=service.__name__)
    provider = service.LocalAIService()

    def nested(messages, schema):
        assert schema["additionalProperties"] is False
        with pytest.raises(InferenceError) as locked:
            provider.complete([], Example)
        assert locked.value.code == "busy"
        return '{"label":"fictional"}'

    monkeypatch.setattr(ollama, "chat_local", nested)
    assert provider.complete([], Example) == Example(label="fictional")
    monkeypatch.setattr(ollama, "chat_local", lambda *_: '{"label":"example","extra":"private"}')
    with pytest.raises(InferenceError) as invalid:
        provider.complete([], Example)
    assert invalid.value.code == "invalid_structured_output"
    assert "outcome=invalid_structured_output" in caplog.text
    assert "outcome=busy" in caplog.text
    assert "private" not in str(invalid.value) + caplog.text


def test_ai_import_boundary():
    allowed = {"app", "app.modules"}
    for path in Path(ollama.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                assert node.level <= 1, path
                paths = [node.module or ""]
                if node.module in allowed:
                    paths += [f"{node.module}.{alias.name}" for alias in node.names]
            elif isinstance(node, ast.Import):
                paths = [alias.name for alias in node.names]
            else:
                continue
            for module in paths:
                assert not module.startswith("app.") or module == "app.modules.ai" or module.startswith("app.modules.ai."), (path, module)
