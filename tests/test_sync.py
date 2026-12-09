import json
from pathlib import Path

from .conftest import read, read_json, read_toml, run, set_config


def test_source_edit_propagates(project: Path):
    rule = project / ".agents/rules/tests.md"
    rule.write_text(read(rule) + "- New rule line.\n", encoding="utf-8")
    assert run("sync", "--check", "-C", str(project)) == 1
    assert run("sync", "-C", str(project)) == 0
    for out in (
        ".claude/rules/tests.md",
        ".cursor/rules/tests.mdc",
        ".github/instructions/tests.instructions.md",
    ):
        assert "- New rule line." in read(project / out)


def test_user_edit_to_generated_file_is_never_clobbered(project: Path):
    gen = project / ".cursor/rules/tests.mdc"
    gen.write_text(read(gen) + "\nmy local tweak\n", encoding="utf-8")
    rule = project / ".agents/rules/tests.md"
    rule.write_text(read(rule) + "- Another.\n", encoding="utf-8")
    run("sync", "-C", str(project))
    text = read(gen)
    assert "my local tweak" in text and "- Another." not in text
    run("sync", "--force", "-C", str(project))
    text = read(gen)
    assert "my local tweak" not in text and "- Another." in text


def test_formatter_reflow_is_not_a_conflict(project: Path):
    gen = project / ".claude/rules/tests.md"
    gen.write_text(read(gen).replace("\n- ", "\n\n- "), encoding="utf-8")  # whitespace-only change
    assert run("sync", "--check", "-C", str(project)) == 0


def test_disable_harness_removes_only_unmodified_files(project: Path):
    kept = project / ".gemini/agents/reviewer.md"
    kept.write_text(read(kept) + "\nlocal\n", encoding="utf-8")
    assert run("disable", "gemini", "-C", str(project)) == 0
    assert not (project / ".gemini/agents/researcher.md").exists()
    assert kept.exists()
    assert not (project / ".gemini/settings.json").exists()  # created by contextplate, nothing left
    assert run("enable", "gemini", "-C", str(project)) == 0
    assert (project / ".gemini/agents/researcher.md").exists()


def test_json_merge_keeps_user_keys(project: Path):
    path = project / ".claude/settings.json"
    data = read_json(path)
    data["permissions"]["deny"].append("Bash(rm -rf *)")
    data["model"] = "my-choice"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    set_config(project, '"uv.lock",\n', "")
    assert run("sync", "-C", str(project)) == 0
    data = read_json(path)
    assert "Bash(rm -rf *)" in data["permissions"]["deny"]
    assert data["model"] == "my-choice"
    assert (
        "Edit(uv.lock)" not in data["permissions"]["deny"]
    )  # removed because we no longer manage it


def test_blocks_keep_user_text(project: Path):
    agents = project / "AGENTS.md"
    agents.write_text(
        read(agents).replace("## Conventions", "## Conventions\n- My own convention."),
        encoding="utf-8",
    )
    gi = project / ".gitignore"
    gi.write_text("node_modules/\n" + read(gi), encoding="utf-8")
    set_config(project, 'test = "pytest -q"', 'test = "pytest -x"')
    assert run("sync", "-C", str(project)) == 0
    text = read(agents)
    assert "- My own convention." in text and "- Test: `pytest -x`" in text
    assert read(gi).startswith("node_modules/\n")


def test_mcp_rendered_per_harness(project: Path):
    cfg = project / ".agents/contextplate.toml"
    cfg.write_text(
        read(cfg)
        + '\n[mcp.servers.docs]\nurl = "https://example.com/mcp"\nheaders = { Authorization = "Bearer ${DOCS_TOKEN}" }\n'
        + '[mcp.servers.local]\ncommand = "npx"\nargs = ["-y", "tool"]\nenv = { KEY = "${KEY}" }\n',
        encoding="utf-8",
    )
    assert run("sync", "-C", str(project)) == 0
    claude = read_json(project / ".mcp.json")["mcpServers"]
    assert claude["docs"] == {
        "type": "http",
        "url": "https://example.com/mcp",
        "headers": {"Authorization": "Bearer ${DOCS_TOKEN}"},
    }
    assert claude["local"]["type"] == "stdio"
    cursor = read_json(project / ".cursor/mcp.json")["mcpServers"]
    assert cursor["docs"]["headers"]["Authorization"] == "Bearer ${env:DOCS_TOKEN}"
    gemini = read_json(project / ".gemini/settings.json")
    assert gemini["mcpServers"]["docs"]["httpUrl"] == "https://example.com/mcp"
    assert gemini["context"]["fileName"] == ["AGENTS.md", "GEMINI.md"]
    codex = read_toml(project / ".codex/config.toml")["mcp_servers"]
    assert codex["docs"] == {"url": "https://example.com/mcp", "bearer_token_env_var": "DOCS_TOKEN"}
    assert codex["local"]["args"] == ["-y", "tool"]


def test_codex_config_respects_existing_servers(project: Path):
    path = project / ".codex/config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text('model = "x"\n\n[mcp_servers.docs]\ncommand = "mine"\n', encoding="utf-8")
    cfg = project / ".agents/contextplate.toml"
    cfg.write_text(
        read(cfg) + '\n[mcp.servers.docs]\nurl = "https://example.com/mcp"\n', encoding="utf-8"
    )
    run("sync", "-C", str(project))
    data = read_toml(path)  # still valid TOML: no duplicate table
    assert data["mcp_servers"]["docs"] == {"command": "mine"}


def test_index_modes(project: Path):
    set_config(project, 'index = "compact"', 'index = "full"')
    run("sync", "-C", str(project))
    assert "`researcher`: Read-only exploration" in read(project / "AGENTS.md")
    set_config(project, 'index = "full"', 'index = "off"')
    run("sync", "-C", str(project))
    assert "ctxplate:begin index" not in read(project / "AGENTS.md")


def test_check_exit_code_reports_drift(project: Path):
    (project / ".claude/rules/tests.md").unlink()
    assert run("sync", "--check", "-C", str(project)) == 1


def test_cursor_and_copilot_hooks_generated(project: Path):
    cursor_hooks = read_json(project / ".cursor/hooks.json")
    assert cursor_hooks["version"] == 1
    assert "beforeReadFile" in cursor_hooks["hooks"]
    assert "preToolUse" in cursor_hooks["hooks"]
    assert "afterFileEdit" in cursor_hooks["hooks"]
    copilot_hooks = read_json(project / ".github/hooks/contextplate.json")
    assert copilot_hooks["version"] == 1
    assert copilot_hooks["hooks"]["preToolUse"][0]["type"] == "command"
    hook_cfg = read_json(project / ".agents/hooks/config.json")
    assert ".env" in hook_cfg["no_read"]


def test_cursor_description_with_colon_is_valid_yaml(project: Path):
    import pytest

    yaml = pytest.importorskip("yaml")
    rule = project / ".agents/rules/tests.md"
    rule.write_text(
        read(rule).replace("description: Test conventions", 'description: "Tests: conventions"'),
        encoding="utf-8",
    )
    run("sync", "-C", str(project))
    head = read(project / ".cursor/rules/tests.mdc").split("---\n")[1]
    assert (
        yaml.safe_load(
            head.replace("globs: ", "globs: '", 1).replace("\nalwaysApply", "'\nalwaysApply")
        )["description"]
        == "Tests: conventions"
    )
