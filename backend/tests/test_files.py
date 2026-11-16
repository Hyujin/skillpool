# [START] FILES-TEST-SETUP

import pytest


@pytest.fixture(autouse=True)
def isolate_files_storage(isolated_upload_dir):
    """Automatically isolate file storage for every Files API test."""
    return isolated_upload_dir


# [END] FILES-TEST-SETUP

# [START] FILES-STORAGE-ISOLATION-VERIFY

def test_upload_storage_is_isolated(isolated_upload_dir):
    from app.modules.files import router as files_router

    assert files_router.UPLOAD_DIR == isolated_upload_dir
    assert isolated_upload_dir.exists()

    assert isolated_upload_dir != (
        files_router.Path(files_router.__file__).resolve().parent / "uploads"
    )

# [END] FILES-STORAGE-ISOLATION-VERIFY

# [START] FILES-FUNCTIONAL-TESTS

@pytest.fixture
def authenticated_client(client):
    email = "pytest.files@example.com"
    password = "TestPassword123!"

    registered = client.post(
        "/auth/register",
        json={
            "email": email,
            "full_name": "Files Test Employee",
            "password": password,
        },
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post(
        "/auth/login",
        json={
            "email": email,
            "password": password,
        },
    )
    assert logged_in.status_code == 200, logged_in.text

    return client, {
        "Authorization": f"Bearer {logged_in.json()['access_token']}"
    }


@pytest.fixture
def png_content():
    """Small PNG sample for testing file storage."""
    import base64

    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
        "AAAAC0lEQVR42mP8/x8AAwMCAO+/lXcAAAAASUVORK5CYII="
    )


def test_upload_file(authenticated_client, png_content):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("test.png", png_content, "image/png")},
    )

    assert response.status_code == 201, response.text

    data = response.json()
    assert data["kind"] == "other"
    assert data["original_filename"] == "test.png"
    assert data["content_type"] == "image/png"
    assert data["size_bytes"] == len(png_content)
    assert isinstance(data["id"], int)


def test_list_uploaded_files(authenticated_client, png_content):
    client, headers = authenticated_client

    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("test.png", png_content, "image/png")},
    )
    assert created.status_code == 201, created.text

    response = client.get(
        "/employees/me/files",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert len(response.json()) == 1
    assert response.json()[0]["id"] == created.json()["id"]


def test_download_file(authenticated_client, png_content):
    client, headers = authenticated_client

    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("test.png", png_content, "image/png")},
    )
    assert created.status_code == 201, created.text

    response = client.get(
        f"/employees/me/files/{created.json()['id']}",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.content == png_content
    assert response.headers["content-type"].startswith("image/png")


def test_delete_file(authenticated_client, png_content):
    client, headers = authenticated_client

    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("test.png", png_content, "image/png")},
    )
    assert created.status_code == 201, created.text

    file_id = created.json()["id"]

    deleted = client.delete(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )

    assert deleted.status_code == 204, deleted.text

    listed = client.get("/employees/me/files", headers=headers)
    assert listed.status_code == 200
    assert listed.json() == []

    downloaded = client.get(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )
    assert downloaded.status_code == 404


# [END] FILES-FUNCTIONAL-TESTS

# [START] FILES-AUTHORIZATION-TESTS

def test_prevent_cross_employee_file_access(
    authenticated_client,
    png_content,
):
    client, headers_a = authenticated_client

    created = client.post(
        "/employees/me/files",
        headers=headers_a,
        data={"kind": "other"},
        files={"file": ("private.png", png_content, "image/png")},
    )
    assert created.status_code == 201, created.text

    file_id = created.json()["id"]

    # Register and authenticate Employee B.
    email_b = "pytest.files.attacker@example.com"
    password = "TestPassword123!"

    registered = client.post(
        "/auth/register",
        json={
            "email": email_b,
            "full_name": "Second Files Employee",
            "password": password,
        },
    )
    assert registered.status_code == 201, registered.text

    logged_in = client.post(
        "/auth/login",
        json={"email": email_b, "password": password},
    )
    assert logged_in.status_code == 200, logged_in.text

    headers_b = {
        "Authorization": f"Bearer {logged_in.json()['access_token']}"
    }

    # Employee B cannot list Employee A's files.
    listed = client.get("/employees/me/files", headers=headers_b)
    assert listed.status_code == 200
    assert listed.json() == []

    # Employee B cannot download Employee A's file.
    downloaded = client.get(
        f"/employees/me/files/{file_id}",
        headers=headers_b,
    )
    assert downloaded.status_code == 404, downloaded.text

    # Employee B cannot delete Employee A's file.
    deleted = client.delete(
        f"/employees/me/files/{file_id}",
        headers=headers_b,
    )
    assert deleted.status_code == 404, deleted.text

    # Employee A still owns and can download the file.
    owner_download = client.get(
        f"/employees/me/files/{file_id}",
        headers=headers_a,
    )
    assert owner_download.status_code == 200
    assert owner_download.content == png_content


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/employees/me/files"),
        ("POST", "/employees/me/files"),
        ("GET", "/employees/me/files/1"),
        ("DELETE", "/employees/me/files/1"),
    ],
)
def test_reject_unauthenticated_file_requests(
    client,
    method,
    path,
    png_content,
):
    kwargs = {}

    if method == "POST":
        kwargs = {
            "data": {"kind": "other"},
            "files": {
                "file": ("test.png", png_content, "image/png")
            },
        }

    response = client.request(method, path, **kwargs)

    assert response.status_code == 401, response.text

# [END] FILES-AUTHORIZATION-TESTS

# [START] FILES-UPLOAD-VALIDATION-TESTS

@pytest.mark.parametrize(
    "kind",
    ["avatar", "resume", "certificate", "other"],
)
def test_accept_valid_file_kinds(
    authenticated_client, png_content, kind
):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": kind},
        files={"file": ("valid.png", png_content, "image/png")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["kind"] == kind


@pytest.mark.parametrize(
    "kind",
    ["invalid", "admin", "", "../avatar"],
)
def test_reject_invalid_file_kinds(
    authenticated_client, png_content, kind
):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": kind},
        files={"file": ("test.png", png_content, "image/png")},
    )

    assert response.status_code in (400, 422), response.text


@pytest.mark.parametrize(
    "filename,content,mime",
    [
        ("fake.png", b"not an image", "image/png"),
        ("malware.exe", b"MZ\x90\x00", "application/octet-stream"),
        ("fake.pdf", b"not a PDF", "application/pdf"),
    ],
)
def test_reject_invalid_file_signatures(
    authenticated_client, filename, content, mime
):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": (filename, content, mime)},
    )

    assert response.status_code == 415, response.text


def test_reject_empty_file(authenticated_client):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("empty.png", b"", "image/png")},
    )

    assert response.status_code == 400, response.text


def test_reject_oversized_file(authenticated_client):
    client, headers = authenticated_client

    oversized = (
        b"\x89PNG\r\n\x1a\n"
        + b"A" * (5 * 1024 * 1024)
    )

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("large.png", oversized, "image/png")},
    )

    assert response.status_code == 413, response.text


def test_accept_pdf_resume(authenticated_client):
    client, headers = authenticated_client

    pdf_content = b"%PDF-1.4\nTest PDF content\n%%EOF"

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "resume"},
        files={"file": ("resume.pdf", pdf_content, "application/pdf")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["content_type"] == "application/pdf"


def test_reject_pdf_avatar(authenticated_client):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={
            "file": (
                "avatar.pdf",
                b"%PDF-1.4\nTest\n%%EOF",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 400, response.text


def test_accept_webp_upload(authenticated_client):
    client, headers = authenticated_client

    webp_content = (
        b"RIFF"
        + b"\x10\x00\x00\x00"
        + b"WEBP"
        + b"VP8 "
        + b"\x00\x00\x00\x00"
    )

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("image.webp", webp_content, "image/webp")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["content_type"] == "image/webp"

# [END] FILES-UPLOAD-VALIDATION-TESTS

# [START] FILES-AVATAR-AND-STORAGE-TESTS


def test_avatar_replacement_keeps_only_latest(
    authenticated_client,
    png_content,
    isolated_upload_dir,
):
    client, headers = authenticated_client

    first = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={"file": ("first.png", png_content, "image/png")},
    )
    assert first.status_code == 201, first.text

    first_id = first.json()["id"]

    second = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={"file": ("second.png", png_content, "image/png")},
    )
    assert second.status_code == 201, second.text

    second_id = second.json()["id"]

    assert first_id != second_id

    listed = client.get(
        "/employees/me/files",
        headers=headers,
    )

    assert listed.status_code == 200, listed.text

    avatars = [
        item for item in listed.json()
        if item["kind"] == "avatar"
    ]

    assert len(avatars) == 1
    assert avatars[0]["id"] == second_id
    assert avatars[0]["original_filename"] == "second.png"

    old_download = client.get(
        f"/employees/me/files/{first_id}",
        headers=headers,
    )
    assert old_download.status_code == 404

    new_download = client.get(
        f"/employees/me/files/{second_id}",
        headers=headers,
    )
    assert new_download.status_code == 200
    assert new_download.content == png_content


def test_avatar_replacement_removes_old_physical_file(
    authenticated_client,
    png_content,
    isolated_upload_dir,
):
    client, headers = authenticated_client

    first = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={"file": ("old.png", png_content, "image/png")},
    )
    assert first.status_code == 201, first.text

    old_files = list(isolated_upload_dir.iterdir())
    assert len(old_files) == 1

    old_path = old_files[0]
    assert old_path.exists()

    second = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={"file": ("new.png", png_content, "image/png")},
    )
    assert second.status_code == 201, second.text

    assert not old_path.exists()

    remaining_files = list(isolated_upload_dir.iterdir())

    assert len(remaining_files) == 1
    assert remaining_files[0].read_bytes() == png_content


def test_delete_removes_physical_file(
    authenticated_client,
    png_content,
    isolated_upload_dir,
):
    client, headers = authenticated_client

    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("delete-me.png", png_content, "image/png")},
    )
    assert created.status_code == 201, created.text

    stored_files = list(isolated_upload_dir.iterdir())
    assert len(stored_files) == 1

    stored_path = stored_files[0]
    assert stored_path.exists()

    response = client.delete(
        f"/employees/me/files/{created.json()['id']}",
        headers=headers,
    )

    assert response.status_code == 204, response.text
    assert not stored_path.exists()
    assert list(isolated_upload_dir.iterdir()) == []


def test_reject_repeated_file_deletion(
    authenticated_client,
    png_content,
):
    client, headers = authenticated_client

    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": ("repeat.png", png_content, "image/png")},
    )
    assert created.status_code == 201, created.text

    file_id = created.json()["id"]

    first = client.delete(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )
    assert first.status_code == 204, first.text

    second = client.delete(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )
    assert second.status_code == 404, second.text


def test_rejected_upload_does_not_create_physical_file(
    authenticated_client,
    isolated_upload_dir,
):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={
            "file": (
                "malicious.exe",
                b"MZ\x90\x00INVALID",
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 415, response.text

    assert list(isolated_upload_dir.iterdir()) == []

    listed = client.get(
        "/employees/me/files",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json() == []


# [END] FILES-AVATAR-AND-STORAGE-TESTS

# [START] FILES-DOWNLOAD-INVALID-ID-CASES

@pytest.mark.parametrize(
    "file_id, expected_status",
    [
        ("abc", 422),
        ("-1", 422),
        ("0", 422),
        ("999999999999999999999999999999", 422),
    ],
)

# [END] FILES-DOWNLOAD-INVALID-ID-CASES
def test_download_invalid_file_id(
    authenticated_client,
    file_id,
    expected_status,
):
    client, headers = authenticated_client

    response = client.get(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )

    assert response.status_code == expected_status, response.text


@pytest.mark.parametrize(
    "file_id, expected_status",
    [
        ("abc", 422),
        ("-1", 422),
        ("0", 422),
        ("999999999999999999999999999999", 422),
    ],
)

def test_delete_invalid_file_id(
    authenticated_client,
    file_id,
    expected_status,
):
    client, headers = authenticated_client

    response = client.delete(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )

    assert response.status_code == expected_status, response.text

# [END] FILES-ID-VALIDATION-TESTS

# [START] FILES-FILENAME-SECURITY-TESTS

@pytest.mark.parametrize(
    "filename",
    [
        "../../secret.png",
        "../outside.png",
        r"..\..\secret.png",
        "/tmp/secret.png",
        "normal file (1).png",
    ],
)
def test_upload_filename_cannot_escape_storage(
    authenticated_client,
    png_content,
    isolated_upload_dir,
    filename,
):
    client, headers = authenticated_client

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={"file": (filename, png_content, "image/png")},
    )

    assert response.status_code == 201, response.text

    record = response.json()

    # The original filename must not retain directory components.
    assert "/" not in record["original_filename"]
    assert "\\" not in record["original_filename"]

    # Only one file should be written to isolated storage.
    stored_files = list(isolated_upload_dir.iterdir())
    assert len(stored_files) == 1
    assert stored_files[0].is_file()

    # Storage must use a generated filename, not the user input.
    assert stored_files[0].name != record["original_filename"]

    # Uploaded contents must remain intact.
    assert stored_files[0].read_bytes() == png_content

    # Download must still work.
    downloaded = client.get(
        f"/employees/me/files/{record['id']}",
        headers=headers,
    )

    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == png_content

# [END] FILES-FILENAME-SECURITY-TESTS

# [START] FILES-MISSING-PHYSICAL-FILE-TEST

def test_download_missing_physical_file_returns_404(
    authenticated_client,
    png_content,
    isolated_upload_dir,
):
    client, headers = authenticated_client

    # Upload a valid file.
    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={
            "file": (
                "missing.png",
                png_content,
                "image/png",
            )
        },
    )

    assert created.status_code == 201, created.text

    file_id = created.json()["id"]

    # Confirm that the physical file exists.
    stored_files = list(isolated_upload_dir.iterdir())

    assert len(stored_files) == 1

    stored_path = stored_files[0]

    assert stored_path.exists()

    # Simulate physical-file loss without deleting the DB record.
    stored_path.unlink()

    assert not stored_path.exists()

    # Download should return 404 instead of raising an exception.
    response = client.get(
        f"/employees/me/files/{file_id}",
        headers=headers,
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "File is missing from storage."

    # The database record should still exist.
    listed = client.get(
        "/employees/me/files",
        headers=headers,
    )

    assert listed.status_code == 200, listed.text

    assert any(
        item["id"] == file_id
        for item in listed.json()
    )

# [END] FILES-MISSING-PHYSICAL-FILE-TEST

# [START] FILES-DATABASE-FAILURE-TESTS

def test_upload_commit_failure_removes_physical_file(
    authenticated_client,
    png_content,
    isolated_upload_dir,
    db_session,
    monkeypatch,
):
    client, headers = authenticated_client

    def fail_commit():
        raise RuntimeError("Simulated database commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(
        RuntimeError,
        match="Simulated database commit failure",
    ):
        client.post(
            "/employees/me/files",
            headers=headers,
            data={"kind": "other"},
            files={
                "file": (
                    "failed-upload.png",
                    png_content,
                    "image/png",
                )
            },
        )

    # Failed upload must not leave an orphaned file.
    assert list(isolated_upload_dir.iterdir()) == []


def test_delete_commit_failure_preserves_physical_file(
    authenticated_client,
    png_content,
    isolated_upload_dir,
    db_session,
    monkeypatch,
):
    client, headers = authenticated_client

    # First, create a valid file.
    created = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "other"},
        files={
            "file": (
                "preserve.png",
                png_content,
                "image/png",
            )
        },
    )

    assert created.status_code == 201, created.text

    file_id = created.json()["id"]

    stored_files = list(isolated_upload_dir.iterdir())
    assert len(stored_files) == 1

    stored_path = stored_files[0]

    def fail_commit():
        raise RuntimeError("Simulated database commit failure")

    monkeypatch.setattr(db_session, "commit", fail_commit)

    with pytest.raises(
        RuntimeError,
        match="Simulated database commit failure",
    ):
        client.delete(
            f"/employees/me/files/{file_id}",
            headers=headers,
        )

    # Database failure must not delete the physical file.
    assert stored_path.exists()
    assert stored_path.read_bytes() == png_content

# [END] FILES-DATABASE-FAILURE-TESTS

# [START] FILES-AVATAR-CLEANUP-FAILURE-TEST

def test_avatar_replacement_cleanup_failure(
    authenticated_client,
    png_content,
    isolated_upload_dir,
    monkeypatch,
):
    from pathlib import Path

    client, headers = authenticated_client

    # Upload the original avatar.
    first = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={"file": ("old-avatar.png", png_content, "image/png")},
    )

    assert first.status_code == 201, first.text
    first_id = first.json()["id"]

    old_files = list(isolated_upload_dir.iterdir())
    assert len(old_files) == 1
    old_path = old_files[0]

    # Simulate failure when removing the old avatar.
    original_unlink = Path.unlink

    def fail_old_avatar_unlink(self, *args, **kwargs):
        if self == old_path:
            raise PermissionError("Simulated avatar cleanup failure")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_old_avatar_unlink)

    # [START] FILES-AVATAR-CLEANUP-RESPONSE-VERIFY

    response = client.post(
        "/employees/me/files",
        headers=headers,
        data={"kind": "avatar"},
        files={"file": ("new-avatar.png", png_content, "image/png")},
    )

    assert response.status_code == 201, response.text

    # [END] FILES-AVATAR-CLEANUP-RESPONSE-VERIFY

    # The database commit already succeeded.
    listed = client.get(
        "/employees/me/files",
        headers=headers,
    )

    assert listed.status_code == 200, listed.text

    avatars = [
        item for item in listed.json()
        if item["kind"] == "avatar"
    ]

    assert len(avatars) == 1
    assert avatars[0]["id"] != first_id
    assert avatars[0]["original_filename"] == "new-avatar.png"

    # The old file remains because cleanup failed.
    assert old_path.exists()

    # The new avatar also exists.
    assert len(list(isolated_upload_dir.iterdir())) == 2

# [END] FILES-AVATAR-CLEANUP-FAILURE-TEST