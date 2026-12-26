import pytest

from fitprint import _note


@pytest.fixture(autouse=True, scope="session")
def no_real_usage_counts(tmp_path_factory):
    """Whatever the person has turned on, tests never touch their own counts."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("config")))
        patch.setattr(_note, "_on", None)
        yield
