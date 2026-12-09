import json
from pathlib import Path

import pytest

from contextplate import doctor
from contextplate.cli import main
from contextplate.config import ConfigError, load

from .conftest import read, read_json, run


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_extends_layers_config_and_content(tmp_path: Path):
    org = tmp_path / "org-pack"
    team = tmp_path / "team-pack"
    repo = tmp_path / "service"

    _write(
        org / "contextplate.toml",
        """
version = 1
[protect]
no_read = [".env", "secrets/**"]
no_edit = [".env", "prod/**"]

[mcp.servers.org-docs]
url = "https://org.example/mcp"
""",
    )
    _write(
        org / "rules/security.md",
        '---\ndescription: Org security baseline\npaths:\n  - "**"\n---\nNever log PII.\n',
    )
    _write(
        org / "agents/auditor.md",
        "---\nname: auditor\ndescription: Org security reviewer\ntools: [read, search]\nmodel: fast\n---\nCheck for compliance issues.\n",
    )

    _write(
        team / "contextplate.toml",
        """
version = 1
extends = ["../org-pack"]

[commands]
lint = "ruff check ."
""",
    )
    _write(
        team / "skills/release/SKILL.md",
        "---\nname: release\ndescription: Team release checklist\n---\nRun checks before tagging.\n",
    )

    assert (
        run("init", str(repo), "--preset", "python", "--harness", "claude,cursor", "--no-git") == 0
    )
    cfg_path = repo / ".agents/contextplate.toml"
    cfg_path.write_text(
        read(cfg_path).replace(
            "version = 1\n",
            'version = 1\nextends = ["../team-pack"]\n',
        ),
        encoding="utf-8",
    )
    # Repo overrides org-pack's security rule with same name
    _write(
        repo / ".agents/rules/security.md",
        '---\ndescription: Service security override\npaths:\n  - "src/**"\n---\nService-specific rule.\n',
    )

    assert run("sync", "-C", str(repo)) == 0
    cfg = load(repo)
    assert "secrets/**" in cfg.no_read
    assert "prod/**" in cfg.no_edit
    assert "org-docs" in cfg.mcp
    # Repo override wins for security.md
    assert "Service-specific rule." in read(repo / ".claude/rules/security.md")
    assert "Never log PII." not in read(repo / ".claude/rules/security.md")
    # Inherited agent & skill are rendered
    assert (repo / ".claude/agents/auditor.md").exists()
    assert (repo / ".cursor/agents/auditor.md").exists()
    assert (repo / ".claude/skills/release/SKILL.md").exists()
    mcp = read_json(repo / ".mcp.json")["mcpServers"]
    assert mcp["org-docs"]["url"] == "https://org.example/mcp"


def test_extends_detects_cycles_and_missing_dir(tmp_path: Path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    _write(a / ".agents/contextplate.toml", 'version = 1\nextends = ["../b"]\n')
    _write(b / ".agents/contextplate.toml", 'version = 1\nextends = ["../a"]\n')
    with pytest.raises(ConfigError, match="cycle"):
        load(a)

    c = tmp_path / "c"
    _write(c / ".agents/contextplate.toml", 'version = 1\nextends = ["../does-not-exist"]\n')
    with pytest.raises(ConfigError, match="not found"):
        load(c)


def test_doctor_detects_secrets_and_hidden_unicode(project: Path):
    rule = project / ".agents/rules/tests.md"
    fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
    rule.write_text(read(rule) + f"\n# key={fake_aws}\n", encoding="utf-8")
    agents = project / "AGENTS.md"
    agents.write_text(read(agents) + "\nHidden\u202eoverride\n", encoding="utf-8")

    rep = doctor.run(project, load(project))
    assert rep.has("fail")
    rule_ids = {f.rule_id for f in rep.findings if f.level == "fail"}
    assert "security/secret" in rule_ids
    assert "security/hidden-unicode" in rule_ids
    # Secret value must never be echoed into findings
    assert all(fake_aws not in f.message for f in rep.findings)


def test_doctor_json_and_sarif_output(project: Path, capsys):
    rc_json = main(["doctor", "-C", str(project), "--format", "json"])
    assert rc_json == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["status"] in ("ok", "warn")
    assert isinstance(out_json["findings"], list)

    rc_sarif = main(["doctor", "-C", str(project), "--format", "sarif"])
    assert rc_sarif == 0
    sarif = json.loads(capsys.readouterr().out)
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "ctxplate"
