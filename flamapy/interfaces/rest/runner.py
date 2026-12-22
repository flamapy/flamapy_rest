import multiprocessing
from typing import Any, Callable, Optional

from flamapy.core.exceptions import FlamaException, MalformedModelError
from flamapy.interfaces.python.flamapy_feature_model import FLAMAFeatureModel


class OperationTimeout(Exception):
    """The operation exceeded the configured time budget and was killed."""


class ModelParseError(Exception):
    """The uploaded model could not be parsed, or is malformed; the message says why."""


class OperationCrashed(RuntimeError):
    """The operation failed with an unexpected error (a bug, not a FlamaException). Never a
    FlamaException, so it reaches the generic 500 handler without exposing its message."""


# What an operation run hands back: the two halves of the facade's OperationResult envelope, the
# value and the provenance (plugin, backend, exact, planner rationale, wall time, model hash).
Outcome = tuple[Any, dict[str, Any]]


def _load(model_path: str, allow_malformed_model: Optional[bool]) -> FLAMAFeatureModel:
    try:
        return FLAMAFeatureModel(model_path, allow_malformed_model=allow_malformed_model)
    except MalformedModelError as exc:
        raise ModelParseError(str(exc)) from exc
    except FlamaException as exc:
        raise ModelParseError(f'The uploaded model could not be parsed: {exc}') from exc


def _execute(model_path: Optional[str], operation_name: str, kwargs: dict[str, Any],
             allow_malformed_model: Optional[bool]) -> Outcome:
    # A producer (generate_random_feature_model) is a static facade method: no model.
    target = FLAMAFeatureModel if model_path is None else _load(model_path, allow_malformed_model)
    envelope = getattr(target, operation_name)(**kwargs)
    provenance = envelope.to_dict()
    provenance.pop('value', None)
    return envelope.value, provenance


def _plan(model_path: str, operation_name: str,
          allow_malformed_model: Optional[bool]) -> dict[str, Any]:
    feature_model = _load(model_path, allow_malformed_model)
    chosen = feature_model.plan(operation_name)
    return {'operation': operation_name, **chosen.to_dict(feature_model.fm_model.get_extension())}


def _child(conn: Any, task: Callable[..., Any], args: tuple[Any, ...]) -> None:
    try:
        conn.send(('ok', task(*args)))
    except ModelParseError as exc:
        conn.send(('parse_error', str(exc)))
    except FlamaException as exc:
        conn.send(('flama_error', str(exc)))
    except Exception as exc:  # pylint: disable=broad-except
        conn.send(('crash', f'{type(exc).__name__}: {exc}'))
    finally:
        conn.close()


def _run_in_child(task: Callable[..., Any], args: tuple[Any, ...], timeout: int,
                  label: str) -> Any:
    """Run ``task(*args)`` enforcing ``timeout`` seconds by executing it in a forked child
    process: solver code is CPU-bound C that threads or signals cannot reliably interrupt,
    but a child process can always be killed. A timeout of 0 runs the task inline.

    Errors come back as :class:`ModelParseError`, :class:`FlamaException` (the operation could
    not run, with its reason) or :class:`OperationCrashed` (anything else), with the same types
    whether the task ran in a child or inline."""
    if timeout <= 0:
        return task(*args)

    ctx = multiprocessing.get_context('fork')
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_child, args=(child_conn, task, args))
    process.start()
    child_conn.close()
    try:
        if not parent_conn.poll(timeout):
            raise OperationTimeout(f"Operation '{label}' exceeded the {timeout}s time limit")
        status, payload = parent_conn.recv()
    finally:
        if process.is_alive():
            process.terminate()
        process.join()
        parent_conn.close()

    if status == 'parse_error':
        raise ModelParseError(payload)
    if status == 'flama_error':
        raise FlamaException(payload)
    if status == 'crash':
        raise OperationCrashed(payload)
    return payload


def run_operation(
    model_path: Optional[str], operation_name: str, kwargs: dict[str, Any], timeout: int,
    allow_malformed_model: Optional[bool] = None,
) -> Outcome:
    """Parse the model (none for a producer) and run the operation under the time budget;
    returns the value and its provenance."""
    result: Outcome = _run_in_child(
        _execute, (model_path, operation_name, kwargs, allow_malformed_model), timeout,
        operation_name)
    return result


def run_plan(model_path: str, operation_name: str, timeout: int,
             allow_malformed_model: Optional[bool] = None) -> dict[str, Any]:
    """Parse the model and ask the query planner which backend would run the operation."""
    chosen: dict[str, Any] = _run_in_child(
        _plan, (model_path, operation_name, allow_malformed_model), timeout, operation_name)
    return chosen
