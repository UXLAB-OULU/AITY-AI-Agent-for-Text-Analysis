# Document upload

Users upload PDF, DOCX or TXT files into a session. Only text is kept.

## Extraction

- **PDF**: text of each page. Password-protected PDFs and scans without text are rejected (there is no OCR yet).
- **DOCX**: paragraphs and table cells in reading order.
- **TXT**: must be UTF-8; the stored file is an exact copy.

Extraction runs on bytes in memory, so original PDF and DOCX files never touch the disk. It is CPU-bound, so async code runs it in a worker thread.

Every rejection carries a message that is safe to show to the user, with no file content or library details.

## Upload over HTTP

`POST /api/v1/sessions/{id}/documents` takes a `multipart/form-data` body with exactly one file in the `file` field and answers 201 with the document.

- The session is checked (404 for a missing or foreign one) before the body is read.
- The body is read as a stream. A declared size above the limit is refused before anything is read; a body without a declared size is cut off as soon as it passes the limit. Either way the answer is 413 `upload_too_large`.
- The limit is `AITY_MAX_UPLOAD_MB` (default 20 MB) for the file itself, plus a little room for the multipart framing. A file of exactly the limit is accepted.
- Anything other than one file in the `file` field (no file, two files, extra text fields, a broken body) is 400 `bad_upload`; a body that is not multipart is 415.
- The file name sent by the browser is only a display name; it never becomes part of a path.

## Upload order

1. Extract the text.
2. Check the session belongs to the user, before any write.
3. Write the text file.
4. Save the document row, update the session's last-changed time and commit. If this fails, the file is removed again.

Uploading the same content twice creates two documents.

## Deleting

The row (and its analyses) is deleted and committed first, then the file is removed. A failed file removal is logged and never raised. See [upload storage](upload-storage.md).
