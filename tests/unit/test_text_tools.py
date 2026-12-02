"""Tests for manage_text: parser, planners and preview/apply flow (no COM needed)."""

import pytest

from mcp_tools.decorators import set_current_adapter
from mcp_tools.text_logic import parse_text_ops, plan_find_replace, plan_renumber
from mcp_tools.tools import text as text_tool


def _texts(values):
    return [{"handle": f"H{i}", "text": v} for i, v in enumerate(values)]


# ---------- parser ----------


def test_parse_renumber_with_options_and_apply():
    ops = parse_text_ops("renumber|P-PARK-NUMB|48|marker=NEW|by=1|apply")
    assert ops == [
        {
            "action": "renumber",
            "layer": "P-PARK-NUMB",
            "start": "48",
            "marker": "NEW",
            "by": "1",
            "apply": True,
        }
    ]


def test_parse_set_keeps_value_literally():
    ops = parse_text_ops("set|2A4F| H=2.5 |apply")
    assert ops[0]["value"] == " H=2.5 "
    assert ops[0]["apply"] is True


def test_parse_skips_blank_and_comment_lines():
    ops = parse_text_ops("\n# check first\nlist|layer=A-TEXT\n")
    assert ops == [{"action": "list", "apply": False, "layer": "A-TEXT"}]


@pytest.mark.parametrize("bad", ["", "explode|x", "set|onlyhandle", "list|stray"])
def test_parse_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        parse_text_ops(bad)


# ---------- renumber ----------


def test_renumber_parking_insert_after_47():
    values = [str(n) for n in range(1, 101)] + ["NEW"]
    plan = plan_renumber(_texts(values), start=48, marker="NEW")
    assert plan["summary"] == {"texts_changed": 54, "lowest": 1, "highest": 101}
    assert plan["warnings"] == []
    news = {c["old"]: c["new"] for c in plan["changes"]}
    assert news["NEW"] == "48"
    assert news["48"] == "49"
    assert news["100"] == "101"
    assert "47" not in news


def test_renumber_reads_each_text_once():
    plan = plan_renumber(_texts(["48", "49"]), start=48)
    assert [c["new"] for c in plan["changes"]] == ["49", "50"]


def test_renumber_keeps_prefix_and_zero_padding():
    plan = plan_renumber(_texts(["P007", "P012", "P003"]), start=7, prefix="P")
    assert {c["old"]: c["new"] for c in plan["changes"]} == {
        "P007": "P008",
        "P012": "P013",
    }


def test_renumber_close_gap_with_negative_increment():
    plan = plan_renumber(_texts(["47", "49", "50"]), start=49, increment=-1)
    assert [c["new"] for c in plan["changes"]] == ["48", "49"]
    assert plan["warnings"] == []


def test_renumber_ignores_non_matching_text():
    plan = plan_renumber(_texts(["BAY 50", "50A", "60"]), start=48)
    assert [c["old"] for c in plan["changes"]] == ["60"]


def test_renumber_warns_missing_marker_and_duplicates():
    plan = plan_renumber(_texts(["48", "49", "49"]), start=48, marker="NEW")
    assert any("marker" in w for w in plan["warnings"])
    assert any("Duplicate" in w and "50" in w for w in plan["warnings"])


def test_renumber_rejects_zero_increment():
    with pytest.raises(ValueError):
        plan_renumber(_texts(["1"]), start=1, increment=0)


# ---------- find / replace ----------


def test_replace_is_case_insensitive_by_default():
    plan = plan_find_replace(_texts(["Rev b", "REV B", "other"]), "rev b", "REV C")
    assert [c["new"] for c in plan["changes"]] == ["REV C", "REV C"]


def test_replace_whole_only_matches_entire_value():
    plan = plan_find_replace(_texts(["DOOR", "DOOR SCHEDULE"]), "door", "D", whole=True)
    assert [c["old"] for c in plan["changes"]] == ["DOOR"]


def test_replace_treats_find_as_literal_and_warns_when_none():
    plan = plan_find_replace(_texts(["a.b", "axb"]), "a.b", "Z")
    assert [c["old"] for c in plan["changes"]] == ["a.b"]
    assert plan_find_replace(_texts(["x"]), "y", "z")["warnings"]


# ---------- preview / apply flow with a fake adapter ----------


class FakeAdapter:
    def __init__(self, values):
        self.texts = [
            {
                "handle": f"H{i}",
                "type": "TEXT",
                "text": v,
                "layer": "P-PARK-NUMB",
                "height": 2.5,
                "x": 0.0,
                "y": float(i),
            }
            for i, v in enumerate(values)
        ]
        self.applied = None

    def list_texts(self, layer=None, contains=None, text_type=None):
        return [
            t for t in self.texts if not layer or t["layer"].upper() == layer.upper()
        ]

    def set_text_values(self, changes):
        self.applied = changes
        return {"changed": len(changes), "failed": []}


def test_renumber_previews_without_apply():
    fake = FakeAdapter(["47", "48", "NEW"])
    set_current_adapter(fake)
    op = parse_text_ops("renumber|P-PARK-NUMB|48|marker=NEW")[0]
    result = text_tool._renumber(op)
    assert result["applied"] is False and result["would_change"] == 2
    assert fake.applied is None


def test_renumber_applies_with_apply():
    fake = FakeAdapter(["47", "48", "NEW"])
    set_current_adapter(fake)
    op = parse_text_ops("renumber|p-park-numb|48|marker=NEW|apply")[0]
    result = text_tool._renumber(op)
    assert result["applied"] is True and result["changed"] == 2
    assert fake.applied == {"H1": "49", "H2": "48"}


def test_set_reports_unknown_handle():
    set_current_adapter(FakeAdapter(["1"]))
    result = text_tool._set(parse_text_ops("set|ZZZ|x|apply")[0])
    assert result["success"] is False
