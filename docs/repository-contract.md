# Repository contract

Repositories are the only way services read or write stored data. Every implementation (PostgreSQL and the in-memory test fakes) follows the same rules, and one shared test suite checks that they behave alike.

- **Per-user access.** Every call about a user-owned row takes the user and filters by it. A missing row and another user's row look the same (`NotFoundError`), so callers cannot probe for other users' data. Only the user repository looks users up.
- **Domain models only.** Repositories return domain models, never database rows.
- **No commits.** Repositories never commit; the service owns the transaction. See [unit of work](unit-of-work.md).
- **Who sets ids and times.** Users, sessions and credentials get their ids and timestamps from the repository. Documents and results arrive fully built.
- **Cascading deletes.** Deleting a session or document removes what belongs to it. Deleting an analysis, or a document, also removes the comparisons and syntheses built on its analyses; for syntheses the repository does this itself, in the same transaction, before the analyses go. Deleting a comparison or synthesis keeps its inputs. Files on disk are not touched here.
- **Result inputs.** Adding a comparison or synthesis checks that every input analysis is the user's (else `NotFoundError`) and in the result's session (else `ValueError`). A synthesis comes back with its inputs in label order.
- **Replace.** A user-triggered retry overwrites a stored analysis, comparison or synthesis in place. The row keeps its id; a replacement that changes the id, owner, session, document or inputs, provider, model or prompt variant is a programming mistake (`ValueError`). A row that is gone is `NotFoundError`. The repository does not check the status; the service decides what may be retried.
- **Counts.** Documents can be counted for many sessions in one call; sessions of other users and sessions without documents are left out of the answer.
- **Errors.** `NotFoundError` for missing or foreign rows, `ConflictError` for duplicates or rows whose parent disappeared, `ValueError` for programming mistakes.
- **Credentials.** Saving a key for a provider that already has one replaces it and keeps its creation time. Repositories store only the ciphertext and the key hint; they never see a plaintext key.
- **Password hashes.** The user repository stores the hash it is given and can replace it; it never sees a password.
- **Logout.** The user repository stores the time given as `tokens_valid_after`, in UTC and at full precision; tokens issued before it are refused by the auth service.
- **Partial updates.** A marker value means "leave unchanged"; `None` is a real value that clears a field.
