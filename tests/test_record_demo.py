import pytest

from scripts.record_demo import verify


def test_demo_format():
    stream = dict(
        codec_name="h264",
        pix_fmt="yuv420p",
        width=1920,
        height=1080,
        avg_frame_rate="30/1",
        nb_frames="750",
    )
    info = {"streams": [stream], "format": {"duration": "25.0"}}
    verify(info)
    for key, bad in [
        ("width", 1280),
        ("height", 720),
        ("avg_frame_rate", "25/1"),
        ("codec_name", "vp9"),
        ("pix_fmt", "yuv444p"),
        ("nb_frames", "700"),
    ]:
        with pytest.raises(ValueError):
            verify(dict(info, streams=[{**stream, key: bad}]))
    with pytest.raises(ValueError):
        verify(dict(info, format={"duration": "31"}))
