import csv
import io
import json

from allocations_rp_api_sdk import models as m

from rpapi_cli import output


def render(records, fmt, **kwargs):
    buffer = io.StringIO()
    output.emit(records, fmt, out=buffer, **kwargs)
    return buffer.getvalue()


ROWS = [
    {"id": 1, "name": "alpha", "tags": ["a", "b"], "owner": {"login": "x"}, "note": None, "ok": True},
    {"id": 2, "name": "b" * 80, "tags": [], "owner": {"login": "y"}, "note": "n", "ok": False},
]


def test_json_is_an_array_and_detail_is_one_object():
    assert json.loads(render(ROWS, "json")) == ROWS
    assert json.loads(render(ROWS[0], "json", detail=True)) == ROWS[0]


def test_jsonl_one_object_per_line():
    lines = render(iter(ROWS), "jsonl").splitlines()
    assert [json.loads(line) for line in lines] == ROWS


def test_csv_header_rows_and_nested_values_json_encoded():
    rows = list(csv.reader(io.StringIO(render(ROWS, "csv", columns=("id", "tags", "owner", "note")))))
    assert rows[0] == ["id", "tags", "owner", "note"]
    assert rows[1] == ["1", '["a","b"]', '{"login":"x"}', ""]


def test_table_aligns_truncates_and_marks_null():
    lines = render(ROWS, "table", columns=("id", "name", "note", "ok", "tags")).splitlines()
    assert lines[0].split() == ["ID", "NAME", "NOTE", "OK", "TAGS"]
    assert "-" in lines[1].split() and "a,b" in lines[1]
    assert "…" in lines[2] and len(lines[2]) < 120
    assert "true" in lines[1] and "false" in lines[2]


def test_fields_use_dotted_paths_and_override_defaults():
    out = render(ROWS, "csv", fields=["id", "owner.login"], columns=("name",))
    assert out.splitlines() == ["id,owner.login", "1,x", "2,y"]
    assert json.loads(render(ROWS, "json", fields=["owner.login"])) == [{"owner.login": "x"}, {"owner.login": "y"}]


def test_dotted_path_across_a_list_collects_each_element():
    data = {"resources": [{"n": "a"}, {"n": "b"}]}
    assert output.lookup(data, "resources.n") == ["a", "b"]


def test_default_columns_registry_is_keyed_by_model_class():
    record = m.UserResponse(person_id=7, central_username="jd", first_name="J", last_name="D", email="j@d", rp_person_ids=["L7"], rp_state="normal", notification_version=3)
    header = render([record], "csv").splitlines()[0].split(",")
    assert header == list(output.DEFAULT_COLUMNS[m.UserResponse])


def test_unregistered_model_falls_back_to_at_most_eight_scalar_fields():
    record = m.Country(id=1, name="X", code="9X")
    assert render([record], "csv").splitlines()[0] == "id,name,code"
    wide = {f"f{i}": i for i in range(12)} | {"nested": {"a": 1}}
    assert len(output.fallback_columns(wide)) == 8 and "nested" not in output.fallback_columns(wide)


def test_detail_table_renders_sections_and_small_tables():
    data = {"id": 1, "org": {"name": "N"}, "rows": [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}], "tags": ["t1", "t2"]}
    text = render(data, "table", detail=True)
    assert "org:" in text and "  name  N" in text
    assert "rows (2):" in text and "A  B" in text
    assert "tags  t1,t2" in text


def test_empty_table_prints_nothing_and_empty_json_is_an_array():
    assert render([], "table") == ""
    assert json.loads(render([], "json")) == []
