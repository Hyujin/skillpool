"""Opt-in, process-boundary regression for PostgreSQL conversation recovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import create_access_token
from app.modules.manager import analyst
from app.modules.manager.conversation_codec import decode_record
from app.modules.manager.conversation_context import CandidateSubject, ComparisonSubject, ScenarioSubject
from app.modules.manager.recommendation_schemas import RecommendationRequest
from app.shared.models import Employee, ManagerProjectBrief, Project
from tests.test_analyst import analysis_database, conversation_database


class Worker:
    def __init__(self, engine, directory, *, fault="", mode="postgres"):
        directory.mkdir()
        self.directory = directory
        env = {**os.environ, "M3_DATABASE_NAME": engine.url.database, "M3_DATABASE_PORT": str(engine.url.port),
               "SKILLPOOL_POSTGRES_HOST": engine.url.host, "SKILLPOOL_POSTGRES_PORT": str(engine.url.port),
               "SKILLPOOL_POSTGRES_DATABASE": engine.url.database, "SKILLPOOL_POSTGRES_USER": engine.url.username,
               "M3_WORKER_DIR": str(directory), "M3_FAULT": fault,
               "PYTHON_DOTENV_DISABLED": "1"}
        if mode == "memory":
            env.pop("SKILLPOOL_CONVERSATION_STORE", None)
        else:
            env["SKILLPOOL_CONVERSATION_STORE"] = mode
        with (directory / "worker.log").open("w", encoding="utf-8") as log:
            self.process = subprocess.Popen([sys.executable, "-B", "-m", "tests.conversation_worker"],
                                            cwd=Path(__file__).resolve().parents[1], env=env,
                                            stdout=log, stderr=log)
        try:
            self.wait_until(self._ready)
        except BaseException:
            self.stop()
            raise

    def _ready(self):
        try:
            port = int((self.directory / "port").read_text(encoding="ascii"))
            self.origin = f"http://127.0.0.1:{port}"
            with urlopen(self.origin + "/", timeout=0.5) as response:
                return response.status == 200
        except (OSError, ValueError):
            return False

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=10)

    def wait_until(self, condition):
        deadline = perf_counter() + 30
        while perf_counter() < deadline:
            assert self.process.poll() is None, f"Worker exited early: {self.directory / 'worker.log'}"
            if condition():
                return
            sleep(0.05)
        pytest.fail(f"Worker {self.process.pid} did not reach the expected boundary")

    def events(self):
        path = self.directory / "events.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.endswith("}")]

    def wait_for(self, stage):
        self.wait_until(lambda: any(event["stage"] == stage for event in self.events()))

    def resume(self):
        (self.directory / "resume").touch()

    def post(self, project, owner, payload, *, raw=False):
        body = json.dumps(payload).encode()
        request = Request(self.origin + f"/manager/projects/{project}/analyst/turns", data=body,
                          headers={"Content-Type": "application/json",
                                   "Authorization": "Bearer " + create_access_token(owner)})
        try:
            with urlopen(request, timeout=40) as response:
                return response.status, response.read() if raw else json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)


def seed(engine):
    with Session(engine, expire_on_commit=False) as db:
        def employee(name, role):
            return Employee(email=uuid4().hex + "@example.com", full_name=name,
                            hashed_password="fixture", role=role)

        owner, other = employee("Fictional Manager", "manager"), employee("Other Manager", "manager")
        staff = [employee(name, "employee") for name in ("Avery Reed", "Jordan Lane")]
        db.add_all([owner, other, *staff])
        db.flush()
        projects = [
            Project(name=name, description="Fictional staff planning", source="manager", created_by=owner.id,
                    start_date=date(2030, 12, 2), end_date=date(2030, 12, 6))
            for name in ("Test Project", "Other Project")
        ]
        db.add_all(projects)
        db.flush()
        for project in projects:
            db.add(ManagerProjectBrief(project_id=project.id, details={"status": "Planning", "work_arrangement": "Remote",
                "skills": [], "critical_periods": [], "staffing": [{"role": "Backend Engineer", "seniority": "Senior",
                                                                    "headcount": 3}]}))
        for person in staff:
            db.execute(text("INSERT INTO employee_employment(employee_id,hire_date,seniority,work_arrangement) "
                            "VALUES (:id,'2020-01-01','SENIOR','REMOTE')"), {"id": person.id})
            db.execute(text("INSERT INTO employee_availability(employee_id,availability_status,earliest_available_date) "
                            "VALUES (:id,'BENCH','2026-01-01')"), {"id": person.id})
        db.commit()
    factory = sessionmaker(bind=engine.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True))
    criteria = RecommendationRequest(expected_version=1, staffing_index=0, required_allocation=75)
    payloads = {}
    for project in projects:
        result, _ = analyst.snapshot(factory, owner.id, project.id, criteria)
        payloads[project.id] = {**criteria.model_dump(mode="json"), "criteria_fingerprint": result.criteria_fingerprint,
                                "workforce_fingerprint": result.workforce_fingerprint}
    return owner.id, other.id, projects[0].id, projects[1].id, payloads, {person.full_name: person.id for person in staff}


def expire_lease(engine, segment):
    with engine.begin() as db:
        assert db.execute(text("UPDATE analyst_segments SET lease_until=clock_timestamp()-interval '1 second' "
                               "WHERE id=:id AND lease_token IS NOT NULL"), {"id": segment}).rowcount == 1


def persisted_turn(engine, response):
    with engine.connect() as db:
        payload = db.scalar(text("SELECT context FROM analyst_turns WHERE message_id=:id"),
                            {"id": response["message_id"]})
    assert payload is not None
    return decode_record(payload).context.restore()


@pytest.mark.skipif(os.getenv("TEST_DISPOSABLE_POSTGRES") != "1", reason="Requires disposable PostgreSQL 17")
def test_postgres_recovery_across_independent_uvicorn_workers(conversation_database, tmp_path):
    engine = conversation_database
    owner, other, project, foreign_project, bases, staff = seed(engine)
    workers = []

    def draft(question, segment=None, **fields):
        return {**bases[project], "client_turn_id": str(uuid4()), "conversation_id": segment,
                "question": question, **fields}

    def send(worker, question, segment=None, **fields):
        status, body = worker.post(project, owner, draft(question, segment, **fields))
        assert status == 200, (status, body)
        return body

    with ThreadPoolExecutor(max_workers=3) as threads, ExitStack() as stack:
        def start(name, **kwargs):
            worker = Worker(engine, tmp_path / name, **kwargs)
            stack.callback(worker.stop)
            workers.append(worker)
            return worker

        first, second = start("first"), start("second")
        pair = send(first, "Compare C02 and C01")
        segment = pair["conversation_id"]
        assert persisted_turn(engine, pair).subject == ComparisonSubject((staff["Jordan Lane"], staff["Avery Reed"]))
        first.stop()
        restarted = start("restarted")
        scenario = send(restarted, "What if allocation is 50%?", segment)
        assert persisted_turn(engine, scenario).subject.allocation == 50
        opposite = send(second, "Compare C01 and C02", segment)
        assert persisted_turn(engine, opposite).subject == ScenarioSubject(
            50, ComparisonSubject((staff["Avery Reed"], staff["Jordan Lane"])),
        )
        send(second, "Why are there no eligible candidates?", segment)
        pending = send(second, "What about the latter?", segment)
        assert pending["status"] == "clarification" and persisted_turn(engine, pending).pending
        repaired = send(restarted, "Option 2", segment, reply_to_message_id=pending["message_id"])
        state = persisted_turn(engine, repaired)
        assert state.subject == ScenarioSubject(50, CandidateSubject(staff["Jordan Lane"]))
        assert str(state.source_message_id) == opposite["message_id"]
        print("recovered ordered comparisons, 50% scenario, pending choice, and exact source")

        interrupted = start("crash-inference", fault="inference")
        retry = draft("Which candidate is the closest match?")
        waiting = threads.submit(interrupted.post, project, owner, retry)
        interrupted.wait_for("inference_waiting")
        with engine.connect() as db:
            interrupted_segment = db.scalar(text("SELECT id FROM analyst_segments WHERE first_client_id=:id"),
                                            {"id": retry["client_turn_id"]})
        interrupted.stop()
        with pytest.raises(OSError):
            waiting.result()
        assert second.post(project, owner, retry)[1]["detail"]["code"] == "chat_busy"
        expire_lease(engine, interrupted_segment)
        status, recovered = second.post(project, owner, retry)
        assert status == 200 and recovered["conversation_id"] == str(interrupted_segment)
        assert second.post(project, owner, retry) == (200, recovered)

        stale = start("stale-worker", fault="inference")
        competing = draft("Which candidate is the closest match?")
        waiting = threads.submit(stale.post, project, owner, competing)
        stale.wait_for("inference_waiting")
        with engine.connect() as db:
            stale_segment = db.scalar(text("SELECT id FROM analyst_segments WHERE first_client_id=:id"),
                                      {"id": competing["client_turn_id"]})
        expire_lease(engine, stale_segment)
        replacement = start("replacement", fault="inference")
        takeover = threads.submit(replacement.post, project, owner, competing)
        replacement.wait_for("inference_waiting")
        with engine.connect() as db:
            token = db.scalar(text("SELECT lease_token FROM analyst_segments WHERE id=:id"), {"id": stale_segment})
        stale.resume()
        status, body = waiting.result()
        assert status == 409 and body["detail"]["code"] == "chat_busy"
        with engine.connect() as db:
            assert db.scalar(text("SELECT lease_token FROM analyst_segments WHERE id=:id"), {"id": stale_segment}) == token
        replacement.resume()
        assert takeover.result()[0] == 200
        stale.stop()
        replacement.stop()

        lost = start("lost-response", fault="commit")
        committed_request = draft("Hello", segment)
        waiting = threads.submit(lost.post, project, owner, committed_request)
        lost.wait_for("after_commit")
        with engine.connect() as db:
            committed = db.scalar(text("SELECT response FROM analyst_turns WHERE segment_id=:segment AND client_id=:client"),
                                  {"segment": segment, "client": committed_request["client_turn_id"]})
        lost.stop()
        with pytest.raises(OSError):
            waiting.result()
        assert second.post(project, owner, committed_request, raw=True) == (200, committed)
        assert second.post(project, owner, {**committed_request, "question": "Different question"})[1]["detail"]["code"] == "duplicate_turn"
        assert second.post(project, other, committed_request)[0] == 404
        assert second.post(foreign_project, owner, {**committed_request, **bases[foreign_project]})[0] == 404

        for _ in range(13):
            send(restarted, "Hello", segment)
        continuation = draft("Compare those two again", segment, reply_to_message_id=opposite["message_id"])
        assert second.post(project, owner, continuation)[1]["detail"]["code"] == "conversation_limit_reached"
        continuation["continue_at_limit"] = True
        races = [threads.submit(worker.post, project, owner, continuation) for worker in (restarted, second)]
        results = [future.result() for future in races]
        print("rollover race statuses:", [status for status, _ in results])
        successor = next(body for status, body in results if status == 200)
        assert all((status == 200 and body == successor) or
                   (status == 409 and body["detail"]["code"] == "chat_busy") for status, body in results)
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM analyst_segments WHERE predecessor_id=:id"), {"id": segment}) == 1
        assert second.post(project, owner, continuation) == (200, successor)

        active = start("cleanup-active", fault="inference")
        active_request = draft("Which candidate is the closest match?")
        waiting = threads.submit(active.post, project, owner, active_request)
        active.wait_for("inference_waiting")
        with engine.begin() as db:
            db.execute(text("UPDATE analyst_segments SET expires_at=clock_timestamp()-interval '1 second' WHERE first_client_id=:id"),
                       {"id": active_request["client_turn_id"]})
        assert second.post(project, owner, continuation) == (200, successor)
        assert send(second, "Hello", successor["conversation_id"])["status"] == "answered"
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM analyst_segments WHERE first_client_id=:id"),
                             {"id": active_request["client_turn_id"]}) == 1
        active.resume()
        assert waiting.result()[0] == 200
        active.stop()
        with engine.begin() as db:
            db.execute(text("UPDATE projects SET version=version+1 WHERE id=:id"), {"id": project})
        for payload in (continuation, committed_request, retry, draft("Hello", successor["conversation_id"])):
            assert second.post(project, owner, payload)[0] == 409
        with engine.begin() as db:
            db.execute(text("UPDATE projects SET version=version-1 WHERE id=:id"), {"id": project})
            db.execute(text("UPDATE employees SET role='employee' WHERE id=:id"), {"id": owner})
        for payload in (continuation, committed_request, retry, draft("Hello", successor["conversation_id"])):
            assert restarted.post(project, owner, payload)[0] == 403
        with engine.begin() as db:
            db.execute(text("UPDATE employees SET role='manager' WHERE id=:id"), {"id": owner})
            db.execute(text("UPDATE analyst_segments SET expires_at=clock_timestamp()-interval '1 second' WHERE id=:id"),
                       {"id": segment})
        assert second.post(project, owner, continuation)[0] == 410
        assert send(restarted, "Hello", successor["conversation_id"])["status"] == "answered"

        with engine.begin() as db:
            db.execute(text("ALTER TABLE analyst_segments RENAME TO analyst_segments_unavailable"))
        try:
            assert second.post(project, owner, draft("Hello"))[0] == 503
        finally:
            with engine.begin() as db:
                db.execute(text("ALTER TABLE analyst_segments_unavailable RENAME TO analyst_segments"))

        if os.getenv("M3_LIVE_GEMMA") == "1":
            live = start("live-gemma", fault="live")
            for _ in range(3):
                started = perf_counter()
                response = send(live, "Which candidate is the closest match?")
                print(f"live Gemma HTTP: status={response['status']}, ms={(perf_counter() - started) * 1000:.2f}")
            for event in live.events():
                if "ms" in event:
                    print(f"live Gemma {event['stage']}: {event['ms']:.2f} ms, ok={event['ok']}")
            assert len([event for event in live.events() if event["stage"] == "inference"]) == 3
            live.stop()

        # Validate the switch after draining the durable-mode workers.
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM analyst_segments WHERE lease_until > clock_timestamp()")) == 0
        second.stop()
        restarted.stop()
        memory = start("default-memory", mode="memory")
        assert memory.post(project, owner, draft("Hello", successor["conversation_id"]))[0] == 410
        in_memory = send(memory, "Hello")
        assert send(memory, "Hello", in_memory["conversation_id"])["status"] == "answered"
        with engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM analyst_segments WHERE id=:id"),
                             {"id": in_memory["conversation_id"]}) == 0

    events = [event for worker in workers for event in worker.events()]
    assert {event["connections"] for event in events if event["stage"] == "ai_checkout"} == {0}
    store_logs = [json.loads(line) for worker in workers
                  for line in (worker.directory / "worker.log").read_text().splitlines() if line.startswith('{"event":')]
    operations = {(entry.get("operation"), entry.get("outcome")) for entry in store_logs}
    assert {("reserve_turn", "chat_busy"), ("reserve_turn", "receipt_hit"), ("reserve_turn", "conversation_expired"),
            ("reserve_turn", "conversation_store_unavailable"), ("commit_turn", "ok"),
            ("cleanup", "conversation_store_unavailable")} <= operations
    assert {"conversation_lease_reclaimed", "conversation_lease_contended", "conversation_lease_fenced"} <= {
        entry["event"] for entry in store_logs
    }
    assert any(entry.get("segments_deleted", 0) > 0 for entry in store_logs)
    assert all(set(entry) <= {"event", "store", "operation", "outcome", "duration_ms",
                             "segments_deleted", "reason", "sqlstate"} for entry in store_logs)
    assert all("Avery" not in str(entry) and "Which candidate" not in str(entry) for entry in store_logs)
    warm = restarted.events() + second.events()
    for stage in ("reservation", "inference", "freshness", "commit"):
        samples = sorted(event["ms"] for event in warm if event["stage"] == stage and event["ok"])
        print(f"{stage}: n={len(samples)}, median={median(samples):.2f} ms, max={max(samples):.2f} ms")


@pytest.mark.skipif(os.getenv("TEST_DISPOSABLE_POSTGRES") != "1", reason="Requires disposable PostgreSQL 17")
def test_staging_preflight_and_independent_cleanup(conversation_database):
    from app.modules.manager.conversation_maintenance import preflight

    engine = conversation_database
    role = "staging_probe_" + uuid4().hex
    # Exercise missing and sufficient grants with a non-owner role. Rollback removes the test role.
    with engine.connect() as db:
        tx = db.begin()
        try:
            db.exec_driver_sql(f"CREATE ROLE {role}")
            db.exec_driver_sql(f"SET LOCAL ROLE {role}")
            assert "analyst_segments:DELETE" in preflight(db)
            db.exec_driver_sql("RESET ROLE")
            db.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {role}")
            db.exec_driver_sql(f"GRANT SELECT, INSERT, UPDATE, DELETE ON analyst_segments, analyst_operation_receipts TO {role}")
            db.exec_driver_sql(f"GRANT SELECT, INSERT, DELETE ON analyst_turns TO {role}")
            db.exec_driver_sql(f"SET LOCAL ROLE {role}")
            assert preflight(db) == []
        finally:
            tx.rollback()

    env = {**os.environ, "PYTHON_DOTENV_DISABLED": "1", "SKILLPOOL_CONVERSATION_STORE": "postgres",
           "SKILLPOOL_POSTGRES_HOST": engine.url.host, "SKILLPOOL_POSTGRES_PORT": str(engine.url.port),
           "SKILLPOOL_POSTGRES_DATABASE": engine.url.database, "SKILLPOOL_POSTGRES_USER": engine.url.username}

    def run(operation, *, expected=engine.url.database, mode="postgres"):
        return subprocess.run([sys.executable, "-B", "-m", "app.modules.manager.conversation_maintenance",
                               operation, "--expect-database", expected],
                              env={**env, "SKILLPOOL_CONVERSATION_STORE": mode},
                              cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=30)

    assert run("check").returncode == 0
    assert run("cleanup", expected="wrong_database").returncode == 2
    assert run("cleanup", mode="memory").returncode == 2

    predecessor, active, sealed, successor = [uuid4() for _ in range(4)]
    with engine.begin() as db:
        db.execute(text("""
            INSERT INTO analyst_segments
                (id, owner_id, project_id, first_client_id, project_version, criteria_fingerprint,
                 workforce_fingerprint, expires_at)
            SELECT gen_random_uuid(), 999, 999, gen_random_uuid(), 1, repeat('a',64), repeat('b',64),
                   clock_timestamp() - interval '2 minutes' FROM generate_series(1, 33)
        """))
        for key, previous, lifetime, leased in [
            (predecessor, None, -60, False), (active, None, -60, True),
            (sealed, None, 240, False), (successor, predecessor, 1800, False),
        ]:
            db.execute(text("""
                INSERT INTO analyst_segments
                    (id, owner_id, project_id, first_client_id, project_version, criteria_fingerprint,
                     workforce_fingerprint, expires_at, predecessor_id, lease_token, lease_until)
                VALUES (:id, 999, 999, gen_random_uuid(), 1, repeat('a',64), repeat('b',64),
                        clock_timestamp() + :lifetime * interval '1 second', :previous, :token,
                        CASE WHEN CAST(:token AS uuid) IS NOT NULL THEN clock_timestamp() + interval '2 minutes' END)
            """), {"id": key, "previous": previous, "lifetime": lifetime, "token": uuid4() if leased else None})
        db.execute(text("""
            INSERT INTO analyst_operation_receipts (segment_id, kind, operation_id, metadata, response)
            SELECT id, 'continuation', gen_random_uuid(), :payload, :payload
            FROM analyst_segments WHERE id IN (:sealed, :predecessor)
        """), {"sealed": sealed, "predecessor": predecessor, "payload": b"disposable fixture"})

    first, second = run("cleanup"), run("cleanup")
    assert first.returncode == second.returncode == 0, (first.stderr, second.stderr)
    assert '"segments_deleted": 32' in first.stderr
    assert '"segments_deleted": 2' in second.stderr
    with engine.connect() as db:
        segments = set(db.scalars(text("SELECT id FROM analyst_segments WHERE owner_id=999")))
        assert segments == {active, sealed, successor}
        assert set(db.scalars(text("SELECT segment_id FROM analyst_operation_receipts WHERE segment_id IN (:sealed, :expired)"),
                              {"sealed": sealed, "expired": predecessor})) == {sealed}
