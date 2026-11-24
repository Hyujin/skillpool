"""Fixed loopback transport: no proxies, redirects, cloud fallback or retries."""
import http.client
import json
import os
import socket
import time

from app.modules.ai.contracts import InferenceError, Message, OutputSchema

MODEL = "gemma3:4b"
MAX_INPUT = 24000
MAX_RESPONSE = 65536
MAX_TOKENS = 1024
def chat_local(messages: list[Message], schema: OutputSchema) -> str:
    try: timeout = float(os.environ.get("GEMMA_TIMEOUT_SECONDS", "60"))
    except ValueError: raise InferenceError("configuration") from None
    if not 1 <= timeout <= 120: raise InferenceError("configuration")
    body = json.dumps({"model":MODEL,"messages":messages,"format":schema,"stream":False,
        "options":{"temperature":0.25,"repeat_penalty": 1.18, "repeat_last_n": 128,"seed":42,"num_predict":MAX_TOKENS,"num_ctx":8192},
        "keep_alive":"5m"},ensure_ascii=True).encode()
    if len(body)>MAX_INPUT: raise InferenceError("input_limit")
    deadline = time.monotonic()+timeout
    # A literal numeric address and direct HTTPConnection bypass proxy settings
    # and DNS. No caller-supplied endpoint/model is accepted. Redirects fail.
    connection = http.client.HTTPConnection("127.0.0.1",11434,timeout=min(5,timeout))
    try:
        connection.connect()
        wire=connection.sock
        wire.settimeout(max(.01,deadline-time.monotonic()))
        connection.request("POST","/api/chat",body=body,headers={"Content-Type":"application/json"})
        wire.settimeout(max(.01,deadline-time.monotonic()))
        response = connection.getresponse()
        if response.status != 200: raise InferenceError("transport")
        chunks=[];size=0
        while True:
            if time.monotonic()>=deadline: raise InferenceError("timeout")
            wire.settimeout(max(.01,deadline-time.monotonic()))
            chunk=response.read1(min(4096,MAX_RESPONSE+1-size))
            if not chunk:break
            chunks.append(chunk);size+=len(chunk)
            if size>MAX_RESPONSE:raise InferenceError("output_limit")
        data=json.loads(b"".join(chunks))
        if not isinstance(data,dict):raise InferenceError("invalid_output")
        if data.get("model")!=MODEL or data.get("done") is not True or data.get("done_reason")=="length":
            raise InferenceError("invalid_output")
        content=data["message"]["content"]
        if not isinstance(content,str):raise InferenceError("invalid_output")
        return content
    except socket.timeout:
        raise InferenceError("timeout") from None
    except (OSError,http.client.HTTPException):
        raise InferenceError("transport") from None
    except (ValueError,KeyError,TypeError,RecursionError):
        raise InferenceError("invalid_output") from None
    finally:connection.close()
