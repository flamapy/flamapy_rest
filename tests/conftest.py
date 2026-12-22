import pytest


@pytest.fixture(autouse=True)
def _hermetic_artifact_cache(tmp_path, monkeypatch) -> None:
    """Give each test an empty artifact cache: the planner prefers a backend whose model is
    already compiled, so a shared cache makes its choice depend on the tests run before."""
    monkeypatch.setenv('FLAMAPY_CACHE_DIR', str(tmp_path / 'flamapy-cache'))
