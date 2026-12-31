import subprocess

import pytest

from gnm_face import capture, rig
from gnm_face.schema import validate_capture


def test_missing_face(video, tmp_path):
    corner = tmp_path / "画面边角.mkv"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video), "-an", "-frames:v", "2",
            "-vf", "crop=iw/5:ih/5:0:0", "-codec:v", "ffv1", str(corner),
        ],
        check=True,
    )
    output = tmp_path / "capture.npz"
    with pytest.raises(ValueError, match="人脸"):
        capture.run(corner, output)
    assert not output.exists()


def test_reject_incompatible_data(capture_file, tmp_path):
    directory = tmp_path / "角色"
    rig.prepare(capture_file, directory, "head")
    with pytest.raises(ValueError, match="格式"):
        validate_capture(directory / "rig.npz")
    with pytest.raises(ValueError, match="不支持"):
        rig.prepare(capture_file, tmp_path / "wrong", "unknown")
    result = tmp_path / "重新发布.npz"
    capture._publish(result, validate_capture(capture_file))
    assert result.read_bytes() == capture_file.read_bytes()
