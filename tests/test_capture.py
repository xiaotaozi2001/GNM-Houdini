import subprocess

import numpy as np
import pytest

from gnm_face import capture


def test_continuous_tracking(video, request):
    from gnm.prediction.gnm_loader import load_gnm_from_remote
    from gnm.shape import gnm_numpy

    clip = request.config.getoption("--tracking-video")
    if clip is None:
        clip = video
    frames, times, _ = capture._read_video(clip, None)
    head = load_gnm_from_remote(
        gnm_numpy.GNM, gnm_numpy.GNMMajorVersion.V4, gnm_numpy.GNMVariant.HEAD
    )
    selection = request.config.getoption("--face-box")
    data, _ = capture._track(frames, head, selection)
    boxes = np.asarray(data.boxes.xyxy)[0, :, 0]
    assert len(boxes) == len(times) and np.all(data.boxes.mask)
    assert np.isfinite(boxes).all() and np.all(boxes[:, 2:] > boxes[:, :2])
    if selection:
        center = (boxes[0,:2] + boxes[0,2:]) / 2
        assert np.all(center >= selection[:2]) and np.all(center <= selection[2:])
        overlap = np.minimum(boxes[:-1,2:], boxes[1:,2:]) - np.maximum(boxes[:-1,:2], boxes[1:,:2])
        assert np.all(overlap > 0)
    valid = np.asarray(data.landmarks.mask)[0, :, 0]
    points = np.asarray(data.landmarks.points)[0, :, 0]
    assert len(points) == len(times) and valid.any(axis=1).all()
    assert np.isfinite(points[valid]).all()
    print(f"跟踪通过 {len(times)} 帧，每帧最少 {valid.sum(axis=1).min()} 个有效关键点")


def _timestamps(video):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "frame=best_effort_timestamp_time", "-of", "default=nw=1:nk=1",
            str(video),
        ],
        capture_output=True, check=True, text=True,
    )
    times = np.asarray(result.stdout.splitlines(), dtype=np.float64)
    return times - times[0]


def test_video_timing(video):
    expected = _timestamps(video)
    count = len(expected) // 2
    frames, times, fps = capture._read_video(video, count)
    assert len(frames) == len(times) == count
    assert frames[0].dtype == np.uint8 and frames[0].shape[-1] == 3
    assert not np.array_equal(frames[0], frames[-1])
    np.testing.assert_allclose(times, expected[:count], rtol=0, atol=1e-6)
    np.testing.assert_allclose(1 / fps, np.mean(np.diff(expected)), atol=1e-6)


def test_variable_frame_rate(video, tmp_path):
    # 保留样片的原始显示时间，每三帧去掉一帧，产生非零起点和不等间隔。
    clip = tmp_path / "说话片段.mkv"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video), "-an",
            "-vf", r"select=mod(n\,3)", "-fps_mode", "vfr", "-frames:v", "8",
            "-codec:v", "ffv1", "-threads", "1", str(clip),
        ],
        check=True,
    )
    expected = _timestamps(clip)
    assert np.ptp(np.diff(expected)) > 1e-6
    _, times, _ = capture._read_video(clip, None)
    np.testing.assert_allclose(times, expected, rtol=0, atol=1e-6)


def test_invalid_input_is_not_published(tmp_path, video):
    source = tmp_path / video.name
    output = tmp_path / "capture.npz"
    with pytest.raises(FileNotFoundError):
        capture.run(source, output)
    source.touch()
    with pytest.raises(ValueError, match="为空"):
        capture.run(source, output)
    with pytest.raises(ValueError, match="max_frames"):
        capture.run(video, output, max_frames=0)
    assert not output.exists()


def test_capture(video, capture_file):
    from gnm.shape import gnm_numpy
    from gnm.shape.conversion.openxr.openxr_conversion import OpenXRConversion
    from gnm_face.schema import validate_capture

    result = validate_capture(capture_file)
    count = len(result["times"])
    assert count > 1
    np.testing.assert_allclose(result["times"], _timestamps(video)[:count], atol=1e-6)
    assert np.any(np.diff(result["expression"], axis=0))
    assert np.any(np.diff(result["openxr"], axis=0))
    version = gnm_numpy.GNMMajorVersion.V4
    xr = gnm_numpy.GNM.from_remote(version, gnm_numpy.GNMVariant.OPENXR_HEAD)
    np.testing.assert_array_equal(result["openxr_names"], xr.expression_names)
    joints = result["joint_names"].tolist()
    expected = OpenXRConversion.from_remote(version).pca_to_openxr(
        result["expression"],
        left_eye_rotation=result["rotations"][:, joints.index("left_eye")],
        right_eye_rotation=result["rotations"][:, joints.index("right_eye")],
    )
    np.testing.assert_allclose(result["openxr"], expected, atol=1e-6)
    original = capture_file.read_bytes()
    with pytest.raises(FileExistsError):
        capture.run(video, capture_file)
    assert capture_file.read_bytes() == original
