"""Uvicorn entry point for disposable, separate-process conversation tests."""
import json
import os
from functools import wraps
from pathlib import Path
import socket
from time import perf_counter, sleep

import uvicorn
from app.core.database import engine
from app.main import app
from app.modules.ai import service
from app.modules.manager import conversation
from tests.fake_ai import FakeAIService


def main():
    port = int(os.environ["M3_DATABASE_PORT"])
    database = os.environ["M3_DATABASE_NAME"]
    assert os.environ["TEST_DISPOSABLE_POSTGRES"] == "1"
    assert port not in (5432, 5433) and database.startswith("teyvatcore_analyst_")
    assert (engine.url.host, engine.url.port, engine.url.database) == ("127.0.0.1", port, database)
    mode = os.environ.get("SKILLPOOL_CONVERSATION_STORE", "memory")
    assert type(conversation.conversation_store).__name__ == {
        "memory": "InMemoryConversationStore", "postgres": "PostgresConversationStore",
    }[mode]
    directory = Path(os.environ["M3_WORKER_DIR"])
    fault = os.environ.get("M3_FAULT", "")

    def event(stage, **info):
        with (directory / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"stage": stage, "pid": os.getpid(), **info}) + "\n")

    def barrier(stage):
        event(stage)
        while not (directory / "resume").exists():
            sleep(0.025)

    def measured(stage, fn, *, hold=False):
        @wraps(fn)
        def invoke(*args, **kwargs):
            started = perf_counter()
            try:
                result = fn(*args, **kwargs)
            except Exception:
                event(stage, ms=(perf_counter() - started) * 1000, ok=False)
                raise
            event(stage, ms=(perf_counter() - started) * 1000, ok=True)
            if hold:
                barrier("after_commit")
            return result
        return invoke

    def check_pool():
        checked_out = engine.pool.checkedout()
        event("ai_checkout", connections=checked_out)
        assert checked_out == 0

    def infer(_messages, schema):
        check_pool()
        if fault == "inference":
            barrier("inference_waiting")
        refs = schema["properties"]["evidence_refs"]["items"]["enum"]
        return json.dumps({"evidence_refs": refs[:1]})

    if fault == "live":
        complete = service.ai.complete

        def live_complete(*args, **kwargs):
            check_pool()
            return complete(*args, **kwargs)

        class MeasuredAI:
            complete = staticmethod(measured("inference", live_complete))

        service.ai = MeasuredAI()
    else:
        service.ai = FakeAIService(measured("inference", infer))
    if mode == "postgres":
        store = conversation.conversation_store
        store.reserve_turn = measured("reservation", store.reserve_turn)
        store.commit_turn = measured("commit", store.commit_turn, hold=fault == "commit")
        store.release_turn = measured("release", store.release_turn)
    conversation.verify_fresh = measured("freshness", conversation.verify_fresh)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        (directory / "port").write_text(str(port), encoding="ascii")
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False,
                                log_config=str(Path(__file__).resolve().parents[1] / "conversation-logging.json"))
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    main()
