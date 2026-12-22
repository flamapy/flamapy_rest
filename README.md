<div align="center">

  <a href="https://github.com/flamapy/flamapy-rest/actions/workflows/main.yml">![Python analysis](https://github.com/flamapy/flamapy-rest/actions/workflows/main.yml/badge.svg?branch=main)</a>
  <a href="https://github.com/flamapy/flamapy-rest/actions/workflows/conventionalpr.yml">![Conventional Commits](https://github.com/flamapy/flamapy-rest/actions/workflows/conventionalpr.yml/badge.svg?branch=main)</a>
  <a href="https://github.com/flamapy/flamapy-rest/actions/workflows/docker-image.yml">![Docker Image CI](https://github.com/flamapy/flamapy-rest/actions/workflows/docker-image.yml/badge.svg)</a>
  <a href="https://pypi.org/project/flamapy-rest/">![PyPI](https://img.shields.io/pypi/v/flamapy-rest?label=pypi%20package)</a>
  <a href="https://hub.docker.com/r/flamapy/flamapy-rest">![Docker Pulls](https://img.shields.io/docker/pulls/flamapy/flamapy-rest)</a>
  <a href="https://pypi.org/project/flamapy-rest/">![PyPI - Downloads](https://img.shields.io/pypi/dm/flamapy-rest)</a>
</div>

<div id="top"></div>
<br />
<div align="center">

  <h3 align="center">FLAMAPY REST API</h3>

  <p align="center">
    A new and easy way to use FLAMA
    <br />
    <a href="https://github.com/flamapy/flamapy-rest/issues">Report Bug</a>
    ·
    <a href="https://github.com/flamapy/flamapy-rest/issues">Request Feature</a>
  </p>
</div>

<!-- ABOUT THE PROJECT -->
## About The Project

`flamapy-rest` is a [Flask](https://flask.palletsprojects.com/) REST API that wraps the
[FLAMAPY](https://flamapy.github.io/) framework for **feature model analysis**. It dynamically
exposes FLAMAPY operations (dead features, false-optional features, configurations, satisfiability,
diagnosis, …) as HTTP endpoints, with self-generated [Swagger](https://swagger.io/) documentation.

Feature model analysis has a crucial role in software product line engineering, enabling us to
understand, design, and validate the complex relationships among features in a software product
line. These models can be complex and challenging to analyze due to their variability, making it
difficult to identify conflicts, dead features, and potential optimizations. This REST API makes
that analysis available to any tool or language that can speak HTTP.

Please note: this is a living document and we will continue to update and improve it as we release
new versions of the plugins and receive feedback from our users. If there's anything you don't
understand or if you have any suggestions for improvement, don't hesitate to
[open an issue](https://github.com/flamapy/flamapy-rest/issues). We're here to help!

### Built With

* [Docker](https://www.docker.com/)
* [Flask](https://flask.palletsprojects.com/)
* [FLAMAPY](https://github.com/flamapy)
* [Flasgger](https://github.com/flasgger/flasgger)

<p align="right">(<a href="#top">back to top</a>)</p>

<!-- GETTING STARTED -->
## Getting Started

There are three supported ways to run the API. **Using the published Docker image is the easiest** —
nothing to build, and it already bundles FLAMAPY and all of its analysis plugins.

### Option 1 — Run the published Docker image (recommended)

The CI publishes a multi-arch image (`linux/amd64` and `linux/arm64`) to Docker Hub at
[`flamapy/flamapy-rest`](https://hub.docker.com/r/flamapy/flamapy-rest) on every version tag.

```bash
# Pull and run the latest release
docker run --rm -p 8000:8000 flamapy/flamapy-rest
```

Then open:

* API home: <http://localhost:8000/>
* Swagger UI / API docs: <http://localhost:8000/docs/>

To pin a specific version, use its tag (matching a release, e.g. `v2.9.0`):

```bash
docker run --rm -p 8000:8000 flamapy/flamapy-rest:v2.9.0
```

Run it detached and give the container a name so it's easy to stop later:

```bash
docker run -d --name flamapy-rest -p 8000:8000 flamapy/flamapy-rest
docker logs -f flamapy-rest   # follow the logs
docker stop flamapy-rest      # stop it
docker rm flamapy-rest        # remove it
```

### Option 2 — Build the Docker image from source

If you want to run your local changes, clone the repo and build the image yourself. A helper script
is provided that builds, runs, and (on exit) cleans up the container and image:

```bash
# Linux / macOS
./start-server.sh

# Windows
start-server.cmd
```

Or do it by hand:

```bash
docker build --tag flamapy-rest .
docker run --rm -p 8000:8000 flamapy-rest
```

### Option 3 — Install from PyPI and run locally

The API is also published on PyPI as [`flamapy-rest`](https://pypi.org/project/flamapy-rest/)
(requires **Python 3.11+**). Because the WSGI entrypoint lives in `app.py`, clone the repo to get it:

```bash
git clone https://github.com/flamapy/flamapy-rest.git
cd flamapy-rest
pip install .

# Production server
gunicorn --bind 0.0.0.0:8000 app:app

# …or the Flask development server
python -m flask run --host=0.0.0.0
```

<p align="right">(<a href="#top">back to top</a>)</p>

## Usage

The API mirrors FLAMAPY's Python facade (`FLAMAFeatureModel`): every one of its operations is a
`POST` endpoint under `/api/v1/operations/<operation_name>`, with the same parameters as the Python
method. Each call uploads a feature model file (e.g. UVL) as multipart form data; the other
parameters are form fields named after the Python arguments (`configuration`, `feature`, `size`,
`t`, …), files for the ones that take a path. Structured arguments (`objectives`,
`configurations`) are sent as JSON text. The two operations that return a feature model
(`generate_random_feature_model`, which needs no upload, and `generate_random_attribute`) answer
with a JSON string that holds the model in UVL.

```bash
# Example: count the number of valid configurations of a model
curl -X POST http://localhost:8000/api/v1/operations/configurations_number \
  -F "model=@resources/models/simple/valid_model.uvl"
```

The full, interactive list of endpoints — with parameters and "try it out" support — is available
in the Swagger UI at <http://localhost:8000/docs/>.

### Choosing the backend

Operations that more than one solver implements take `backend`, exactly like the Python facade:
a plugin name (`sat`, `bdd`, `z3`; `fm`, `sdd`, `sharpsat`, `dnnf` where the operation and the
installation have them), or `auto`, the default, which hands the choice to the query planner.
The planner only chooses exact implementations: to use an approximate one, name its backend (the
result carries `X-Flamapy-Exact: false`). A named backend that does not support the whole model,
such as `sat` on arithmetic constraints, answers `422`; with `allow_partial_model=true` it analyses
the part it supports and the result is marked inexact (`allow_approximate`, its former name, is
still accepted). A malformed model (one that repeats a feature or an attribute, or uses something
that is not declared) answers `400` with the reason; `allow_malformed_model=true` analyses it anyway,
and the result is inexact. `FLAMAPY_BACKEND` in the container's
environment names a backend for every call that does not.

```bash
curl -X POST http://localhost:8000/api/v1/operations/configurations_number \
  -F "model=@resources/models/simple/valid_model.uvl" -F "backend=bdd"
```

### Provenance

The Python facade returns an `OperationResult` envelope. The body of a response is its bare
`value`; the rest of the envelope travels in response headers:

| Header | Meaning |
|---|---|
| `X-Flamapy-Plugin` / `X-Flamapy-Backend` | The plugin that produced the result and the model it ran on (`pysat`, `bdd`, `z3`, …) |
| `X-Flamapy-Exact` | `false` when the result may not be exact; `X-Flamapy-Caveats` says why |
| `X-Flamapy-Caveats` | Only on inexact results: a JSON list of reasons, such as `approximate algorithm`, a malformed model or a backend that ignored part of the model |
| `X-Flamapy-Planner` | `explicit` when the call named the backend; otherwise the planner's choice and its reasons (estimated milliseconds, …) |
| `X-Flamapy-Wall-Time` | Seconds spent in the operation (on a cached response, `X-Cache: HIT`, the time of the run that computed it) |
| `X-Flamapy-Model-Hash` | Canonical hash of the uploaded model |
| `X-Flamapy-Artifact-Cache` | `true` when the backend model was loaded from flamapy's artifact cache instead of being built |
| `X-Cache` | `HIT` / `MISS` of the result cache |

### Asking the planner without running anything

`POST /api/v1/operations/<operation>/plan` (same `model` upload)
returns what the planner would do for that operation on that model — the facade's `plan()`:

```bash
curl -X POST http://localhost:8000/api/v1/operations/configurations_number/plan \
  -F "model=@resources/models/simple/valid_model.uvl"
# {"operation": "configurations_number", "plugin": "bdd", "backend": "bdd",
#  "transformation_chain": ["fm", "bdd"], "estimated_cost_ms": 20,
#  "rationale": "bdd: estimated 20 ms (transformation 19, operation 1)",
#  "alternatives": ["pysat", "z3"]}
```

### Errors

| Status | Meaning |
|---|---|
| `400` | Missing or invalid parameter, or a model that could not be parsed |
| `404` | Unknown operation |
| `422` | The operation could not run: an unknown backend, invalid inputs, or no installed plugin can handle this model exactly. The body says why (2.x answered `404`) |
| `413` / `429` / `504` | Upload too large / rate limit exceeded / operation killed after its time budget |
| `500` | An unexpected error inside a plugin; the details go to the server log, not the response |

<p align="right">(<a href="#top">back to top</a>)</p>

## Abuse controls & configuration

The API ships with per-IP rate limiting, a per-operation time budget, upload size limits and a
result cache, all configurable through environment variables (e.g. `docker run -e FLAMAPY_...`):

| Env var | Default | Meaning |
|---|---|---|
| `FLAMAPY_MAX_CONTENT_LENGTH` | `16777216` | Max upload size in bytes; larger requests get **413** |
| `FLAMAPY_RATELIMIT_ENABLED` | `true` | Turn rate limiting on/off |
| `FLAMAPY_RATELIMIT_DEFAULT` | `60 per minute` | Per-IP limit for cheap operations |
| `FLAMAPY_RATELIMIT_EXPENSIVE` | `10 per minute` | Per-IP limit for enumeration/solver-heavy operations (`configurations`, `configurations_number`, `sampling`, …); exceeding a limit returns **429** |
| `FLAMAPY_RATELIMIT_STORAGE_URI` | `memory://` | Limiter storage; use `redis://host:6379` when running several gunicorn workers so they share counters |
| `FLAMAPY_OPERATION_TIMEOUT` | `60` | Seconds an operation may run before it is killed and **504** is returned; `0` disables |
| `FLAMAPY_CACHE_TTL` | `3600` | Seconds a result stays cached (same model + operation + arguments); `0` disables. Responses carry an `X-Cache: HIT|MISS` header |
| `FLAMAPY_CACHE_MAXSIZE` | `128` | Max cached results per worker |
| `FLAMAPY_TRUST_PROXY` | `false` | Set to `true` behind a reverse proxy so rate limits see the real client IP (`X-Forwarded-For`) |
| `FLAMAPY_BACKEND` | unset | The backend of every call that does not name one; unset or `auto`, the query planner chooses |
| `FLAMAPY_ALLOW_PARTIAL_MODEL` | unset | `1` makes `allow_partial_model=true` the default |
| `FLAMAPY_ALLOW_MALFORMED_MODEL` | unset | `1` makes `allow_malformed_model=true` the default |
| `FLAMAPY_NO_CACHE` | unset | `1` turns off flamapy's on-disk cache of compiled models (`FLAMAPY_CACHE_DIR`, `FLAMAPY_CACHE_MAX_MB` configure it) |
| `WEB_CONCURRENCY` | `2` | gunicorn worker count (Docker image) |
| `GUNICORN_TIMEOUT` | `120` | gunicorn hard worker timeout; keep it above `FLAMAPY_OPERATION_TIMEOUT` |

Every request is logged to stdout (client IP, path, status, duration, upload size, cache result),
so `docker logs` is enough to spot heavy users.

<p align="right">(<a href="#top">back to top</a>)</p>

## API Documentation

All documentation is registered with Swagger UI and OAS 3.0, served at
[`/docs/`](http://localhost:8000/docs/). It is generated dynamically by
[Flasgger](https://github.com/flasgger/flasgger) from the route docstrings and method signatures, so
**don't forget to document your code in the route files** — new operations show up automatically.

<p align="right">(<a href="#top">back to top</a>)</p>

## Contributing

Contributions are welcome. This repo enforces
[Conventional Commits](https://www.conventionalcommits.org/) on pull request titles, and runs Ruff,
mypy, and pytest in CI.

```bash
pip install .[dev]   # install dev tooling

ruff check .         # lint
mypy -p flamapy      # static type checking
pytest               # tests
```

<p align="right">(<a href="#top">back to top</a>)</p>

## Acknowledgements

Special thanks to [José Antonio Zamudio Amaya](https://www.linkedin.com/in/joszamama/) for
identifying the need for a REST API on top of Flamapy and for providing the first implementation of
the idea, on which this project was built.

<p align="right">(<a href="#top">back to top</a>)</p>
