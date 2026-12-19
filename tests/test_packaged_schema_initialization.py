import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
from threading import Barrier, Event
from zipfile import Path as ZipPath
from zipfile import ZipFile

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry

from skatmind.api.v1 import ExecutionOptionsV1, execute, execute_document, parse_request
from skatmind.api.v1 import schema_validation as backend
from skatmind.api.v1.session.schema_validation import validate_session_create_document
from skatmind.errors import SkatMindInvariantError, SkatMindResourceError, SkatMindSchemaError

INPUT = "input.schema.json"
OUTPUT = "output.schema.json"
SESSION = "session.schema.json"
OTHER = "unrelated.schema.json"
BASE = "https://example.local/skatmind/"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(autouse=True)
def clear_validators():
    backend._validator_for.cache_clear()
    yield
    backend._validator_for.cache_clear()


def example(name):
    return json.loads((EXAMPLES / name).read_bytes())


def schema(name, **fields):
    return json.dumps({
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": BASE + name, **fields,
    }).encode()


@pytest.fixture
def inventory(tmp_path, monkeypatch):
    for name in (INPUT, OUTPUT, OTHER):
        (tmp_path / name).write_bytes(schema(name, type="object"))
    monkeypatch.setattr(backend, "_schema_resource_root", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def work(monkeypatch):
    checks, registries, documents = [], [], []
    check = Draft202012Validator.check_schema
    register = Registry.with_resources
    validate = Draft202012Validator.iter_errors

    def checked(value, *args, **kwargs):
        checks.append(value.get("$id"))
        return check(value, *args, **kwargs)

    def registered(self, pairs):
        pairs = tuple(pairs)
        # Exclude jsonschema's own meta-schema and single-resource registrations.
        if not self and any(uri.startswith(BASE) for uri, _ in pairs):
            registries.append(tuple(uri for uri, _ in pairs))
        return register(self, pairs)

    def validated(self, instance, *args, **kwargs):
        identifier = self.schema.get("$id", self.schema.get("$ref", ""))
        if identifier.startswith(BASE):
            documents.append((identifier.removeprefix(BASE), instance))
        return validate(self, instance, *args, **kwargs)

    monkeypatch.setattr(Draft202012Validator, "check_schema", staticmethod(checked))
    monkeypatch.setattr(Registry, "with_resources", registered)
    monkeypatch.setattr(Draft202012Validator, "iter_errors", validated)
    return checks, registries, documents


@pytest.mark.parametrize("session_first", [False, True])
def test_real_three_roots_check_once_and_validate_every_document(work, session_first):
    checks, registries, documents = work
    resources = sorted((p for p in backend._schema_resource_root().iterdir()
                        if p.name.endswith(".schema.json") and p.is_file()), key=lambda p: p.name)
    ids = [json.loads(p.read_bytes())["$id"] for p in resources]
    root = example("opponent_statistics.json")
    session = example("session_create_live.json")
    definition = SESSION + "#/$defs/session_create_input"
    expected = [definition, INPUT, OUTPUT] if session_first else [INPUT, OUTPUT, definition]
    for _ in range(2):
        if session_first:
            validate_session_create_document(session)
        execute_document(root)
        if not session_first:
            validate_session_create_document(session)
    assert checks == ids
    assert registries == [tuple(ids)]
    assert [name for name, _ in documents] == expected * 2
    assert backend._validator_for(SESSION).format_checker is None
    with pytest.raises(SkatMindSchemaError):
        validate_session_create_document({})
    with pytest.raises(SkatMindSchemaError):
        backend.validate_output_document({})
    with pytest.raises(SkatMindSchemaError):
        parse_request({})
    assert [name for name, _ in documents[-3:]] == [definition, OUTPUT, INPUT]
    assert checks == ids


def test_direct_request_and_artifact_are_checked_separately(work):
    _, _, documents = work
    request = parse_request(example("training_dataset_normal_play.json"))
    options = {"operation": "historical_opponent_statistics_aggregation",
               "export_opponent_statistics": True}
    for enabled in (False, True):
        result = execute(request, options=ExecutionOptionsV1(
            validate_output=enabled, workflow_options=options))
        assert result.artifacts
    assert [name for name, _ in documents] == [INPUT, INPUT, INPUT, OUTPUT, INPUT]
    assert documents[-1][1] == result.to_dict()["artifacts"][0]["document"]


def test_output_first_format_errors_order_pointer_and_reset(inventory, work):
    checks, registries, _ = work
    for name in (INPUT, OUTPUT):
        (inventory / name).write_bytes(schema(name, properties={
            "z": {"type": "integer"}, "a/~": {"format": "date"},
        }))
    value = {"a/~": "bad date"}
    backend.validate_output_document(value)
    for document in (value, {"z": "bad", **value}):
        with pytest.raises(SkatMindSchemaError, match="is not a 'date'") as error:
            backend.validate_input_document(document)
        assert error.value.path == "/a~1~0"
    ids = [BASE + name for name in (INPUT, OUTPUT, OTHER)]
    assert checks == ids and registries == [tuple(ids)]
    backend._validator_for.cache_clear()
    backend.validate_input_document({})
    backend.validate_output_document({})
    assert checks == ids * 2 and registries == [tuple(ids)] * 2


def test_same_length_invalid_unrelated_replacement_and_repair(inventory):
    backend.validate_input_document({})
    path = inventory / OTHER
    original = path.read_bytes()
    invalid = original.replace(b'"object"', b'"objeCt"')
    assert original != invalid and len(original) == len(invalid)
    path.write_bytes(invalid)
    with pytest.raises(SkatMindInvariantError, match="unrelated.schema.json.*invalid"):
        backend.validate_output_document({})
    path.write_bytes(original)
    backend.validate_output_document({})


def test_renamed_resource_and_valid_replacement_require_fresh_checks(inventory, work):
    checks, registries, _ = work
    (inventory / SESSION).write_bytes(schema(SESSION))
    backend.validate_input_document({})
    (inventory / OTHER).rename(inventory / "renamed.schema.json")
    backend.validate_output_document({})
    (inventory / SESSION).write_bytes(schema(SESSION, type="integer"))
    assert not backend._validator_for(SESSION).is_valid({})
    assert len(registries) == 3 and len(checks) == 12


@pytest.mark.parametrize(("content", "message"), [
    (b"\xff", "not valid UTF-8"),
    (b"{", "not valid JSON"),
    (b"[]", "JSON object"),
    (schema(OTHER, type=1), "is invalid"),
    (schema(OTHER, **{"$id": ""}), "non-empty"),
    (schema(INPUT), "duplicated"),
    (schema(OTHER, **{"$schema": "https://example.invalid/draft"}), "supported specification"),
])
def test_bad_addition_is_never_admitted_and_can_be_repaired(inventory, content, message):
    backend.validate_input_document({})
    added = inventory / "added.schema.json"
    added.write_bytes(content)
    for _ in range(2):
        with pytest.raises(SkatMindInvariantError, match=message):
            backend.validate_output_document({})
    added.write_bytes(schema(added.name))
    backend.validate_output_document({})


def test_missing_root_directory_and_unreadable_file_then_retry(inventory, monkeypatch):
    backend.validate_input_document({})
    hidden = inventory / "hidden"
    (inventory / OUTPUT).rename(hidden)
    with pytest.raises(SkatMindResourceError, match="Schema resource not found"):
        backend.validate_output_document({})
    hidden.rename(inventory / OUTPUT)
    for method in ("iterdir", "read_bytes"):
        with monkeypatch.context() as patch:
            def unavailable(*args):
                raise PermissionError("access denied")

            patch.setattr(Path, method, unavailable)
            with pytest.raises(SkatMindResourceError, match="access denied"):
                backend.validate_output_document({})
    backend.validate_output_document({})


def test_removed_local_reference_does_not_resolve_from_previous_registry(inventory):
    (inventory / OUTPUT).write_bytes(schema(OUTPUT, **{"$ref": OTHER}))
    backend.validate_input_document({})
    (inventory / OTHER).rename(inventory / "ignored.txt")
    with pytest.raises(SkatMindResourceError, match="unavailable"):
        backend.validate_output_document({})


def test_nested_scopes_and_non_filesystem_contexts(inventory, monkeypatch):
    (inventory / SESSION).write_bytes(schema(SESSION, type="object"))
    with backend._share_checked_resources():
        backend.validate_input_document({})
        with ZipFile(inventory / "replacement.zip", "w") as archive:
            for name in (INPUT, OUTPUT, OTHER, SESSION):
                archive.writestr(name, schema(name, type="integer"))
        with ZipFile(inventory / "replacement.zip") as archive, monkeypatch.context() as patch:
            patch.setattr(backend, "_schema_resource_root", lambda: ZipPath(archive))
            with backend._share_checked_resources():
                backend.validate_output_document(1)
                with pytest.raises(SkatMindSchemaError):
                    backend.validate_output_document({})
        assert backend._validator_for(SESSION).is_valid({})


def test_concurrent_compatible_cold_builds_and_warm_validation(inventory, work, monkeypatch):
    checks, registries, _ = work
    (inventory / SESSION).write_bytes(schema(SESSION, type="object"))
    together = Barrier(3, timeout=15)

    def root():
        together.wait()
        return inventory

    monkeypatch.setattr(backend, "_schema_resource_root", root)
    names = (SESSION, INPUT, OUTPUT)
    with ThreadPoolExecutor(max_workers=3) as pool:
        validators = list(pool.map(backend._validator_for, names))
        assert len(checks) == 4 and len(registries) == 1
        original = Draft202012Validator.iter_errors

        def overlap(self, *args, **kwargs):
            together.wait()
            return original(self, *args, **kwargs)

        monkeypatch.setattr(Draft202012Validator, "iter_errors", overlap)

        def warm(name):
            return backend._validator_for(name).is_valid({})

        assert all(pool.map(warm, names))
        assert all(backend._validator_for(name) is v
                   for name, v in zip(names, validators, strict=True))
        assert len(checks) == 4 and len(registries) == 1


def test_overlapping_failure_in_a_different_inventory_is_isolated(inventory, monkeypatch):
    other = inventory / "other"
    other.mkdir()
    (other / OUTPUT).write_bytes(schema(OUTPUT, type="integer"))
    (other / OTHER).write_bytes(schema(OTHER, type="broken"))
    directory = ContextVar("directory", default=inventory)
    entered, competing = Event(), Event()
    check = Draft202012Validator.check_schema

    def pause(value, *args, **kwargs):
        if value.get("type") == "broken":
            entered.set()
            assert competing.wait(15)
        return check(value, *args, **kwargs)

    def other_context():
        directory.set(other)
        backend.validate_output_document(1)

    def root():
        if directory.get() == inventory:
            competing.set()
        return directory.get()

    monkeypatch.setattr(backend, "_schema_resource_root", root)
    monkeypatch.setattr(Draft202012Validator, "check_schema", staticmethod(pause))
    with ThreadPoolExecutor(max_workers=2) as pool:
        failed = pool.submit(other_context)
        assert entered.wait(15)
        passed = pool.submit(backend.validate_input_document, {})
        with pytest.raises(SkatMindInvariantError, match="invalid"):
            failed.result()
        passed.result()
    (other / OTHER).write_bytes(schema(OTHER))
    other_context()
    with pytest.raises(SkatMindSchemaError):
        backend.validate_output_document({})
    backend.validate_input_document({})


def test_reset_during_initialization_cannot_repopulate_new_cache(inventory, monkeypatch):
    entered, release = Event(), Event()
    check = Draft202012Validator.check_schema

    def pause(value, *args, **kwargs):
        if not entered.is_set():
            entered.set()
            assert release.wait(15)
        return check(value, *args, **kwargs)

    monkeypatch.setattr(Draft202012Validator, "check_schema", staticmethod(pause))
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(backend.validate_input_document, {})
        assert entered.wait(15)
        backend._validator_for.cache_clear()
        (inventory / INPUT).write_bytes(schema(INPUT, type="integer"))
        release.set()
        old.result()
    backend.validate_input_document(1)
    with pytest.raises(SkatMindSchemaError):
        backend.validate_input_document({})
