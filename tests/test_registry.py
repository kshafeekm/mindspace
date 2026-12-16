from mindspace.tools import registry


def tool(name):
    registry._load_all()
    return registry.TOOLS[name]


def test_all_skills_have_tools():
    registry._load_all()
    skills = {t.skill for t in registry.TOOLS.values()}
    assert skills == set(registry.SKILLS)


def test_validate_missing_and_types():
    t = tool("type")
    assert "Missing" in registry.validate(t, {})
    assert registry.validate(t, {"text": "hi"}) is None
    args = {"text": "hi", "element": "3"}
    assert registry.validate(t, args) is None and args["element"] == 3   # numeric strings are coerced
    assert "should be" in registry.validate(t, {"text": "hi", "element": "three"})
    assert "valid JSON" in registry.validate(t, {"_raw": "{\"te"})


def test_validate_enum():
    t = tool("scroll")
    assert registry.validate(t, {"direction": "down"}) is None
    assert "must be one of" in registry.validate(t, {"direction": "sideways"})


def test_specs_are_json_schema():
    for spec in registry.specs_for(list(registry.SKILLS)):
        assert spec.parameters["type"] == "object"
        assert set(spec.parameters["required"]) <= set(spec.parameters["properties"])
