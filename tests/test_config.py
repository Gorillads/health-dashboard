from pathlib import Path

from healthdash.config import Secrets, load_config


def test_defaults_without_file(tmp_path):
    cfg = load_config(tmp_path / "missing.toml")
    assert cfg.paths.db_path == Path("data") / "healthdash.sqlite"
    assert cfg.paths.backup_dir is None


def test_example_config_parses():
    cfg = load_config(Path(__file__).parent.parent / "config.example.toml")
    assert cfg.targets.protein_g > 0
    assert cfg.paths.backup_dir is None


def test_secret_not_in_repr(monkeypatch):
    monkeypatch.setenv("HEVY_API_KEY", "super-secret-value")
    s = Secrets(_env_file=None)
    assert s.hevy_api_key.get_secret_value() == "super-secret-value"
    assert "super-secret-value" not in repr(s)


def test_empty_values_count_as_not_set(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("HEVY_API_KEY=\nGOOGLE_OAUTH_CLIENT_FILE=\nMACROSFIRST_API_KEY=\n")
    for k in ("HEVY_API_KEY", "GOOGLE_OAUTH_CLIENT_FILE", "MACROSFIRST_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    s = Secrets(_env_file=env)
    assert s.hevy_api_key is None
    assert s.google_oauth_client_file is None
    assert s.macrosfirst_api_key is None
