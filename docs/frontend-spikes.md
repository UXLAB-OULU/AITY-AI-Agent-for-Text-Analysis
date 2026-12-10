# W7 frontend spikes

Three questions from the W7 plan were answered by trying them in the built app, in headless Chrome, before relying on the answer.

## 1. PrimeVue under the CSP

**Question:** which ADR-005 directives does PrimeVue's styled mode break?

**Method:** the production build was served with the original policy (`style-src 'self'`) as Report-Only, and `securitypolicyviolation` events were counted while logging in, opening a session, opening a dialog and the API keys page. The same walk was repeated with the amended policy.

**Result:** with `style-src 'self'` there were 506 reports, all `style-src-elem` for inline `<style>` tags (PrimeVue adds its theme CSS at run time). Nothing else was reported: no script, font, image or connect violations. With `style-src 'self' 'unsafe-inline'` there were 0. So only `style-src` needs relaxing; ADR-005 §6.6 was amended in W7. PrimeVue can also take a CSP nonce, but that needs a per-request nonce from the server, which a server handing out static files does not give.

## 2. PrimeVue Tree for the documents panel

**Question:** can PrimeVue's `Tree` show tick boxes on analysis rows only (decision 6)?

**Result:** partly. A node with `selectable: false` gets no tick box, so documents could be left without one. But the tree cannot show a *disabled* tick box with a tooltip (partial and failed analyses would lose theirs), it writes the parent's checked / partly-checked state into the selection, and clicking a node's label selects it instead of only expanding it. Job rows with a Cancel button and the per-document ⋮ menu would need custom templates anyway. **Decision:** a custom list (rows with PrimeVue `Checkbox`, `Menu` and `Tag`), the fallback named in decision 6.

The same reasoning replaced PrimeVue `FileUpload` with a small drop zone: in custom-upload mode the component keeps its own file list, and clearing it also clears its own validation messages. The drop zone checks type and size itself and shows a rejected file in the upload list.

## 3. `__Host-` cookie on http://localhost

**Question:** does the browser keep the `__Host-aity_session` cookie when the app runs on `http://localhost` through the Vite proxy (ADR-005 open item)?

**Result:** yes. In Chrome, register → reload → the session stays logged in → logout → the login page, all on `http://localhost:4173` with `/api/` proxied to uvicorn. The prefix is kept in development; there is no need to drop it. (Safari refuses Secure cookies on plain HTTP; develop in Chrome or Firefox, as ADR-005 already says.)

## End-to-end check

The flows of W7 were clicked through in the same setup, with the API running on the in-memory store and scripted language models (a short delay for cloud, a longer one for AITY Built-in): login and registration errors, API key add and check, session create and edit, upload (including a rejected file type), analysis on Built-in and cloud with the over-limit warning, the 429 and missing-key messages, queue position and running jobs, a failed analysis and Retry, the truncation warning, comparison of two analyses of one document, a three-document synthesis, delete with the cascade list, the blocked delete (409), the CSV export download, a lost job (410) with Run again, logout and the login guard.
