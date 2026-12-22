from typing import Any, Callable, Optional

from flamapy.core import exceptions as core_exceptions
from flamapy.core.exceptions import FlamaException, MalformedModelError, OperationTimeout
from flamapy.core.isolation import IsolatedCall
from flamapy.interfaces.python.flamapy_feature_model import FLAMAFeatureModel


class ModelParseError(Exception):
    """The uploaded model could not be parsed, or is malformed; the message says why."""


class OperationCrashed(RuntimeError):
    """The operation failed with an unexpected error (a bug, not a FlamaException). Never a
    FlamaException, so it reaches the generic 500 handler without exposing its message."""


__all__ = [
    'ModelParseError', 'OperationCrashed', 'OperationTimeout', 'run_operation', 'run_plan']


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


def _run_in_child(task: Callable[..., Any], args: tuple[Any, ...], timeout: int,
                  label: str) -> Any:
    """Run ``task(*args)`` in a child process that is killed after ``timeout`` seconds. A
    timeout of 0 runs the task inline.

    Errors come back as :class:`ModelParseError`, :class:`FlamaException` (the operation could
    not run, with its reason; :class:`OperationTimeout` is one) or, from a child,
    :class:`OperationCrashed` (anything else)."""
    if timeout <= 0:
        return task(*args)
    try:
        return IsolatedCall(
            task, *args, timeout=timeout, label=f"Operation '{label}'").result()
    except core_exceptions.OperationCrashed as exc:
        raise OperationCrashed(str(exc)) from exc
    except (FlamaException, ModelParseError):
        raise
    except Exception as exc:
        raise OperationCrashed(f'{type(exc).__name__}: {exc}') from exc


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
