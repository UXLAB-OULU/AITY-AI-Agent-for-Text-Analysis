# Document upload

Users upload PDF, DOCX or TXT files into a session. Only text is kept: the final, cleaned text without the references section, the same for every file type.

## Extraction

- **PDF**: text of each page. Password-protected PDFs and scans without text are rejected (there is no OCR yet).
- **DOCX**: paragraphs and table cells in reading order.
- **TXT**: must be UTF-8.

Extraction runs on bytes in memory, so original PDF and DOCX files never touch the disk. It is CPU-bound, so async code runs it in a worker thread.

Every rejection carries a message that is safe to show to the user, with no file content or library details.

## References removed

The references section is cut off before the text is stored, for every provider (ADR-007). A line counts as its heading when it holds only one of *References*, *Reference List*, *Literature Cited*, *Bibliography* or *Works Cited* (any case), optionally numbered (`7`, `7.`, `VII`, `VII.`) and optionally ending in a colon, and starts in the second half of the text. Everything from the first such line to the end is removed, appendices after it included. A sub-section number such as `7.1` does not count, and a text without such a heading is kept whole.

There is no opt-out, and the interface states the rule. Known gaps: other headings (for example *Sources*) and a heading that shares its line with the first reference are not detected.

## What is stored

The stored file is the final text, UTF-8, for every type: cleaned, references removed. Its hash, `char_count` and `word_count` describe exactly that text. `word_count` (whitespace-separated words) lets the interface warn before an analysis is cut to the model's limits (see [input limits and truncation](truncation.md)).

Documents uploaded before W6 kept the extracted text with references (and TXT files byte for byte), and have no word count. They still analyse: the analysis cleans the text again and checks it against the stored hash.

## Upload over HTTP

`POST /api/v1/sessions/{id}/documents` takes a `multipart/form-data` body with exactly one file in the `file` field and answers 201 with the document.

- The session is checked (404 for a missing or foreign one) before the body is read.
- The body is read as a stream. A declared size above the limit is refused before anything is read; a body without a declared size is cut off as soon as it passes the limit. Either way the answer is 413 `upload_too_large`.
- The limit is `AITY_MAX_UPLOAD_MB` (default 20 MB) for the file itself, plus a little room for the multipart framing. A file of exactly the limit is accepted.
- In production Caddy has its own body limit, the upload limit plus 5 MiB, so the API's 413 and its error body answer first; only a far larger body is refused by Caddy itself.
- Anything other than one file in the `file` field (no file, two files, extra text fields, a broken body) is 400 `bad_upload`; a body that is not multipart is 415.
- The file name sent by the browser is only a display name; it never becomes part of a path.

## Upload order

1. Extract and clean the text.
2. Remove the references section, count the words, hash the result.
3. Check the session belongs to the user, before any write.
4. Write the text file.
5. Save the document row, update the session's last-changed time and commit. If this fails, the file is removed again.

Uploading the same content twice creates two documents.

## Deleting

The row (and its analyses) is deleted and committed first, then the file is removed. A failed file removal is logged and never raised. See [upload storage](upload-storage.md).
