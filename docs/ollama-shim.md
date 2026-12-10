# Ollama estimation shim

The shim is a small service that runs inside the Ollama container. It only **measures**; it does not compute energy.

## What it measures

Between a start and a stop call it records the container's CPU time, the wall-clock duration, the CPU count it may use and the size of the loaded model.

The CPU count is the number of CPUs the container may run on (compose `cpuset`: 5 of 8 on Pouta), capped by a `cpus:` quota if one is set. It matters only for the degraded wall-clock estimate.

## Why a shim

The backend turns the readings into energy and CO2e. Keeping the formula in the backend means a formula change never requires a new Ollama image. See [sustainability estimation](sustainability-estimation.md).

## Behaviour

- Reachable only on the internal Docker network.
- The analysis service starts a track before a Built-in model call and always stops it afterwards, outside the latency timer.
- Tracks never stopped are forgotten after an hour.
- If the shim is unreachable, the estimate becomes `unavailable`; the analysis itself is unaffected.
- CPU time is attributed to a single call only because AITY Built-in runs one job at a time. The backend's job runner is the main guarantee; the Ollama server is also set to one request at a time (`OLLAMA_NUM_PARALLEL=1`) against callers outside the backend.
- The model stays loaded (`OLLAMA_KEEP_ALIVE=-1`) and is not pre-warmed, so the first Built-in job after a deploy includes the model load in its time and its estimate.

The Ollama container settings are in the `ollama` service of `docker-compose.yml`; the reasons are in ADR-008.
