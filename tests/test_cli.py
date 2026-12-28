from pathlib import Path

import pytest

from gmail_attachments_mcp_server import cli


@pytest.fixture
def started(monkeypatch):
    """Captures the settings the server would start with, instead of running it."""
    calls = []
    monkeypatch.setattr(cli, "run_server", lambda *args: calls.append(args))
    return calls


def failure(capsys, argv, env=None):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv, env or {})
    assert exit_info.value.code not in (0, None)
    return capsys.readouterr().err


def test_help_describes_both_directory_settings(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--help"], {})

    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    assert "--download-dir" in out
    assert "--agent-dir" in out


def test_flags_configure_the_server(started):
    cli.main(["--download-dir", "/host", "--agent-dir", "/mnt", "--config-dir", "/config"], {})

    assert started == [(Path("/host"), "/mnt", Path("/config"))]


def test_environment_configures_the_server(started):
    cli.main([], {
        "GMAIL_ATTACHMENTS_DOWNLOAD_DIR": "/host",
        "GMAIL_ATTACHMENTS_AGENT_DIR": "/mnt",
        "GMAIL_ATTACHMENTS_CONFIG_DIR": "/config",
    })

    assert started == [(Path("/host"), "/mnt", Path("/config"))]


def test_flags_win_over_the_environment(started):
    cli.main(["--download-dir", "/flag"], {"GMAIL_ATTACHMENTS_DOWNLOAD_DIR": "/env"})

    assert started[0][0] == Path("/flag")


def test_home_directory_shorthand_is_expanded(started):
    cli.main([], {"GMAIL_ATTACHMENTS_DOWNLOAD_DIR": "~/attachments"})

    assert started[0][:2] == (Path.home() / "attachments", None)


def test_download_dir_is_required(capsys, started):
    assert "--download-dir" in failure(capsys, [])
    assert started == []


def test_relative_agent_dir_is_refused(capsys):
    assert "absolute" in failure(capsys, ["--download-dir", "/host", "--agent-dir", "mnt"])


def test_config_inside_downloads_is_refused(capsys, tmp_path):
    argv = ["--download-dir", str(tmp_path), "--config-dir", str(tmp_path / "config")]

    assert "inside the download directory" in failure(capsys, argv)


@pytest.mark.parametrize("before", [True, False])
def test_auth_signs_in_and_names_the_account(monkeypatch, capsys, before):
    calls = []

    def sign_in(client_secrets, config_dir, use_browser):
        assert use_browser
        calls.append((client_secrets, config_dir))
        return "me@example.com"

    monkeypatch.setattr(cli.auth, "sign_in", sign_in)
    config = ["--config-dir", "/config"]
    argv = ["auth", "--client-secrets", "/secrets.json"]

    cli.main(config + argv if before else argv + config, {})

    assert calls == [(Path("/secrets.json"), Path("/config"))]
    assert "me@example.com" in capsys.readouterr().out


def test_auth_can_be_told_not_to_use_a_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(
        cli.auth, "sign_in", lambda *args, use_browser: calls.append(use_browser)
    )

    cli.main(["auth", "--client-secrets", "/secrets.json", "--no-browser"], {})

    assert calls == [False]


@pytest.mark.parametrize("content", [None, "not json", '{"web": {}}'])
def test_auth_explains_a_bad_client_secrets_file(capsys, tmp_path, content):
    secrets = tmp_path / "secrets.json"
    if content is not None:
        secrets.write_text(content)

    error = failure(
        capsys, ["auth", "--client-secrets", str(secrets), "--config-dir", str(tmp_path / "c")]
    )
    assert "Desktop" in error and "Traceback" not in error
