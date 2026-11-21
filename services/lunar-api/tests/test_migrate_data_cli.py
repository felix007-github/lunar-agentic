from unittest.mock import patch

import pytest
from dotenv import dotenv_values

from lunar_api import migrate_data
from lunar_api.config import PROJECT_ROOT


def test_data_config_switch_preserves_other_values_and_original_backup(tmp_path):
    path = tmp_path / ".env"
    original = b"# local settings\nAI_MODEL='existing-model'\nDATA_DIR='previous'\n"
    path.write_bytes(original)
    target = tmp_path / "new-data"
    backup = migrate_data.write_data_config(path, target)
    assert backup.read_bytes() == original
    values = dotenv_values(path)
    assert values["AI_MODEL"] == "existing-model"
    assert (PROJECT_ROOT / values["DATA_DIR"]).resolve() == target.resolve()
    assert "# local settings" in path.read_text(encoding="utf-8")
    assert list(tmp_path.glob(".env.data-migration-*.tmp")) == []


def test_new_data_config_only_adds_data_location(tmp_path):
    path = tmp_path / ".env"
    assert migrate_data.write_data_config(path, tmp_path / "data") is None
    assert set(dotenv_values(path)) == {"DATA_DIR"}


def test_migration_refuses_live_business_api_before_copy():
    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def settimeout(self, _value):
            pass

        def connect_ex(self, address):
            return 0 if address[1] == 18888 else 1

    with patch.object(migrate_data.socket, "socket", return_value=Connection()):
        with pytest.raises(RuntimeError, match="18888"):
            migrate_data.require_stopped(18888)


def test_archive_discovery_keeps_controlled_evidence_separate(tmp_path):
    (tmp_path / "services/legal-search/.data-demo/from-review").mkdir(parents=True)
    (tmp_path / "frontend/.cache/evaluations-browser").mkdir(parents=True)
    result = migrate_data.discover_archives(tmp_path)
    assert set(result) == {"demos/from-review/search", "reports/browser-evaluations"}
    assert all(path.is_dir() for path in result.values())
