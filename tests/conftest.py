import pytest

from tests.samples import build_project


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A sample project that is the only folder the servers may read."""
    folder = tmp_path.resolve() / "project"
    folder.mkdir()
    monkeypatch.setenv("ATLAS_ALLOWED_ROOTS", str(folder))
    monkeypatch.setenv("ATLAS_WORKSPACE", str(folder))

    return build_project(folder)
