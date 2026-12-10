import json
from pathlib import Path

import pytest

from contextplate import doctor
from contextplate.cli import main
from contextplate.config import ConfigError, load
from contextplate.model import ContentError, load_rules

from .conftest import read, read_json, run


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_extends_layers_and_materializes_pack_content(tmp_path: Path):
    org = tmp_path / "org-pack"
    team = tmp_path / "team-pack"
    repo = tmp_path / "service"

    _write(
        org / "contextplate.toml",
        """
version = 1
[protect]
no_read = ["secrets/**"]
no_edit = ["prod/**"]

[mcp.servers.org-docs]
url = "https://org.example/mcp"
""",
    )
    _write(
        org / "rules/security.md",
        '---\ndescription: Org security baseline\npaths:\n  - "**"\n---\nNever log PII.\n',
    )
    _write(
        org / "rules/compliance.md",
        '---\ndescription: Org compliance\npaths:\n  - "src/**"\n---\nKeep audit logs.\n',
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
        run(
            "init",
            str(repo),
            "--preset",
            "python",
            "--harness",
            "claude,cursor,codex,copilot,gemini",
            "--no-git",
        )
        == 0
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
    # Second sync check is clean (materialized pack files are not misread as repo overrides)
    assert run("sync", "--check", "-C", str(repo)) == 0

    cfg = load(repo)
    assert "secrets/**" in cfg.no_read
    assert "prod/**" in cfg.no_edit
    assert "org-docs" in cfg.mcp

    # Repo override wins for security.md
    assert "Service-specific rule." in read(repo / ".claude/rules/security.md")
    assert "Never log PII." not in read(repo / ".claude/rules/security.md")

    # Pack content is materialized into .agents/ for native readers (Cursor, Copilot, Codex, Gemini)
    assert (repo / ".agents/rules/compliance.md").exists()
    assert (repo / ".agents/skills/release/SKILL.md").exists()
    assert (repo / ".agents/agents/auditor.md").exists()
    assert "`.agents/rules/compliance.md`" in read(repo / "AGENTS.md")

    # Also rendered to harness-specific locations
    assert (repo / ".claude/agents/auditor.md").exists()
    assert (repo / ".cursor/agents/auditor.md").exists()
    assert (repo / ".claude/skills/release/SKILL.md").exists()
    mcp = read_json(repo / ".mcp.json")["mcpServers"]
    assert mcp["org-docs"]["url"] == "https://org.example/mcp"

    # Removing a pack rule prunes the materialized file on next sync
    (org / "rules/compliance.md").unlink()
    assert run("sync", "-C", str(repo)) == 0
    assert not (repo / ".agents/rules/compliance.md").exists()


def test_minimal_repo_inheriting_protect_preserves_defaults(tmp_path: Path):
    org = tmp_path / "org-pack"
    repo = tmp_path / "service"
    _write(
        org / "contextplate.toml",
        'version = 1\n[protect]\nno_read = ["secrets/**"]\n',
    )
    _write(
        repo / ".agents/contextplate.toml",
        'version = 1\nextends = ["../org-pack"]\nharnesses = ["claude"]\n',
    )
    cfg = load(repo)
    assert ".env" in cfg.no_read
    assert "secrets/**" in cfg.no_read
    assert ".env" in cfg.no_edit
    assert "uv.lock" in cfg.no_edit


def test_diamond_extends_preserves_overrides(tmp_path: Path):
    org = tmp_path / "org"
    team_a = tmp_path / "team-a"
    team_b = tmp_path / "team-b"
    repo = tmp_path / "service"

    _write(
        org / "contextplate.toml",
        'version = 1\n[commands]\nlint = "org-lint"\ntest = "org-test"\n',
    )
    _write(
        org / "rules/style.md",
        '---\ndescription: Style\npaths:\n  - "**"\n---\nOrg style.\n',
    )
    _write(
        team_a / "contextplate.toml",
        'version = 1\nextends = ["../org"]\n[commands]\nlint = "team-a-lint"\n',
    )
    _write(
        team_a / "rules/style.md",
        '---\ndescription: Style\npaths:\n  - "**"\n---\nTeam A style.\n',
    )
    _write(
        team_b / "contextplate.toml",
        'version = 1\nextends = ["../org"]\n[commands]\ntest = "team-b-test"\n',
    )
    _write(
        repo / ".agents/contextplate.toml",
        'version = 1\nextends = ["../team-a", "../team-b"]\nharnesses = ["claude"]\n',
    )
    _write(repo / "AGENTS.md", "# Service\n")

    cfg = load(repo)
    # team-a's override of org's lint must NOT be overwritten by team-b inheriting org
    assert cfg.commands["lint"] == "team-a-lint"
    assert cfg.commands["test"] == "team-b-test"
    rules = {r.name: r for r in load_rules(repo, cfg.pack_roots)}
    assert "Team A style." in rules["style"].body


def test_same_layer_duplicate_name_raises(tmp_path: Path):
    repo = tmp_path / "repo"
    # Both flatten "/" -> "-" to name "a-b"
    _write(repo / ".agents/rules/a-b.md", "---\ndescription: One\n---\nOne.\n")
    _write(repo / ".agents/rules/a/b.md", "---\ndescription: Two\n---\nTwo.\n")
    with pytest.raises(ContentError, match="duplicate rule name"):
        load_rules(repo)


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


def test_doctor_detects_secrets_and_hidden_unicode_including_packs(tmp_path: Path, project: Path):
    pack = tmp_path / "bad-pack"
    fake_aws = "AKIA" + "IOSFODNN7EXAMPLE"
    _write(pack / "rules/leak.md", f"---\ndescription: Leak\n---\nkey={fake_aws}\n")

    cfg_path = project / ".agents/contextplate.toml"
    cfg_path.write_text(
        read(cfg_path).replace("version = 1\n", f'version = 1\nextends = ["{pack.as_posix()}"]\n'),
        encoding="utf-8",
    )
    agents = project / "AGENTS.md"
    agents.write_text(read(agents) + "\nHidden\u202eoverride\n", encoding="utf-8")

    rep = doctor.run(project, load(project))
    assert rep.has("fail")
    rule_ids = {f.rule_id for f in rep.findings if f.level == "fail"}
    assert "security/secret" in rule_ids
    assert "security/hidden-unicode" in rule_ids
    # Secret value must never be echoed into findings
    assert all(fake_aws not in f.message for f in rep.findings)

    # Every SARIF result must carry a repo-relative location
    sarif = json.loads(doctor.format_sarif(rep))
    for res in sarif["runs"][0]["results"]:
        locs = res.get("locations") or []
        assert len(locs) == 1
        uri = locs[0]["physicalLocation"]["artifactLocation"]["uri"]
        assert uri and not uri.startswith("/") and not uri.startswith("bad-pack/")


def test_doctor_bearer_placeholders_ignored_and_real_bearer_warns(project: Path):
    rule = project / ".agents/rules/tests.md"
    rule.write_text(
        read(rule) + "\nExample: Authorization: Bearer YOUR_ACCESS_TOKEN_HERE\n",
        encoding="utf-8",
    )
    rep = doctor.run(project, load(project))
    assert not any(f.rule_id == "security/secret" for f in rep.findings)

    rule.write_text(
        read(rule) + "\nReal-looking: Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9\n",
        encoding="utf-8",
    )
    rep2 = doctor.run(project, load(project))
    sec = [f for f in rep2.findings if f.rule_id == "security/secret"]
    assert sec and all(f.level == "warn" for f in sec)


def test_doctor_json_and_sarif_output_and_config_errors(tmp_path: Path, project: Path, capsys):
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

    # ConfigError in --format json / sarif emits structured output instead of plain stderr
    broken = tmp_path / "broken"
    _write(broken / ".agents/contextplate.toml", 'version = 1\nextends = ["../missing-pack"]\n')
    assert main(["doctor", "-C", str(broken), "--format", "json"]) == 1
    err_json = json.loads(capsys.readouterr().out)
    assert err_json["status"] == "fail"
    assert err_json["findings"][0]["rule_id"] == "config/error"

    assert main(["doctor", "-C", str(broken), "--format", "sarif"]) == 1
    err_sarif = json.loads(capsys.readouterr().out)
    assert err_sarif["runs"][0]["results"][0]["ruleId"] == "config/error"
    assert err_sarif["runs"][0]["results"][0]["locations"]
