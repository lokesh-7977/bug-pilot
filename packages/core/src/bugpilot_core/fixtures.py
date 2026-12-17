"""Small, safe in-memory upload fixtures for authorized local form scenarios."""
import base64
import io
import struct
import zipfile
import zlib

from playwright.async_api import FilePayload

MAX_FIXTURE_BYTES = 256_000


def _png() -> bytes:
    def chunk(kind: bytes, value: bytes) -> bytes:
        return (struct.pack(">I", len(value)) + kind + value
                + struct.pack(">I", zlib.crc32(kind + value) & 0xFFFFFFFF))

    header = struct.pack(">2I5B", 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x40\x80\xc0\xff")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def _docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>',
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>',
        )
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>Synthetic QA resume fixture</w:t></w:r></w:p>'
            '<w:sectPr/></w:body></w:document>',
        )
    return buffer.getvalue()


def _choose(accept: str) -> tuple[str, str, bytes]:
    normalized = [part.strip().casefold() for part in accept.split(",") if part.strip()]
    if not normalized:
        normalized = ["text/plain"]
    supported = {
        ".txt": ("synthetic.txt", "text/plain", b"Synthetic QA fixture\n"),
        "text/plain": ("synthetic.txt", "text/plain", b"Synthetic QA fixture\n"),
        ".csv": ("synthetic.csv", "text/csv", b"id,name\n1,Synthetic QA\n"),
        "text/csv": ("synthetic.csv", "text/csv", b"id,name\n1,Synthetic QA\n"),
        ".json": ("synthetic.json", "application/json", b'{"fixture":"synthetic-qa"}'),
        "application/json": ("synthetic.json", "application/json", b'{"fixture":"synthetic-qa"}'),
        ".pdf": ("synthetic.pdf", "application/pdf", b"%PDF-1.4\n% Synthetic QA fixture\n%%EOF\n"),
        "application/pdf": ("synthetic.pdf", "application/pdf", b"%PDF-1.4\n% Synthetic QA fixture\n%%EOF\n"),
        ".docx": ("synthetic.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", _docx()),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (
            "synthetic.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", _docx()
        ),
        ".png": ("synthetic.png", "image/png", _png()),
        "image/png": ("synthetic.png", "image/png", _png()),
        ".jpg": ("synthetic.jpg", "image/jpeg", base64.b64decode(
            "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAH/AP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAQUCf//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQMBAT8B/8QAFBEBAAAAAAAAAAAAAAAAAAAAA//aAAgBAgEBPwH/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/Ap//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IT//2gAMAwEAAgADAAAAE//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQMBAT8Q/8QAFBEBAAAAAAAAAAAAAAAAAAAAA//aAAgBAgEBPxB//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxB//9k=")),
        ".jpeg": ("synthetic.jpeg", "image/jpeg", base64.b64decode(
            "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAH/AP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAQUCf//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQMBAT8B/8QAFBEBAAAAAAAAAAAAAAAAAAAAA//aAAgBAgEBPwH/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/Ap//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IT//2gAMAwEAAgADAAAAE//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQMBAT8Q/8QAFBEBAAAAAAAAAAAAAAAAAAAAA//aAAgBAgEBPxB//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxB//9k=")),
        "image/jpeg": ("synthetic.jpg", "image/jpeg", base64.b64decode(
            "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAH/AP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAQUCf//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQMBAT8B/8QAFBEBAAAAAAAAAAAAAAAAAAAAA//aAAgBAgEBPwH/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAY/Ap//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/IT//2gAMAwEAAgADAAAAE//EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQMBAT8Q/8QAFBEBAAAAAAAAAAAAAAAAAAAAA//aAAgBAgEBPxB//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxB//9k=")),
    }
    for token in normalized:
        if token == "image/*":
            return supported["image/png"]
        if token in supported:
            return supported[token]
    raise ValueError("No safe local synthetic fixture matches the input accept attribute")


def make_file_fixture(accept: str, multiple: bool) -> FilePayload | list[FilePayload]:
    name, mime_type, buffer = _choose(accept)
    if len(buffer) > MAX_FIXTURE_BYTES:
        raise ValueError("Synthetic file fixture exceeds the configured size limit")
    first: FilePayload = {"name": name, "mimeType": mime_type, "buffer": buffer}
    if not multiple:
        return first
    second: FilePayload = {**first, "name": f"second-{name}"}
    return [first, second]
