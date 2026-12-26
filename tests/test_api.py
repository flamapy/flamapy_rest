import io
import json
from typing import Any, Iterator

import pytest
from flask.testing import FlaskClient

from app import app as flask_app
from flamapy.interfaces.rest import operations_routes
from flamapy.interfaces.rest.extensions import limiter, result_cache
from flamapy.interfaces.rest.runner import OperationTimeout, run_operation

VALID_MODEL = "./resources/models/simple/valid_model.uvl"

SATISFIABLE = '/api/v1/operations/satisfiable'
CONFIGURATIONS = '/api/v1/operations/configurations'


def _model_upload() -> dict[str, Any]:
    with open(VALID_MODEL, 'rb') as model_file:
        content = model_file.read()
    return {'model': (io.BytesIO(content), 'valid_model.uvl')}


@pytest.fixture
def client() -> Iterator[FlaskClient]:
    flask_app.config['TESTING'] = True
    flask_app.config['OPERATION_TIMEOUT'] = 0  # run inline; the runner has its own tests
    limiter.enabled = False
    result_cache.init_app(flask_app)  # fresh cache per test
    yield flask_app.test_client()
    limiter.reset()
    limiter.enabled = True


def test_missing_model_returns_400(client: FlaskClient) -> None:
    response = client.post(SATISFIABLE, data={})
    assert response.status_code == 400
    assert 'error' in response.get_json()


def test_unparseable_model_returns_400(client: FlaskClient) -> None:
    data = {'model': (io.BytesIO(b'this is not a feature model'), 'broken.uvl')}
    response = client.post(SATISFIABLE, data=data)
    assert response.status_code == 400
    assert 'parsed' in response.get_json()['error']


def test_a_syntax_error_says_where_without_the_server_folder(client: FlaskClient) -> None:
    data = {'model': (io.BytesIO(b'features\n    R\n        optionl\n            A\n'), 'm.uvl')}
    error = client.post(SATISFIABLE, data=data).get_json()['error']
    assert 'm.uvl could not be read. Syntax error at line 3' in error
    assert 'flamapy_' not in error


def test_satisfiable_returns_result(client: FlaskClient) -> None:
    response = client.post(SATISFIABLE, data=_model_upload())
    assert response.status_code == 200
    assert response.get_json() is True
    assert response.headers['X-Cache'] == 'MISS'


def test_counts_have_more_digits_than_python_allows_by_default(client: FlaskClient) -> None:
    model = 'features\n\tRoot\n\t\toptional\n' + ''.join(f'\t\t\tF{i}\n' for i in range(15000))
    response = client.post('/api/v1/operations/estimated_number_of_configurations',
                           data={'model': (io.BytesIO(model.encode()), 'large.uvl')})
    assert response.status_code == 200
    assert response.get_json() == 2 ** 15000


def test_oversized_upload_returns_413(client: FlaskClient) -> None:
    flask_app.config['MAX_CONTENT_LENGTH'] = 1024
    try:
        data = {'model': (io.BytesIO(b'x' * 4096), 'big.uvl')}
        response = client.post(SATISFIABLE, data=data)
        assert response.status_code == 413
        assert 'error' in response.get_json()
    finally:
        flask_app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024


def test_repeated_request_hits_cache(client: FlaskClient) -> None:
    first = client.post(SATISFIABLE, data=_model_upload())
    second = client.post(SATISFIABLE, data=_model_upload())
    assert first.headers['X-Cache'] == 'MISS'
    assert second.headers['X-Cache'] == 'HIT'
    assert first.get_json() == second.get_json()


def test_different_arguments_miss_cache(client: FlaskClient) -> None:
    client.post(SATISFIABLE, data=_model_upload())
    other = client.post(SATISFIABLE, data={**_model_upload(), 'backend': 'bdd'})
    assert other.headers['X-Cache'] == 'MISS'


def test_rate_limit_returns_429(client: FlaskClient) -> None:
    limiter.enabled = True
    flask_app.config['RATELIMIT_DEFAULT_OPERATION'] = '2 per minute'
    statuses = [client.post(SATISFIABLE, data=_model_upload()).status_code for _ in range(3)]
    assert statuses[:2] == [200, 200]
    assert statuses[2] == 429


def test_expensive_tier_is_stricter(client: FlaskClient) -> None:
    limiter.enabled = True
    flask_app.config['RATELIMIT_DEFAULT_OPERATION'] = '100 per minute'
    flask_app.config['RATELIMIT_EXPENSIVE_OPERATION'] = '1 per minute'
    assert client.post(CONFIGURATIONS, data=_model_upload()).status_code == 200
    assert client.post(CONFIGURATIONS, data=_model_upload()).status_code == 429
    # The cheap tier is unaffected by the expensive one being exhausted.
    assert client.post(SATISFIABLE, data=_model_upload()).status_code == 200


def test_runner_kills_operation_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow_execute(*_args: Any) -> None:
        import time
        time.sleep(10)

    # The forked child inherits the patched module, so the patch applies there too.
    monkeypatch.setattr('flamapy.interfaces.rest.runner._execute', slow_execute)
    with pytest.raises(OperationTimeout):
        run_operation(VALID_MODEL, 'satisfiable', {}, timeout=1)


def test_timeout_maps_to_504(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def timing_out(model_path: str, operation_name: str, kwargs: dict[str, Any], timeout: int,
                   allow_malformed_model: Any) -> Any:
        raise OperationTimeout('too slow')

    flask_app.config['OPERATION_TIMEOUT'] = 1
    monkeypatch.setattr(operations_routes, 'run_operation', timing_out)
    response = client.post(SATISFIABLE, data=_model_upload())
    assert response.status_code == 504
    assert 'error' in response.get_json()


# --- parity with the Python facade: backend selection, provenance, plan, every method -------

import inspect

from flamapy.core.exceptions import FlamaException
from flamapy.interfaces.python.flamapy_feature_model import FLAMAFeatureModel

CONFIGURATIONS_NUMBER = '/api/v1/operations/configurations_number'
CORE_FEATURES = '/api/v1/operations/core_features'
COUNTERS = {'bdd', 'sdd', 'dnnf', 'pysat'}


def test_every_facade_method_has_a_route() -> None:
    rules = {rule.rule for rule in flask_app.url_map.iter_rules()}
    for name, method in inspect.getmembers(FLAMAFeatureModel, predicate=inspect.isfunction):
        if name.startswith('_') or getattr(method, '_facade_descriptor', None) is None:
            continue
        assert f'/api/v1/operations/{name}' in rules, name
        has_backend = 'backend' in inspect.signature(method).parameters
        assert (f'/api/v1/operations/{name}/plan' in rules) == has_backend, name


def test_result_carries_its_provenance_in_headers(client: FlaskClient) -> None:
    response = client.post(SATISFIABLE, data=_model_upload())
    assert response.status_code == 200
    assert response.get_json() is True
    assert response.headers['X-Flamapy-Plugin'] == 'pysat'
    assert response.headers['X-Flamapy-Backend'] == 'pysat'
    assert response.headers['X-Flamapy-Exact'] == 'true'
    assert response.headers['X-Flamapy-Planner'].startswith('auto: pysat')
    assert len(response.headers['X-Flamapy-Model-Hash']) >= 16
    assert response.headers['X-Flamapy-Artifact-Cache'] == 'false'


def test_auto_backend_reports_the_planner(client: FlaskClient) -> None:
    response = client.post(CONFIGURATIONS_NUMBER, data={**_model_upload(), 'backend': 'auto'})
    assert response.status_code == 200
    assert response.get_json() == 816
    # Which counter is cheapest depends on the optional plugins (flamapy-sdd and flamapy-dnnf).
    backend = response.headers['X-Flamapy-Backend']
    assert backend in COUNTERS
    assert response.headers['X-Flamapy-Planner'].startswith(f'auto: {backend}')


def test_cache_hit_keeps_the_provenance(client: FlaskClient) -> None:
    client.post(SATISFIABLE, data=_model_upload())
    hit = client.post(SATISFIABLE, data=_model_upload())
    assert hit.headers['X-Cache'] == 'HIT'
    assert hit.headers['X-Flamapy-Backend'] == 'pysat'


def test_the_planner_stays_exact_with_allow_partial_model(client: FlaskClient) -> None:
    data = {**_model_upload(), 'backend': 'auto', 'allow_partial_model': 'true'}
    response = client.post(CORE_FEATURES, data=data)
    assert response.status_code == 200
    assert response.headers['X-Flamapy-Planner'].startswith('auto:')
    assert response.headers['X-Flamapy-Exact'] == 'true'


def test_allow_partial_model_accepts_a_backend_below_the_model_level(client: FlaskClient) -> None:
    model = (b'features\n    A\n        mandatory\n            B {Fun 8}\n'
             b'constraints\n    B.Fun < 7\n')

    def post(**fields: str) -> Any:
        return client.post(SATISFIABLE, data={
            'model': (io.BytesIO(model), 'arithmetic.uvl'), 'backend': 'sat', **fields})

    refused = post()
    assert refused.status_code == 422
    assert 'allow_partial_model' in refused.get_json()['error']
    accepted = post(allow_partial_model='true')
    assert accepted.status_code == 200
    assert accepted.headers['X-Flamapy-Exact'] == 'false'
    assert json.loads(accepted.headers['X-Flamapy-Caveats']) == [
        "partial model: the 'sat' backend ignored 1 constraint(s)"]
    assert post(allow_approximate='true').status_code == 200  # its name in 2.9


def test_plan_endpoint_explains_the_choice(client: FlaskClient) -> None:
    response = client.post(CONFIGURATIONS_NUMBER + '/plan', data=_model_upload())
    assert response.status_code == 200
    plan = response.get_json()
    assert plan['backend'] in COUNTERS
    assert plan['plugin'] == plan['backend']
    assert plan['transformation_chain'] == ['fm', plan['backend']]
    assert 'estimated' in plan['rationale']
    assert plan['alternatives']
    assert isinstance(plan['estimated_cost_ms'], int)


def test_plan_only_exists_for_backend_selectable_operations(client: FlaskClient) -> None:
    response = client.post('/api/v1/operations/explain_void_model/plan', data=_model_upload())
    assert response.status_code == 404


def test_an_operation_that_cannot_run_is_a_422_with_a_reason(
        client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(model_path: Any, operation_name: str, kwargs: dict[str, Any], timeout: int,
                   allow_malformed_model: Any) -> Any:
        raise FlamaException("No installed backend can run 'configurations_number' on this model")

    monkeypatch.setattr(operations_routes, 'run_operation', failing)
    response = client.post(CONFIGURATIONS_NUMBER, data={**_model_upload(), 'backend': 'auto'})
    assert response.status_code == 422
    assert 'No installed backend' in response.get_json()['error']


@pytest.mark.parametrize('timeout', [0, 5])
def test_failing_producer_reports_its_reason(
        client: FlaskClient, monkeypatch: pytest.MonkeyPatch, timeout: int) -> None:
    from flamapy.interfaces.python import flamapy_feature_model as facade  # noqa: PLC0415
    name = FLAMAFeatureModel.generate_random_feature_model._facade_descriptor.operation

    class Refusing:
        def __getattr__(self, _setter: str) -> Any:
            return lambda *_args: None  # accepts every input setter

        def execute(self, _model: Any) -> None:
            raise FlamaException('cannot generate that model')

    Refusing.__name__ = name
    monkeypatch.setattr(facade._DISCOVERY, 'get_operations', lambda: [Refusing])
    flask_app.config['OPERATION_TIMEOUT'] = timeout
    response = client.post('/api/v1/operations/generate_random_feature_model',
                           data={'num_features': '6'})
    assert response.status_code == 422
    assert response.get_json()['error'] == 'cannot generate that model'


def _crashing_task() -> None:
    raise TypeError('plugin bug')


def _refusing_task() -> None:
    raise FlamaException('cannot run')


def test_child_process_keeps_crashes_apart_from_operation_errors() -> None:
    from flamapy.interfaces.rest.runner import OperationCrashed, _run_in_child  # noqa: PLC0415
    with pytest.raises(OperationCrashed):
        _run_in_child(_crashing_task, (), 5, 'crash')
    with pytest.raises(FlamaException, match='cannot run'):
        _run_in_child(_refusing_task, (), 5, 'refuse')
    assert not issubclass(OperationCrashed, FlamaException)


def test_crash_in_the_child_is_a_500_without_details(
        client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from flamapy.interfaces.rest import runner  # noqa: PLC0415

    def crashing(*_args: Any) -> Any:
        raise TypeError('secret internals')

    monkeypatch.setattr(runner, '_execute', crashing)
    flask_app.config['OPERATION_TIMEOUT'] = 5
    response = client.post(SATISFIABLE, data=_model_upload())
    assert response.status_code == 500
    assert 'secret' not in response.get_data(as_text=True)


def test_unknown_backend_is_rejected(client: FlaskClient) -> None:
    response = client.post(SATISFIABLE, data={**_model_upload(), 'backend': 'nope'})
    assert response.status_code == 400


def test_producer_needs_no_model_and_returns_uvl(client: FlaskClient) -> None:
    response = client.post('/api/v1/operations/generate_random_feature_model',
                           data={'num_features': '6', 'seed': '1'})
    assert response.status_code == 200
    assert response.get_json().startswith('features')


def test_transformer_returns_the_modified_model_as_uvl(client: FlaskClient) -> None:
    response = client.post('/api/v1/operations/generate_random_attribute',
                           data={**_model_upload(), 'name': 'cost', 'max_value': '9'})
    assert response.status_code == 200
    assert 'cost' in response.get_json()
    assert response.headers['X-Flamapy-Plugin'] == 'fm'


def test_language_level_is_serialised(client: FlaskClient) -> None:
    response = client.post('/api/v1/operations/language_level', data=_model_upload())
    assert response.status_code == 200
    assert response.get_json() == {'major': 'BOOLEAN', 'minors': []}


def test_json_parameters_are_parsed(client: FlaskClient) -> None:
    data = {**_model_upload(), 'configurations': '[{"A": true}, {"B": true}]', 't': '2'}
    response = client.post('/api/v1/operations/coverage', data=data)
    assert response.status_code == 200
    assert 0.0 < response.get_json() <= 1.0


def test_none_is_a_value_not_an_error(
        client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # Since 3.0 a failing operation raises, so None is what the operation answered.
    monkeypatch.setattr(operations_routes, 'run_operation', lambda *_args: (None, {}))
    response = client.post(SATISFIABLE, data=_model_upload())
    assert response.status_code == 200
    assert response.get_json() is None


def test_swagger_spec_lists_every_route(client: FlaskClient) -> None:
    spec = client.get('/apispec_1.json').get_json()
    assert '/api/v1/operations/generate_random_feature_model' in spec['paths']
    assert '/api/v1/operations/configurations_number/plan' in spec['paths']
    params = spec['paths']['/api/v1/operations/configurations_number']['post']['parameters']
    backend = next(p for p in params if p['name'] == 'backend')
    assert 'auto' in backend['enum']
    assert {'allow_partial_model', 'allow_malformed_model'} <= {p['name'] for p in params}


def test_a_malformed_model_is_a_400_unless_allowed(client: FlaskClient) -> None:
    model = 'features\n    R\n        optional\n            ñA\n            ñA\n'.encode()

    def post(url: str, **fields: str) -> Any:
        return client.post(url, data={'model': (io.BytesIO(model), 'm.uvl'), **fields})

    for url in (SATISFIABLE, f'{SATISFIABLE}/plan'):
        refused = post(url)
        assert refused.status_code == 400
        assert refused.get_json()['error'].startswith("Malformed model: feature '")
        assert post(url, allow_malformed_model='true').status_code == 200
    accepted = post(SATISFIABLE, allow_malformed_model='true')
    assert accepted.headers['X-Flamapy-Exact'] == 'false'
    assert 'is declared twice (lines 4 and 5)' in json.loads(accepted.headers['X-Flamapy-Caveats'])[0]
    assert post(SATISFIABLE).status_code == 400  # not answered from the cache


@pytest.mark.parametrize('backend', ['', 'sat', 'bdd', 'z3'])
def test_partial_configuration(client: FlaskClient, backend: str) -> None:
    def count(content: bytes) -> Any:
        data = {**_model_upload(), 'backend': backend,
                'partial_configuration': (io.BytesIO(content), 'partial.csvconf')}
        return client.post(CONFIGURATIONS_NUMBER, data=data)

    total = client.post(CONFIGURATIONS_NUMBER, data=_model_upload()).get_json()
    with_feature, without = count(b'BASIC,True\n'), count(b'BASIC,False\n')
    assert with_feature.status_code == without.status_code == 200
    assert with_feature.get_json() + without.get_json() == total
    assert with_feature.get_json() < total
    unknown = count(b'Unknown,True\n')
    assert unknown.status_code == 422
    assert 'Unknown' in unknown.get_json()['error']
