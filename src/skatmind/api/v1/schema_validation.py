import json
from collections.abc import Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from importlib import resources
from importlib.resources.abc import Traversable
from threading import RLock
from typing import Any

from skatmind.errors import (
    SkatMindInvariantError,
    SkatMindResourceError,
    SkatMindSchemaError,
)

_INPUT_SCHEMA_NAME = "input.schema.json"
_OUTPUT_SCHEMA_NAME = "output.schema.json"
_SCOPED_RESOURCES = ContextVar("checked_schema_resources", default=None)


@contextmanager
def _share_checked_resources():
    """Pin only the resource directory for one explicit synchronous scope."""
    token = _SCOPED_RESOURCES.set(())
    try:
        yield
    finally:
        _SCOPED_RESOURCES.reset(token)


def _schema_resource_root() -> Traversable:
    from skatmind import schema_resources

    try:
        return resources.files(schema_resources)
    except (ModuleNotFoundError, OSError, TypeError) as error:
        raise SkatMindResourceError(str(error)) from error


def _read_schema(resource: Traversable) -> tuple[bytes, dict[str, Any]]:
    try:
        raw = resource.read_bytes()
        content = raw.decode("utf-8")
    except OSError as error:
        raise SkatMindResourceError(str(error)) from error
    except UnicodeDecodeError as error:
        raise SkatMindInvariantError(
            f"Packaged schema {resource.name!r} is not valid UTF-8: {error}."
        ) from error
    try:
        schema = json.loads(content)
    except json.JSONDecodeError as error:
        raise SkatMindInvariantError(
            f"Packaged schema {resource.name!r} is not valid JSON: {error}."
        ) from error
    if not isinstance(schema, dict):
        raise SkatMindInvariantError(
            f"Packaged schema {resource.name!r} must contain a JSON object."
        )
    return raw, schema


def _reject_schema_retrieval(uri: str):
    from referencing.exceptions import NoSuchResource

    raise NoSuchResource(ref=uri)


class _RegistryCache:
    """One fully checked inventory, shared only across byte-identical cold loads."""

    def __init__(self):
        self._lock = RLock()
        self._checked = None

    def validator_for(self, schema_name: str):
        from jsonschema import Draft202012Validator, FormatChecker

        scope = _SCOPED_RESOURCES.get()
        root = scope[1] if scope and scope[0] is self else _schema_resource_root()
        schemas = _package_schemas(root, schema_name)
        inventory = tuple((name, raw) for name, raw, _ in schemas)
        with self._lock:
            if self._checked is None or self._checked[0] != inventory:
                self._checked = inventory, _checked_package_resources(schemas)
            registry, by_name = self._checked[1]
        if scope is not None:
            _SCOPED_RESOURCES.set((self, root))
        return Draft202012Validator(
            by_name[schema_name], registry=registry,
            format_checker=FormatChecker() if schema_name == _INPUT_SCHEMA_NAME else None,
        )


class _ValidatorCache:
    def __init__(self):
        self.cache_clear()

    def cache_clear(self) -> None:
        # Replace both levels together. In-flight loads finish in the old cache.
        self._lookup = lru_cache(maxsize=3)(_RegistryCache().validator_for)

    def cache_info(self):
        return self._lookup.cache_info()

    def __call__(self, schema_name: str):
        return self._lookup(schema_name)


_validator_for = _ValidatorCache()


def _package_schemas(
    resource_root: Traversable, schema_name: str,
) -> list[tuple[str, bytes, dict[str, Any]]]:
    try:
        schema_resources = sorted(
            (
                resource
                for resource in resource_root.iterdir()
                if resource.name.endswith(".schema.json") and resource.is_file()
            ),
            key=lambda resource: resource.name,
        )
    except OSError as error:
        raise SkatMindResourceError(str(error)) from error
    if schema_name not in {resource.name for resource in schema_resources}:
        raise SkatMindResourceError(f"Schema resource not found: {schema_name!r}.")
    return [(resource.name, *_read_schema(resource)) for resource in schema_resources]


def _checked_package_resources(schemas: list[tuple[str, bytes, dict[str, Any]]]):
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError
    from referencing import Registry, Resource
    from referencing.exceptions import CannotDetermineSpecification
    from referencing.jsonschema import UnknownDialect

    registry_resources = []
    schema_ids: set[str] = set()
    for name, _, schema in schemas:
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as error:
            raise SkatMindInvariantError(
                f"Packaged schema {name!r} is invalid: {error.message}"
            ) from error
        schema_id = schema.get("$id")
        if not isinstance(schema_id, str) or not schema_id:
            raise SkatMindInvariantError(
                f"Packaged schema {name!r} requires a non-empty $id."
            )
        if schema_id in schema_ids:
            raise SkatMindInvariantError(f"Packaged schema $id {schema_id!r} is duplicated.")
        schema_ids.add(schema_id)
        try:
            registry_resources.append((schema_id, Resource.from_contents(schema)))
        except (CannotDetermineSpecification, UnknownDialect) as error:
            raise SkatMindInvariantError(
                f"Packaged schema {name!r} has no supported specification."
            ) from error
    registry = Registry(retrieve=_reject_schema_retrieval).with_resources(
        registry_resources
    )
    return registry, {name: schema for name, _, schema in schemas}


def _sortable_path(path: Iterable[object]) -> tuple[tuple[int, int | str], ...]:
    return tuple(
        (0, token) if type(token) is int else (1, str(token))
        for token in path
    )


def _error_sort_key(error) -> tuple[object, ...]:
    return (
        _sortable_path(error.absolute_path),
        _sortable_path(error.absolute_schema_path),
        error.message,
    )


def _json_pointer(path: Iterable[object]) -> str:
    tokens = (
        str(token).replace("~", "~0").replace("/", "~1")
        for token in path
    )
    return "".join(f"/{token}" for token in tokens)


def _validate_document(document: object, *, schema_name: str) -> None:
    from referencing.exceptions import Unresolvable

    validator = _validator_for(schema_name)
    try:
        errors = sorted(validator.iter_errors(document), key=_error_sort_key)
    except Unresolvable as error:
        raise SkatMindResourceError(
            f"Packaged schema resource is unavailable: {error}"
        ) from error
    if errors:
        error = errors[0]
        raise SkatMindSchemaError(
            error.message,
            path=_json_pointer(error.absolute_path),
        )


def validate_input_document(document: object) -> None:
    _validate_document(document, schema_name=_INPUT_SCHEMA_NAME)


def validate_output_document(document: object) -> None:
    _validate_document(document, schema_name=_OUTPUT_SCHEMA_NAME)
