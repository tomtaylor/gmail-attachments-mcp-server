import stat

import pytest
from google.oauth2.credentials import Credentials

from gmail_attachments_mcp_server import auth


@pytest.fixture
def config_dir(tmp_path):
    return tmp_path / "config"


def credentials(**overrides):
    return Credentials(
        **{
            "token": "short-lived",
            "refresh_token": "long-lived",
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": "client",
            "client_secret": "secret",
            "scopes": [auth.SCOPE],
            "account": "me@example.com",
        }
        | overrides
    )


def test_saved_credentials_can_be_loaded(config_dir):
    auth.save_credentials(config_dir, credentials())

    loaded = auth.load_credentials(config_dir)
    assert loaded.refresh_token == "long-lived"
    assert loaded.account == "me@example.com"
    assert loaded.scopes == [auth.SCOPE]


def test_only_the_user_can_read_saved_credentials(config_dir):
    auth.save_credentials(config_dir, credentials())
    token_file = config_dir / "token.json"
    token_file.chmod(0o644)

    auth.save_credentials(config_dir, credentials(refresh_token="newer"))

    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700
    assert [path.name for path in config_dir.iterdir()] == ["token.json"]
    assert auth.load_credentials(config_dir).refresh_token == "newer"


def test_missing_credentials_explain_how_to_sign_in(config_dir):
    with pytest.raises(auth.AuthError, match="gmail-attachments-mcp-server auth") as error:
        auth.load_credentials(config_dir)

    assert str(config_dir) not in str(error.value)


@pytest.mark.parametrize("content", ["", "not json", "[]", "{}", '{"client_id": "x"}'])
def test_damaged_credentials_explain_how_to_sign_in(config_dir, content):
    config_dir.mkdir()
    (config_dir / "token.json").write_text(content)

    with pytest.raises(auth.AuthError, match="gmail-attachments-mcp-server auth"):
        auth.load_credentials(config_dir)


def test_config_inside_the_download_directory_is_refused(tmp_path):
    downloads = tmp_path / "downloads"

    for config in (downloads, downloads / "config", downloads / "x" / ".." / "config"):
        with pytest.raises(ValueError, match="inside the download directory"):
            auth.check_config_is_private(config, downloads)


def test_config_reached_through_a_symlink_into_downloads_is_refused(tmp_path):
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (tmp_path / "link").symlink_to(downloads)

    with pytest.raises(ValueError):
        auth.check_config_is_private(tmp_path / "link" / "config", downloads)


def test_config_elsewhere_is_allowed(tmp_path):
    auth.check_config_is_private(tmp_path / "downloads-config", tmp_path / "downloads")


def test_default_config_dir_follows_xdg(tmp_path):
    name = "gmail-attachments-mcp-server"
    assert auth.default_config_dir({"XDG_CONFIG_HOME": "/xdg"}).as_posix() == f"/xdg/{name}"
    assert auth.default_config_dir({"HOME": "/home/me"}).as_posix().endswith(f"/.config/{name}")
