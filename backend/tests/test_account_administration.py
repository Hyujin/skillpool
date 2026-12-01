import csv
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO, StringIO
import os
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.main import app
from app.modules.auth.bootstrap import bootstrap_administrator
from app.modules.auth import administration, bootstrap, imports, seed_hr
from app.modules.auth.router import get_db, password_hash
from app.shared.models import Base, Employee, Skill

BASE = "/administration/accounts"
PASSWORD = "Disposable test passphrase!"


def auth(person):
    return {"Authorization": f"Bearer {create_access_token(person.id)}"}


def account(db, role, email, active=True):
    person = Employee(full_name="Fictional User", email=email, role=role, is_active=active, hashed_password="unused")
    db.add(person)
    db.flush()
    return person


def post(client, path, headers, data, status):
    result = client.post(path, headers=headers, json=data)
    assert result.status_code == status, result.text
    return result.json() if result.content else None


def preview(client, headers, content, kind="csv", status=200):
    response = client.post(f"{BASE}/import/preview?format={kind}", content=content, headers=headers)
    assert response.status_code == status, response.text
    return response.json()


def confirm(client, headers, content, token, kind="csv", status=200):
    response = client.post(f"{BASE}/import/confirm?format={kind}", content=content,
                           headers={**headers, "X-Import-Confirmation": token})
    assert response.status_code == status, response.text
    return response.json()


def test_manual_authorization_validation_and_activation(client, db_session, administrator_headers):
    form = {"full_name": "  Nguyễn 光  ", "email": "Case@Example.com", "role": "manager"}
    manager = account(db_session, "manager", "manager-blocked@example.com")
    employee = account(db_session, "employee", "employee-blocked@example.com")
    inactive = account(db_session, "admin", "inactive-admin@example.com", False)
    post(client, BASE, {}, form, 401)
    for person in (manager, employee, inactive):
        assert client.get(BASE, headers=auth(person)).status_code == 403
        post(client, BASE, auth(person), form, 403)
        preview(client, auth(person), b"full_name,email", status=403)
    assert post(client, BASE, auth(inactive), form, 403)["detail"]["code"] == "ACCOUNT_INACTIVE"
    post(client, BASE, administrator_headers, {**form, "full_name": "    "}, 422)
    post(client, BASE, administrator_headers, {**form, "role": "unsupported"}, 422)
    post(client, BASE, administrator_headers, {**form, "role": "admin"}, 422)
    post(client, BASE, administrator_headers, {**form, "role": "admin", "confirm_administrator": True,
                                              "email": "approved-admin@example.com"}, 201)
    result = post(client, BASE, administrator_headers, form, 201)
    post(client, BASE, administrator_headers, {**form, "email": "case@example.com"}, 409)
    profile = client.get(BASE + "?q=case@example.com", headers=administrator_headers).json()["accounts"][0]
    assert profile == {"id": result["id"], "full_name": "Nguyễn 光", "email": "case@example.com",
                       "role": "manager", "is_active": False, "pending_activation": True}
    post(client, "/auth/login", {}, {"email": profile["email"], "password": PASSWORD}, 401)
    renewed = post(client, f"{BASE}/{result['id']}/activation", administrator_headers, None, 200)
    post(client, "/auth/activate", {}, {"token": result["activation_token"], "password": PASSWORD}, 400)
    post(client, "/auth/activate", {}, {"token": renewed["activation_token"], "password": PASSWORD}, 204)
    post(client, "/auth/activate", {}, {"token": renewed["activation_token"], "password": PASSWORD}, 400)
    login = post(client, "/auth/login", {}, {"email": profile["email"], "password": PASSWORD}, 200)
    assert login["employee"]["role"] == "manager" and "hashed_password" not in login["employee"]
    h = {"Authorization": "Bearer " + login["access_token"]}
    assert client.get("/manager/projects", headers=h).status_code == 200
    assert client.get(BASE, headers=h).status_code == 403
    inactive_account = post(client, BASE, administrator_headers, {**form, "email": "never-active@example.com",
                                                                  "role": "employee", "is_active": False}, 201)
    post(client, "/auth/activate", {}, {"token": inactive_account["activation_token"], "password": PASSWORD}, 204)
    assert post(client, "/auth/login", {}, {"email": inactive_account["email"], "password": PASSWORD},
                403)["detail"]["code"] == "ACCOUNT_INACTIVE"
    expiring = post(client, BASE, administrator_headers, {**form, "email": "expires@example.com"}, 201)
    db_session.execute(text("UPDATE account_activations SET expires_at='2000-01-01' WHERE employee_id=:id"),
                       {"id": expiring["id"]})
    post(client, "/auth/activate", {}, {"token": expiring["activation_token"], "password": PASSWORD}, 400)
    malformed = client.post("/auth/activate", json={"token": "invalid", "password": "zz!p"})
    assert malformed.status_code == 422 and "zz!p" not in malformed.text


def test_hr_activation_and_role_boundaries(client, administrator_headers):
    form = {"full_name": "Fictional HR", "email": "personnel@example.com", "role": "hr"}
    result = post(client, BASE, administrator_headers, form, 201)
    post(client, "/auth/login", {}, {"email": form["email"], "password": PASSWORD}, 401)
    activation = {"token": result["activation_token"], "password": PASSWORD}
    post(client, "/auth/activate", {}, activation, 204)
    post(client, "/auth/activate", {}, activation, 400)
    login = post(client, "/auth/login", {}, {"email": form["email"], "password": PASSWORD}, 200)
    assert login["employee"]["role"] == "hr"
    headers = {"Authorization": f"Bearer {login['access_token']}"}
    assert client.get("/auth/me", headers=headers).json()["role"] == "hr"
    assert client.get("/employees/me/profile", headers=headers).status_code == 200
    assert client.get("/manager/projects", headers=headers).status_code == 403
    assert client.get("/performance/administration/cycles", headers=headers).status_code == 403
    assert client.get(BASE, headers=headers).status_code == 403
    post(client, BASE, headers, form, 403)


def test_hr_seed_is_idempotent_and_refuses_live_targets(client, db_session, test_database, monkeypatch, tmp_path):
    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("HR seed requires a disposable PostgreSQL server on a separate port.")
    monkeypatch.setattr(seed_hr, "DATABASE_URL", test_database.url)
    monkeypatch.setenv("SKILLPOOL_ENVIRONMENT", "development")
    path = tmp_path / "activation.txt"
    with pytest.raises(ValueError, match="explicit local development"):
        seed_hr.seed_hr_account(db_session, "teyvatcore_test", path)
    monkeypatch.setenv("SKILLPOOL_SEED_HR", "1")
    with pytest.raises(ValueError, match="disposable"):
        seed_hr.seed_hr_account(db_session, "teyvatcore", path)
    assert seed_hr.seed_hr_account(db_session, "teyvatcore_test", path)
    code = path.read_text().strip()
    assert not seed_hr.seed_hr_account(db_session, "teyvatcore_test", path)
    assert path.read_text().strip() == code
    post(client, "/auth/activate", {}, {"token": code, "password": PASSWORD}, 204)
    assert not seed_hr.seed_hr_account(db_session, "teyvatcore_test", tmp_path / "second.txt")
    assert not (tmp_path / "second.txt").exists()
    assert db_session.scalar(select(func.count()).select_from(Employee).where(Employee.email == seed_hr.HR_FIXTURE_EMAIL)) == 1


def test_numbered_account_pages_return_filtered_total(client, db_session, administrator_headers):
    for index in range(12):
        account(db_session, "employee", f"numbered-{index:02}@example.com")
    first = client.get(BASE + "?q=numbered-&page=1&limit=10", headers=administrator_headers)
    last = client.get(BASE + "?q=numbered-&page=10&limit=10", headers=administrator_headers)
    assert first.status_code == last.status_code == 200
    assert (first.json()["page"], first.json()["total"], len(first.json()["accounts"])) == (1, 12, 10)
    assert (last.json()["page"], last.json()["total"], len(last.json()["accounts"])) == (2, 12, 2)
    assert first.json()["accounts"][-1]["id"] < last.json()["accounts"][0]["id"]
    empty = client.get(BASE + "?q=missing-fixture&page=2&limit=10", headers=administrator_headers).json()
    assert (empty["page"], empty["total"], empty["accounts"]) == (1, 0, [])
    legacy = client.get(BASE + "?q=numbered-&limit=10", headers=administrator_headers).json()
    assert legacy["next_after"] == first.json()["accounts"][-1]["id"]
    assert client.get(BASE + "?page=1&limit=10").status_code == 401


def workbook(formula=False):
    out = BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with ZipFile(out, "w") as book:
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet r:id="rId1"/></sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        cell = '<f>1+2</f><v>3</v>' if formula else '<is><t>Workbook Employee</t></is>'
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>'
                      '<row r="1"><c r="A1" t="inlineStr"><is><t>full_name</t></is></c>'
                      '<c r="B1" t="inlineStr"><is><t>email</t></is></c></row>'
                      f'<row r="2"><c r="A2" t="inlineStr">{cell}</c>'
                      '<c r="B2" t="inlineStr"><is><t>workbook@example.com</t></is></c></row>'
                      '</sheetData></worksheet>')
    return out.getvalue()


def test_import_validates_and_rechecks_file_identity(client, db_session, administrator_headers):
    account(db_session, "employee", "existing@example.com")
    second_admin = account(db_session, "admin", "different-admin@example.com")
    content = (b"full_name,email,role,is_active\nValid,staff@example.com,,true\n"
               b"Existing,existing@example.com,employee,true\nDuplicate,dup@example.com,,\n"
               b"Duplicate Two,DUP@example.com,,\nInvalid,hr@example.com,hr,true\n"
               b"Administrator,elevated@example.com,admin,true\n=1+1,formula@example.com,,\n")
    assert client.get(BASE + "/import/template", headers=administrator_headers).status_code == 200
    for raw, kind, error in ((b"name,email\nA,a@example.com", "csv", 422),
                             (b"garbage", "xlsx", 422), (workbook(True), "xlsx", 422),
                             (b"x" * (2 * 1024 * 1024 + 1), "csv", 413)):
        preview(client, administrator_headers, raw, kind, error)
    reviewed = preview(client, administrator_headers, content)
    assert reviewed["counts"] == {"valid": 1, "invalid": 3, "conflict": 3}
    assert db_session.scalar(select(Employee).where(Employee.email == "staff@example.com")) is None
    confirm(client, administrator_headers, content + b"\n", reviewed["confirmation"], status=409)
    confirm(client, auth(second_admin), content, reviewed["confirmation"], status=409)
    result = confirm(client, administrator_headers, content, reviewed["confirmation"])
    assert (result["created"], result["skipped"]) == (1, 6)
    assert confirm(client, administrator_headers, content, reviewed["confirmation"])["created"] == 0
    selected = workbook()
    reviewed = preview(client, administrator_headers, selected, "xlsx")
    assert confirm(client, administrator_headers, selected, reviewed["confirmation"], "xlsx")["created"] == 1
    late = b"full_name,email\nLate Conflict,late@example.com\n"
    seal = preview(client, administrator_headers, late)["confirmation"]
    account(db_session, "employee", "late@example.com")
    assert confirm(client, administrator_headers, late, seal)["counts"]["conflict"] == 1
    activation = result["activations"][0]
    post(client, "/auth/activate", {}, {"token": activation["activation_token"], "password": PASSWORD}, 204)
    manager = account(db_session, "manager", "directory-manager@example.com")
    directory = client.get("/manager/employees?q=Valid", headers=auth(manager))
    assert directory.status_code == 200
    assert any(row["employee_id"] == activation["id"] for row in directory.json())


def test_synthetic_export_and_500_row_import(client, db_session, administrator_headers, monkeypatch):
    monkeypatch.setenv("SKILLPOOL_ENVIRONMENT", "production")
    assert client.get(BASE + "/synthetic", headers=administrator_headers).status_code == 403
    monkeypatch.setenv("SKILLPOOL_ENVIRONMENT", "development")
    db_session.add(Skill(name="Synthetic test skill", category="Fixture"))
    db_session.flush()
    baseline = db_session.scalar(select(func.count()).select_from(Employee))
    for count in (100, 250, 500):
        generated = client.get(f"{BASE}/synthetic?count={count}", headers=administrator_headers)
        assert generated.status_code == 200
        csv_rows = list(csv.DictReader(StringIO(generated.text)))
        assert len({row["email"] for row in csv_rows}) == count
        assert all("[SYNTHETIC " in row["full_name"] for row in csv_rows)
    reviewed = preview(client, administrator_headers, generated.content)
    assert reviewed["counts"]["valid"] == 500
    assert db_session.scalar(select(func.count()).select_from(Employee)) == baseline
    result = confirm(client, administrator_headers, generated.content, reviewed["confirmation"])
    assert result["created"] == 500 and len({row["activation_token"] for row in result["activations"]}) == 500
    assert db_session.scalar(text("""
        SELECT count(*) FROM employees e JOIN employee_employment h ON h.employee_id=e.id
        JOIN employee_skills s ON s.employee_id=e.id WHERE e.email LIKE '%@synthetic.skillpool.example.com'
    """)) == 500
    assert db_session.scalar(text("""
        SELECT count(*) FROM certifications c JOIN employees e ON e.id=c.employee_id
        WHERE e.email LIKE '%@synthetic.skillpool.example.com'
    """)) == 0


def test_confirmation_cannot_expand_preview_approval(client, db_session, administrator_headers, monkeypatch):
    initial = account(db_session, "employee", "initial-conflict@example.com")
    raw = (b"full_name,email\nConflict,initial-conflict@example.com\n"
           b"Approved,approved@example.com\nLost Approval,lost@example.com\n")
    seal = preview(client, administrator_headers, raw)["confirmation"]
    clock = imports.time.time()
    with monkeypatch.context() as patch:
        patch.setattr(imports, "time", SimpleNamespace(time=lambda: clock + 901))
        confirm(client, administrator_headers, raw, seal, status=409)
    with monkeypatch.context() as patch:
        patch.setattr(imports, "IMPORT_POLICY", "new-test-validation-policy")
        confirm(client, administrator_headers, raw, seal, status=409)
    parts = seal.split(".")
    parts[1] = "7"
    confirm(client, administrator_headers, raw, ".".join(parts), status=409)

    initial.email = "renamed@example.com"
    db_session.flush()
    account(db_session, "employee", "lost@example.com")
    result = confirm(client, administrator_headers, raw, seal)
    assert result["created"] == 1
    assert [row["status"] for row in result["rows"]] == ["not_approved", "created", "conflict"]
    assert db_session.scalar(select(Employee).where(Employee.email == "initial-conflict@example.com")) is None
    assert confirm(client, administrator_headers, raw, seal)["created"] == 0
    new_seal = preview(client, administrator_headers, raw)["confirmation"]
    assert confirm(client, administrator_headers, raw, new_seal)["created"] == 1


def test_import_rolls_back_after_staging_an_account_and_activation(client, db_session, administrator_headers):
    raw = b"full_name,email\nFirst,aaa@example.com\nFails,zzz@example.com\n"
    seal = preview(client, administrator_headers, raw)["confirmation"]
    db_session.execute(text("""
        ALTER TABLE employees ADD CONSTRAINT audit_import_failure CHECK (email <> 'zzz@example.com')
    """))
    db_session.commit()
    before = db_session.scalar(text("SELECT count(*) FROM account_activations"))
    confirm(client, administrator_headers, raw, seal, status=503)
    assert db_session.scalar(text("SELECT count(*) FROM account_activations")) == before
    assert not db_session.scalars(select(Employee).where(Employee.email.in_(("aaa@example.com", "zzz@example.com")))).all()


def test_confirmation_skips_a_newly_invalid_approved_row(client, administrator_headers, monkeypatch):
    raw = (b"full_name,email\nStill Eligible,eligible@example.com\nNow Ineligible,ineligible@example.com\n"
           b"Previously Invalid,previously-invalid@example.com\n")
    inspect = administration.inspect_rows

    def with_ineligible_row(index):
        def revalidate(*args):
            results = inspect(*args)
            results[index][0].update(status="invalid", message="Fails a current eligibility check.")
            return results
        return revalidate

    monkeypatch.setattr(administration, "inspect_rows", with_ineligible_row(2))
    seal = preview(client, administrator_headers, raw)["confirmation"]
    monkeypatch.setattr(administration, "inspect_rows", with_ineligible_row(1))
    result = confirm(client, administrator_headers, raw, seal)
    assert [row["status"] for row in result["rows"]] == ["created", "invalid", "not_approved"]
    assert [row["email"] for row in result["activations"]] == ["eligible@example.com"]


def test_external_xlsx_and_normalized_unicode_login(client, administrator_headers):
    # Generated by XlsxWriter 3.2.3, using shared strings and native Excel booleans.
    raw = (Path(__file__).parent / "fixtures" / "accounts-xlsxwriter.xlsx").read_bytes()
    reviewed = preview(client, administrator_headers, raw, "xlsx")
    assert [(row["role"], row["is_active"]) for row in reviewed["rows"]] == [("employee", True), ("manager", False)]
    result = confirm(client, administrator_headers, raw, reviewed["confirmation"], "xlsx")
    [unicode_account] = [entry for entry in result["activations"] if entry["email"].startswith("ren")]
    alternate = "RENE\u0301E@FIXTURE.EXAMPLE.COM"
    post(client, BASE, administrator_headers, {"full_name": "Duplicate", "email": alternate}, 409)
    invalid = post(client, BASE, administrator_headers, {"full_name": "Invalid", "email": "not an email"}, 422)
    assert invalid["detail"][0]["loc"][-1] == "email"
    duplicate_csv = ("full_name,email\nDuplicate Unicode," + alternate + "\n").encode("utf-8")
    assert preview(client, administrator_headers, duplicate_csv)["counts"]["conflict"] == 1
    post(client, "/auth/activate", {}, {"token": unicode_account["activation_token"], "password": PASSWORD}, 204)
    login = post(client, "/auth/login", {}, {"email": alternate, "password": PASSWORD}, 200)
    assert login["employee"]["email"] == "ren\u00e9e@fixture.example.com"


def configure_bootstrap(monkeypatch, *, email="boot-admin@example.com"):
    monkeypatch.setenv("SKILLPOOL_ENVIRONMENT", "development")
    monkeypatch.setenv("SKILLPOOL_BOOTSTRAP_ADMIN", "1")
    monkeypatch.setenv("SKILLPOOL_BOOTSTRAP_ADMIN_NAME", "Development Administrator")
    monkeypatch.setenv("SKILLPOOL_BOOTSTRAP_ADMIN_EMAIL", email)
    monkeypatch.setenv("SKILLPOOL_BOOTSTRAP_ADMIN_PASSWORD", PASSWORD)


def test_bootstrap_initialization_and_conflict(db_session, monkeypatch):
    configure_bootstrap(monkeypatch)
    monkeypatch.setenv("SKILLPOOL_ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="explicit local development"):
        bootstrap_administrator(db_session, "teyvatcore_test")
    configure_bootstrap(monkeypatch)
    monkeypatch.delenv("SKILLPOOL_BOOTSTRAP_ADMIN_PASSWORD")
    with pytest.raises(ValueError, match="Set a valid bootstrap"):
        bootstrap_administrator(db_session, "teyvatcore_test")
    configure_bootstrap(monkeypatch)
    assert bootstrap_administrator(db_session, "teyvatcore_test") is True
    monkeypatch.setenv("SKILLPOOL_BOOTSTRAP_ADMIN_PASSWORD", "A different passphrase!")
    assert bootstrap_administrator(db_session, "teyvatcore_test") is False
    existing = db_session.scalar(select(Employee).where(Employee.email == "boot-admin@example.com"))
    assert password_hash.verify(PASSWORD, existing.hashed_password)
    configure_bootstrap(monkeypatch, email="second-bootstrap@example.com")
    with pytest.raises(ValueError, match="already exists"):
        bootstrap_administrator(db_session, "teyvatcore_test")
    configure_bootstrap(monkeypatch, email="bootstrap-conflict@example.com")
    conflict = account(db_session, "employee", "bootstrap-conflict@example.com")
    with pytest.raises(ValueError, match="conflicts"):
        bootstrap_administrator(db_session, "teyvatcore_test")
    assert conflict.role == "employee" and conflict.hashed_password == "unused"


@pytest.mark.parametrize("setting", [None, "teyvatcore_test"])
def test_bootstrap_refuses_protected_target_before_connecting(monkeypatch, setting):
    configure_bootstrap(monkeypatch)
    monkeypatch.setattr(bootstrap, "DATABASE_URL", SimpleNamespace(database="teyvatcore"))
    if setting is not None:
        monkeypatch.setenv("SKILLPOOL_BOOTSTRAP_PROTECTED_DATABASE", setting)
    else:
        monkeypatch.delenv("SKILLPOOL_BOOTSTRAP_PROTECTED_DATABASE", raising=False)
    with pytest.raises(ValueError, match="target-specific authorization"):
        bootstrap_administrator(None, "teyvatcore")


def test_concurrent_import_activation_and_bootstrap(test_database, monkeypatch):
    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires two connections to a disposable PostgreSQL server.")
    assert test_database.url.database == "teyvatcore_test" and test_database.url.port not in {5432, 5433}
    configure_bootstrap(monkeypatch, email="concurrent-admin@example.com")

    def parallel(fn):
        barrier = Barrier(2)

        def call():
            barrier.wait(timeout=10)
            return fn()

        with ThreadPoolExecutor(max_workers=2) as executor:
            tasks = [executor.submit(call) for _ in range(2)]
            return sorted(task.result(timeout=30) for task in tasks)

    def bootstrap():
        with Session(test_database) as db:
            return bootstrap_administrator(db, "teyvatcore_test")

    assert parallel(bootstrap) == [False, True]
    with Session(test_database) as db:
        admin_headers = auth(db.scalar(select(Employee).where(Employee.email == "concurrent-admin@example.com")))

    def isolated():
        with Session(test_database) as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated)
    with TestClient(app) as api:
        data = b"full_name,email\nConcurrent Employee,concurrent-staff@example.com\n"
        seal = preview(api, admin_headers, data)["confirmation"]
        def import_once():
            report = confirm(api, admin_headers, data, seal)
            return report["created"], report["activations"][0]["activation_token"] if report["created"] else ""
        results = parallel(import_once)
        assert [count for count, _ in results] == [0, 1]
        token = results[1][1]
        assert parallel(lambda: api.post("/auth/activate", json={"token": token, "password": PASSWORD}).status_code) == [204, 400]


def test_activation_migration_upgrades_existing_accounts(test_database):
    if os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        pytest.skip("Requires a separate database on disposable PostgreSQL.")
    assert test_database.url.database == "teyvatcore_test" and test_database.url.port not in {5432, 5433}
    name = "teyvatcore_accounts_" + uuid4().hex
    with test_database.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(test_database.url.set(database=name))
    try:
        Base.metadata.create_all(engine)
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO employees(email,full_name,role,is_active,hashed_password)
                VALUES ('legacy@example.com','Legacy Manager','manager',true,:hash)
            """), {"hash": password_hash.hash(PASSWORD)})
        migration = (Path(__file__).resolve().parents[1] / "migrations" / "013_account_activation.sql").read_text()
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            before = db.scalar(text("SELECT to_jsonb(e) FROM employees e"))
            assert db.scalar(text("SELECT to_regclass('public.account_activations')")) is None
            for _ in range(2):
                db.exec_driver_sql(migration, execution_options={"no_parameters": True})
            assert db.scalar(text("SELECT to_jsonb(e) FROM employees e")) == before
            assert db.scalar(text("SELECT count(*) FROM account_activations")) == 0
            assert password_hash.verify(PASSWORD, before["hashed_password"])
    finally:
        engine.dispose()
