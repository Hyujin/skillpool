"""Bounded spreadsheet reading and administrator-bound import confirmation."""

import csv
import hashlib
import hmac
import io
import json
import os
import posixpath
import re
import time
from collections import Counter
from datetime import date, timedelta
from secrets import token_hex
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, select, text

from app.core.database import DATABASE_URL
from app.core.security import SECRET_KEY
from app.modules.auth.accounts import AccountInput, SYNTHETIC_DOMAIN, email_key
from app.shared.models import Employee
from dev_seed.dataset import NAMES

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
IMPORT_POLICY = "account-import-v2"
CONFIRMATION_LENGTH = 400
HEADERS = ("full_name", "email", "role", "is_active")
TITLES = ("Frontend Engineer", "Backend Engineer", "QA Engineer", "Platform Engineer", "Data Analyst")
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
EMAIL = TypeAdapter(EmailStr)


def development_enabled():
    return os.getenv("SKILLPOOL_ENVIRONMENT") == "development" and DATABASE_URL.host in {"127.0.0.1", "::1"}


def xml_part(book, path):
    data = book.read(path).decode("utf-8-sig")
    if "<!DOCTYPE" in data or "<!ENTITY" in data:
        raise ValueError("XML definitions are not allowed.")
    return ET.fromstring(data)


def xlsx_rows(raw):
    with ZipFile(io.BytesIO(raw)) as book:
        entries = book.infolist()
        if (len(entries) > 100 or len({entry.filename for entry in entries}) != len(entries)
                or sum(entry.file_size for entry in entries) > 8 * MAX_BYTES
                or any(entry.file_size > 4 * MAX_BYTES or entry.flag_bits & 1 or
                       entry.filename.startswith("/") or ".." in entry.filename.split("/") or
                       "\\" in entry.filename or "vbaproject" in entry.filename.lower() or
                       "/externallinks/" in entry.filename.lower() for entry in entries)):
            raise ValueError("Unsupported workbook contents.")
        workbook = xml_part(book, "xl/workbook.xml")
        sheets = workbook.findall(f"{SHEET}sheets/{SHEET}sheet")
        if len(sheets) != 1:
            raise ValueError("Use exactly one worksheet.")
        relations = xml_part(book, "xl/_rels/workbook.xml.rels")
        relation = next((item for item in relations if item.get("Id") == sheets[0].get(REL)), None)
        if relation is None or relation.get("TargetMode") == "External":
            raise ValueError("Invalid worksheet reference.")
        target = relation.get("Target", "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
        if not re.fullmatch(r"xl/worksheets/[a-zA-Z0-9_-]+\.xml", path):
            raise ValueError("Invalid worksheet reference.")
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            strings = ["".join(part.text or "" for part in node.iter(SHEET + "t"))
                       for node in xml_part(book, "xl/sharedStrings.xml").findall(SHEET + "si")]
        worksheet = xml_part(book, path)
        for position, row in enumerate(worksheet.findall(f"{SHEET}sheetData/{SHEET}row"), 1):
            columns = {}
            for cell in row.findall(SHEET + "c"):
                if cell.find(SHEET + "f") is not None:
                    raise ValueError("Spreadsheet formulas are not allowed.")
                ref = re.fullmatch(r"([A-Z])([1-9][0-9]{0,6})", cell.get("r", ""))
                if ref is None:
                    raise ValueError("Unexpected worksheet column.")
                index = ord(ref[1]) - ord("A")
                if index in columns:
                    raise ValueError("Duplicate worksheet cell.")
                value = cell.findtext(SHEET + "v", default="")
                kind = cell.get("t", "n")
                if kind == "s":
                    offset = int(value)
                    if not 0 <= offset < len(strings):
                        raise ValueError("Invalid worksheet text reference.")
                    value = strings[offset]
                elif kind == "inlineStr":
                    value = "".join(part.text or "" for part in cell.iter(SHEET + "t"))
                elif kind == "b":
                    if value not in {"0", "1"}:
                        raise ValueError("Invalid worksheet boolean.")
                    value = "true" if value == "1" else "false"
                elif kind not in {"n", "str"}:
                    raise ValueError("Unsupported worksheet cell type.")
                columns[index] = value
            yield int(row.get("r", position)), [columns.get(i, "") for i in range(max(columns, default=-1) + 1)]


def parse_sheet(kind, raw):
    try:
        source = (enumerate(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True), 1)
                  if kind == "csv" else xlsx_rows(raw))
        parsed = []
        for number, cells in source:
            if len(parsed) > MAX_ROWS or number > MAX_ROWS + 1:
                raise ValueError("The file exceeds the 1,000-row import limit.")
            if not parsed or any(cell.strip() for cell in cells):
                parsed.append((number, [cell.strip() for cell in cells]))
        if not parsed:
            raise ValueError("Provide a header row and at least one account.")
        headers = parsed[0][1]
        if not {"full_name", "email"} <= set(headers) or set(headers) - set(HEADERS) or len(set(headers)) != len(headers):
            raise ValueError("Invalid headers. Use full_name, email, and optionally role and is_active.")
        if len(parsed) < 2:
            raise ValueError("Provide at least one account.")
        return headers, parsed[1:]
    except (UnicodeError, csv.Error, BadZipFile, ET.ParseError, KeyError, RuntimeError, NotImplementedError, ValueError):
        raise HTTPException(422, "Invalid or unsupported import file. Use the template, plain values, and at most 1,000 rows.") from None


def inspect_rows(db, kind, raw):
    headers, records = parse_sheet(kind, raw)
    email_column = headers.index("email")
    addresses = Counter()
    for _, cells in records:
        if len(cells) > email_column:
            try:
                addresses[email_key(EMAIL.validate_python(cells[email_column]))] += 1
            except ValidationError:
                continue
    conflicts = set(db.scalars(select(func.lower(Employee.email)).where(func.lower(Employee.email).in_(addresses))))
    results = []
    for number, cells in records:
        values = dict(zip(headers, cells))
        email = values.get("email", "")
        outcome = {"row": number, "email": email[:255], "status": "invalid", "message": ""}
        account = None
        if len(cells) > len(headers) and any(cells[len(headers):]):
            outcome["message"] = "Unexpected columns."
        elif any(value.startswith(("=", "+", "-", "@")) for value in cells):
            outcome["message"] = "Formula-like cell values are not allowed."
        elif values.get("is_active", "").lower() not in {"", "true", "false"}:
            outcome["message"] = "Use true or false for is_active."
        else:
            try:
                account = AccountInput(full_name=values.get("full_name", ""), email=email,
                                       role=values.get("role") or "employee",
                                       is_active=values.get("is_active", "").lower() != "false")
            except ValidationError as error:
                fields = ", ".join(str(issue["loc"][0]) for issue in error.errors(include_input=False))
                outcome["message"] = f"Check {fields}."
            if account:
                key = email_key(account.email)
                if account.role == "admin":
                    outcome["message"] = "Create administrators individually with explicit confirmation."
                elif account.role == "hr":
                    outcome["message"] = "Create HR accounts individually in Administration."
                elif key.endswith("@" + SYNTHETIC_DOMAIN) and (not development_enabled() or account.role != "employee"):
                    outcome["message"] = "Synthetic accounts are employee-only and require local development mode."
                elif addresses[key] > 1:
                    outcome.update(status="conflict", message="Duplicate email in this file.")
                elif key in conflicts:
                    outcome.update(status="conflict", message="An account with this email already exists.")
                else:
                    outcome.update(status="valid", full_name=account.full_name, role=account.role,
                                   is_active=account.is_active, email=key)
        results.append((outcome, account))
    return results


def signature(kind, raw, actor_id, claim):
    scope = f"skillpool-account-import:{IMPORT_POLICY}:{int(development_enabled())}:{actor_id}:{kind}:" \
            f"{hashlib.sha256(raw).hexdigest()}:{claim}"
    return hmac.new(SECRET_KEY.encode(), scope.encode(), "sha256").hexdigest()


def approved_content(results, positions):
    return [
        (position, row["row"], email_key(account.email), account.full_name, account.role, account.is_active)
        for position, (row, account) in enumerate(results) if position in positions and account is not None
    ]


def approval_digest(content):
    return hashlib.sha256(json.dumps(content, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def issue_confirmation(kind, raw, actor_id, results):
    positions = {index for index, (row, _) in enumerate(results) if row["status"] == "valid"}
    mask = sum(1 << index for index in positions)
    claim = f"{int(time.time()) + 900}.{mask:x}.{approval_digest(approved_content(results, positions))}"
    return f"{claim}.{signature(kind, raw, actor_id, claim)}"


def verify_confirmation(kind, raw, actor_id, token):
    match = re.fullmatch(r"(\d{1,12})\.([a-f0-9]{1,250})\.([a-f0-9]{64})\.([a-f0-9]{64})", token or "")
    if not match or int(match[1]) <= time.time() or not hmac.compare_digest(
            match[4], signature(kind, raw, actor_id, token.rsplit(".", 1)[0])):
        raise HTTPException(409, "Import confirmation is invalid or expired. Preview the original file again.")
    mask = int(match[2], 16)
    return {index for index in range(mask.bit_length()) if mask & (1 << index)}, match[3]


def enforce_approval(results, positions, expected_digest):
    content = approved_content(results, positions)
    if len(content) != len(positions) or not hmac.compare_digest(approval_digest(content), expected_digest):
        raise HTTPException(409, "Approved row content has changed. Preview the file again.")
    for index, (row, _) in enumerate(results):
        if row["status"] == "valid" and index not in positions:
            row.update(status="not_approved", message="This row was not approved in the preview. Preview again to include it.")


def csv_document(records):
    output = io.StringIO(newline="")
    csv.writer(output).writerows(records)
    return output.getvalue()


def synthetic_document(count):
    batch = token_hex(8)
    return csv_document([HEADERS, *((f"{NAMES[i % len(NAMES)].split()[0]} "
                f"{NAMES[(i * 7 + i // len(NAMES)) % len(NAMES)].split()[-1]} [SYNTHETIC {i+1}]",
                f"staff-{batch}-{i+1}@{SYNTHETIC_DOMAIN}", "employee", "true") for i in range(count))])


def synthetic_facts(email, skill_ids):
    index = int.from_bytes(hashlib.sha256(email.encode()).digest()[:4], "big")
    levels = ("JUNIOR", "MID", "SENIOR", "LEAD")
    level = index % len(levels)
    return {"job_title": TITLES[index % len(TITLES)], "hire_date": (date.today() - timedelta(days=90 + index % 1800)).isoformat(),
            "seniority": levels[level], "work_arrangement": ("REMOTE", "HYBRID", "ONSITE")[index % 3],
            "skill_id": skill_ids[index % len(skill_ids)] if skill_ids else None,
            "proficiency": ("Beginner", "Intermediate", "Advanced", "Expert")[level], "experience": 1 + level * 2}


def ensure_synthetic_titles(db):
    for title in sorted(TITLES):
        db.execute(text("INSERT INTO job_titles(title) VALUES (:title) ON CONFLICT(title) DO NOTHING"), {"title": title})
