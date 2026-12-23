import pytest
from position import FILE_NAME, Position, load_position, save_position

POSITION = Position("abc", "2026-01-31T10:20:30.123456789Z", 2)


def test_saved_position_loads_back_the_same(tmp_path):
    save_position(str(tmp_path), Position("old", "2025-01-01T00:00:00.000000000Z", 1))
    save_position(str(tmp_path), POSITION)

    assert load_position(str(tmp_path)) == POSITION
    assert [path.name for path in tmp_path.iterdir()] == [FILE_NAME]


def test_missing_file_means_no_position(tmp_path):
    assert load_position(str(tmp_path)) is None


@pytest.mark.parametrize(
    "content",
    [
        "",
        "{not json",
        "[]",
        "{}",
        '{"container_id": "abc", "time": "yesterday", "count": 1}',
        '{"container_id": "abc", "time": "2026-01-31T10:20:30Z", "count": null}',
    ],
)
def test_damaged_file_means_no_position(tmp_path, content):
    (tmp_path / FILE_NAME).write_text(content)

    assert load_position(str(tmp_path)) is None
