import pytest

from gmail_attachments_mcp_server import cli


def test_help_describes_both_directory_settings(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--help"])

    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    assert "--download-dir" in out
    assert "--agent-dir" in out
