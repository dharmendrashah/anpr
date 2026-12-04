import json

from export_schema import CONTRACT, SCHEMA_PATH, build_schema, render


def test_the_committed_schema_matches_the_python_models() -> None:
    """If this fails, run `uv run python tools/export_schema.py` and `pnpm gen:types`."""
    assert SCHEMA_PATH.exists(), "run tools/export_schema.py"
    assert SCHEMA_PATH.read_text() == render()


def test_every_contract_model_is_defined_and_required() -> None:
    schema = build_schema()
    definitions = schema["$defs"]
    assert isinstance(definitions, dict)
    for model in CONTRACT:
        assert model.__name__ in definitions
    assert set(json.loads(render())["required"]) == {m.__name__ for m in CONTRACT}
