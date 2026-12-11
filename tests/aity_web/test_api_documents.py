"""Documents over HTTP: register -> session -> upload, the size limit, list, read and delete."""

from __future__ import annotations

from uuid import uuid4

import pytest

from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.api.uploads import MULTIPART_OVERHEAD
from aity_web.repositories.memory import InMemoryStore

from _api_fixtures import assert_error, client_for, make_runtime, register
from _service_fixtures import StepClock
from _upload_fixtures import encrypt_pdf, make_docx, make_pdf

pytestmark = pytest.mark.asyncio

LIMIT = 1024  # bytes; the setting is whole megabytes, a small limit keeps the tests fast
BOUNDARY = "aity-test-boundary"


class World:
    """An app with a small upload limit and a logged-in user with one session."""

    def __init__(self, *, max_upload_bytes: int = 20 * 1024 * 1024) -> None:
        self.store = InMemoryStore(clock=StepClock())
        self.runtime = make_runtime(self.store)
        self.app = create_app(Settings(max_upload_bytes=max_upload_bytes), runtime=self.runtime)

    async def login(self, client, username: str = "mintu") -> str:
        """Register and create a session; return its id."""
        await register(client, username)
        response = await client.post("/api/v1/sessions", json={"name": "SMS pilot"})
        return response.json()["id"]

    def text_files(self) -> list:
        return sorted(self.runtime.storage.root.rglob("*.txt"))


def _multipart(filename: str, data: bytes) -> bytes:
    """A hand-built multipart body with one file part."""
    return (
        f"--{BOUNDARY}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + data + f"\r\n--{BOUNDARY}--\r\n".encode()


async def test_register_session_upload_list_read_delete():
    world = World()
    async with client_for(world.app) as client:
        sid = await world.login(client)
        response = await client.post(
            f"/api/v1/sessions/{sid}/documents",
            files={"file": ("survey notes.txt", "Quantum software\r\nlibraries.".encode(), "text/plain")},
        )
        assert response.status_code == 201, response.text
        doc = response.json()
        assert set(doc) == {"id", "session_id", "original_filename", "source_type", "char_count",
                            "word_count", "uploaded_at"}
        assert (doc["session_id"], doc["original_filename"], doc["source_type"]) == (sid, "survey notes.txt", "txt")
        assert doc["char_count"] == len("Quantum software\nlibraries.")
        assert doc["word_count"] == 3
        (stored,) = world.text_files()
        assert stored.read_bytes() == b"Quantum software\nlibraries."  # the final text (W6)

        assert [d["id"] for d in (await client.get(f"/api/v1/sessions/{sid}/documents")).json()] == [doc["id"]]
        assert (await client.get(f"/api/v1/documents/{doc['id']}")).json() == doc

        response = await client.delete(f"/api/v1/documents/{doc['id']}")
        assert response.status_code == 204 and response.content == b""
        assert world.text_files() == []
        assert_error(await client.get(f"/api/v1/documents/{doc['id']}"), 404, "not_found")
        assert (await client.get(f"/api/v1/sessions/{sid}/documents")).json() == []


async def test_pdf_and_docx_keep_only_the_text():
    world = World()
    async with client_for(world.app) as client:
        sid = await world.login(client)
        url = f"/api/v1/sessions/{sid}/documents"
        pdf = await client.post(url, files={"file": ("paper.pdf", make_pdf(["Hello PDF"]), "application/pdf")})
        docx = await client.post(url, files={"file": ("memo.docx", make_docx(lambda d: d.add_paragraph("Hello DOCX")), "application/octet-stream")})
        assert (pdf.status_code, docx.status_code) == (201, 201)
        assert [pdf.json()["source_type"], docx.json()["source_type"]] == ["pdf", "docx"]
        texts = sorted(p.read_text() for p in world.text_files())
        assert texts == ["Hello DOCX", "Hello PDF"]


async def test_the_client_filename_never_reaches_a_path():
    world = World()
    async with client_for(world.app) as client:
        sid = await world.login(client)
        response = await client.post(
            f"/api/v1/sessions/{sid}/documents",
            files={"file": ("..\\..\\etc/passwd.txt", b"text", "text/plain")},
        )
        assert response.json()["original_filename"] == "passwd.txt"
        (stored,) = world.text_files()
        assert stored.is_relative_to(world.runtime.storage.root) and "passwd" not in stored.name


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("tool.exe", b"MZ", "unsupported_file_type"),
        ("fake.pdf", b"not a pdf", "unreadable_document"),
        ("locked.pdf", encrypt_pdf(make_pdf(["secret"]), user_password="u", owner_password="o"), "encrypted_pdf"),
        ("scan.pdf", make_pdf([""]), "no_text_layer"),
        ("latin1.txt", "café".encode("latin-1"), "not_utf8"),
        ("blank.txt", b"  \r\n ", "empty_document"),
    ],
)
async def test_rejected_files_store_nothing(name, data, code):
    world = World()
    async with client_for(world.app) as client:
        sid = await world.login(client)
        response = await client.post(f"/api/v1/sessions/{sid}/documents", files={"file": (name, data)})
        assert_error(response, 422, code)
        assert world.text_files() == []
        assert (await client.get(f"/api/v1/sessions/{sid}/documents")).json() == []


async def test_size_limit_is_exact():
    world = World(max_upload_bytes=LIMIT)
    async with client_for(world.app) as client:
        sid = await world.login(client)
        url = f"/api/v1/sessions/{sid}/documents"
        ok = await client.post(url, files={"file": ("max.txt", b"a" * LIMIT)})
        assert ok.status_code == 201, ok.text
        error = assert_error(await client.post(url, files={"file": ("big.txt", b"a" * (LIMIT + 1))}), 413, "upload_too_large")
        assert "MB" in error["message"]
        assert len(world.text_files()) == 1


async def test_declared_length_over_the_limit_is_refused_before_reading():
    world = World(max_upload_bytes=LIMIT)
    async with client_for(world.app) as client:
        sid = await world.login(client)
        chunks_sent = 0

        async def body():
            nonlocal chunks_sent
            for _ in range(4):
                chunks_sent += 1
                yield b"x" * MULTIPART_OVERHEAD

        response = await client.post(
            f"/api/v1/sessions/{sid}/documents", content=body(),
            headers={
                "Content-Type": f"multipart/form-data; boundary={BOUNDARY}",
                "Content-Length": str(4 * MULTIPART_OVERHEAD),
            },
        )
        assert_error(response, 413, "upload_too_large")
        assert chunks_sent <= 1  # nothing (or at most the first chunk) was read


async def test_streamed_body_without_length_stops_at_the_limit():
    world = World(max_upload_bytes=LIMIT)
    async with client_for(world.app) as client:
        sid = await world.login(client)
        whole = _multipart("big.txt", b"a" * (20 * MULTIPART_OVERHEAD))
        chunk = 16 * 1024
        pieces = [whole[i:i + chunk] for i in range(0, len(whole), chunk)]
        chunks_sent = 0

        async def body():  # an async iterator: httpx sends it chunked, with no Content-Length
            nonlocal chunks_sent
            for piece in pieces:
                chunks_sent += 1
                yield piece

        response = await client.post(
            f"/api/v1/sessions/{sid}/documents", content=body(),
            headers={"Content-Type": f"multipart/form-data; boundary={BOUNDARY}"},
        )
        assert_error(response, 413, "upload_too_large")
        assert chunks_sent < len(pieces)  # the server stopped reading early
        assert world.text_files() == []


@pytest.mark.parametrize(
    ("kwargs", "status", "code"),
    [
        ({"json": {"file": "text"}}, 415, "unsupported_media_type"),
        ({"content": b"x", "headers": {"Content-Type": "text/plain"}}, 415, "unsupported_media_type"),
        ({"files": {"other": ("a.txt", b"x")}}, 400, "bad_upload"),  # wrong field name
        ({"data": {"note": "no file"}, "files": {"file": ("a.txt", b"x")}}, 400, "bad_upload"),
        ({"files": [("file", ("a.txt", b"x")), ("file", ("b.txt", b"y"))]}, 400, "bad_upload"),
        ({"data": {"file": "not a file"}, "files": {"x": ("a.txt", b"")}}, 400, "bad_upload"),
        ({"content": b"x", "headers": {"Content-Type": "multipart/form-data"}}, 400, "bad_upload"),
    ],
)
async def test_malformed_requests(kwargs, status, code):
    world = World()
    async with client_for(world.app) as client:
        sid = await world.login(client)
        assert_error(await client.post(f"/api/v1/sessions/{sid}/documents", **kwargs), status, code)
        assert world.text_files() == []


async def test_other_users_and_missing_rows_look_the_same():
    world = World()
    async with client_for(world.app) as alice, client_for(world.app) as bob:
        sid = await world.login(alice, "alice")
        await world.login(bob, "bob")
        response = await alice.post(f"/api/v1/sessions/{sid}/documents", files={"file": ("a.txt", b"alice's")})
        did = response.json()["id"]
        for session_id, document_id in ((sid, did), (uuid4(), uuid4())):
            upload = await bob.post(f"/api/v1/sessions/{session_id}/documents", files={"file": ("b.txt", b"bob's")})
            assert_error(upload, 404, "not_found")
            assert_error(await bob.get(f"/api/v1/sessions/{session_id}/documents"), 404, "not_found")
            assert_error(await bob.get(f"/api/v1/documents/{document_id}"), 404, "not_found")
            assert_error(await bob.delete(f"/api/v1/documents/{document_id}"), 404, "not_found")
        assert len(world.text_files()) == 1
        assert (await alice.get(f"/api/v1/documents/{did}")).status_code == 200


async def test_login_required():
    world = World()
    async with client_for(world.app) as client:
        response = await client.post(f"/api/v1/sessions/{uuid4()}/documents", files={"file": ("a.txt", b"x")})
        assert_error(response, 401, "not_authenticated")
        assert_error(await client.get(f"/api/v1/documents/{uuid4()}"), 401, "not_authenticated")
