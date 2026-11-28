import pytest

from contextplate import frontmatter


def test_parses_common_shapes():
    meta, body = frontmatter.split(
        "---\n"
        "name: reviewer\n"
        'description: "Reviews: diffs"\n'
        "tools: [read, search]\n"
        "paths:\n"
        '  - "src/**/*.ts"\n'
        "  - tests/**\n"
        "metadata:\n"
        "  invocation: manual\n"
        '  argument-hint: "<task>"\n'
        "readonly: true\n"
        "claude.memory: project\n"
        "---\n"
        "# Body\n"
    )
    assert meta == {
        "name": "reviewer",
        "description": "Reviews: diffs",
        "tools": ["read", "search"],
        "paths": ["src/**/*.ts", "tests/**"],
        "metadata": {"invocation": "manual", "argument-hint": "<task>"},
        "readonly": True,
        "claude.memory": "project",
    }
    assert body == "# Body\n"


def test_no_frontmatter():
    meta, body = frontmatter.split("# Just text\n")
    assert meta is None and body == "# Just text\n"


def test_block_scalar_and_comments():
    meta, _ = frontmatter.split(
        "---\n# comment\ndescription: |\n  line one\n  line two\nx: 3  # trailing\n---\n"
    )
    assert meta == {"description": "line one\nline two\n", "x": 3}


def test_roundtrip_quotes_risky_values():
    meta = {
        "name": "a",
        "description": "Has: colon",
        "globs": ["**/*.py"],
        "flag": True,
        "metadata": {"k": "yes"},
    }
    text = frontmatter.compose(meta, "body\n")
    parsed, body = frontmatter.split(text)
    assert parsed == meta
    assert body.lstrip("\n") == "body\n"


def test_bad_frontmatter_raises():
    with pytest.raises(frontmatter.FrontmatterError):
        frontmatter.split("---\n  indented: wrong\n---\n")


def test_yaml_compatibility_if_available():
    yaml = pytest.importorskip("yaml")
    meta = {
        "name": "x",
        "description": 'Use for "where is X", or: y',
        "tools": ["read"],
        "metadata": {"invocation": "manual"},
    }
    text = frontmatter.dump(meta)
    assert yaml.safe_load(text.split("---\n")[1]) == meta
