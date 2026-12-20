import trmask


def test_version_is_a_semver_like_string() -> None:
    assert trmask.__version__.count(".") == 2
