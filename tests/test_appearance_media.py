from io import BytesIO
from types import SimpleNamespace
from threading import Event

import pytest

from Stellarry_GNAT.web import background
from Stellarry_GNAT.user_data.archive import matching_databases


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("request_range,status,expected", [
    (None,200,b"0123456789"), ("bytes=1-3",206,b"123"), ("bytes=-2",206,b"89"),
    ("bytes=8-",206,b"89"), ("bytes=0-50",206,b"0123456789"), ("bytes=10-",416,b""),
    ("bytes=3-1",416,b""), ("bytes=-0",416,b""), ("bytes=-",416,b""),
])
def test_video_ranges(tmp_path, legacy, request_range, status, expected):
    path = tmp_path / ("appearance.media" if legacy else "带空格 视频.MP4")
    path.write_bytes((b"video/mp4\n" if legacy else b"")+b"0123456789")
    state = SimpleNamespace(agreement=SimpleNamespace(require=lambda:None), token="abc",
                            settings={"background_path":"" if legacy else str(path)},
                            data=tmp_path, _closing=Event())
    headers, codes = {}, []
    handler = SimpleNamespace(state=state, headers={"Range":request_range}, send_response=codes.append,
                              send_header=headers.__setitem__, end_headers=lambda:None, wfile=BytesIO())
    background.serve(handler,"abc")
    assert codes == [status]
    assert headers["Content-Length"] == str(len(expected))
    assert handler.wfile.getvalue() == expected
    if status == 206:
        assert headers["Accept-Ranges"] == "bytes"
        assert headers["Content-Type"] == "video/mp4"
    if status == 416:
        assert headers["Content-Range"] == "bytes */10"


def test_legacy_candidates_only_match_active_branch(tmp_path):
    branch = "user_data/game_runtime/V2.0/通用/Nromal/finder.sqlite3"
    active = tmp_path / "new" / branch
    old = tmp_path / "old" / branch
    other = tmp_path / "old" / branch.replace("Nromal","二筛")
    for file in (active, old, other):
        file.parent.mkdir(parents=True)
        file.touch()
    db = SimpleNamespace(path=active)
    for root in (tmp_path/"old", old.parents[4], old.parent):
        assert [x["path"] for x in matching_databases(db, root)] == [str(old)]
    assert not matching_databases(db, tmp_path/"new")
