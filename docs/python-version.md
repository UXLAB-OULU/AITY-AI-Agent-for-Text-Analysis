# Python version

The web service (`src/aity_web`) needs Python 3.11 or newer. Decided 2026-12-06.

- **Floor 3.11.** Needed for `tomllib` (sustainability constants), FIFO wake-up order of `asyncio.Semaphore` (job runner, ADR-006) and `libpass` 1.9.5.
- **Newer versions are fine.** A venv on 3.11 or newer is used as it is; only an older one (for example 3.10) is recreated.
- **Backend image: 3.13** (decided 2026-12-11). 3.11 gets security fixes only until October 2027; 3.13 until 2029. The suite passes on 3.11 and 3.13; run it on 3.13 before changing the image's version again.
- **Not covered.** The desktop app (`src/aity_desktop`) is frozen and keeps its own requirements.

## New venv

```
# bash
python3.11 -m venv .venv-web && source .venv-web/bin/activate
# PowerShell
py -3.11 -m venv .venv-web; .venv-web\Scripts\Activate.ps1

pip install -r src/aity_web/requirements.txt
python -m pytest
```
