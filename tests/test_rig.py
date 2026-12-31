import numpy as np
import pytest
from gnm.shape import gnm_numpy
from gnm.shape.conversion.openxr.openxr_to_pca.openxr_to_pca_converter import OpenXRToPCAConverter
from scipy.spatial.transform import Rotation

from gnm_face import rig
from gnm_face.runtime import Rig, SMOOTH_MS
from gnm_face.schema import validate_capture


def _official_rotations(model, data, frame, gaze):
    # 以官方模型实际输入坐标系验证旋转，Body 要求骨骼局部轴角。
    poses = np.zeros((model.num_joints, 3), dtype=np.float32)
    for name, vector in zip(data["joint_names"], data["rotations"][frame]):
        rotation = Rotation.from_rotvec(vector)
        if name == "neck":
            rotation = Rotation.from_euler("x", 180, degrees=True) * rotation
        if name in ("left_eye", "right_eye"):
            horizontal, vertical = gaze[:2] if name == "left_eye" else gaze[2:]
            rotation = Rotation.from_euler("xy", [-vertical, horizontal], degrees=True) * rotation
        poses[model.joint_names.index(name)] = rotation.as_rotvec()
    if model.rotation_frame == gnm_numpy.JointRotationFrame.BONE_ALIGNED:
        return model.world_aligned_to_bone_aligned_rotations(poses)
    return poses


def _compare(actual, expected):
    max_mm = np.linalg.norm(actual - expected, axis=1).max() * 1000
    assert max_mm <= 0.1
    return max_mm


def test_missing_files(tmp_path):
    with pytest.raises(FileNotFoundError, match="rig.npz"):
        Rig(tmp_path)
    with pytest.raises(FileNotFoundError, match="capture.npz"):
        rig.prepare(tmp_path / "capture.npz", tmp_path / "actor", "head")
    assert not (tmp_path / "actor").exists()


def test_stabilize(capture_file, tmp_path):
    directory = rig.prepare(capture_file, tmp_path / "filtered", "head")
    player = Rig(directory)
    offsets = np.zeros(68)
    gaze = np.zeros(4)
    raw = np.stack([player.vertices(t, offsets, 1, gaze) for t in player.times])
    filtered = np.stack([
        player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS) for t in player.times
    ])
    idx = player.groups["skin"]
    assert np.linalg.norm(np.diff(filtered[:, idx], n=2, axis=0)) < np.linalg.norm(
        np.diff(raw[:, idx], n=2, axis=0)
    )
    for frame in (0, len(raw)//2, -1):
        t = player.times[frame]
        np.testing.assert_array_equal(
            player.vertices(t, offsets, 1, gaze, smooth_ms=(0, 0, 0, 0)), raw[frame]
        )
        np.testing.assert_array_equal(player.vertices(t, offsets, 1, gaze), raw[frame])
        np.testing.assert_array_equal(
            player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS, strength=0), raw[frame]
        )
        np.testing.assert_array_equal(
            player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS, strength=1), filtered[frame]
        )
        full = player._pose(frame, SMOOTH_MS)
        half = player._pose(frame, SMOOTH_MS, 0.5)
        np.testing.assert_allclose(half[0], (player.expression[frame] + full[0]) / 2)
        np.testing.assert_allclose(half[2], (player.openxr[frame] + full[2]) / 2)
        original_rotation = Rotation.from_quat(player.rotations[frame])
        angle = (original_rotation.inv() * Rotation.from_quat(full[1])).magnitude()
        mid_angle = (original_rotation.inv() * Rotation.from_quat(half[1])).magnitude()
        np.testing.assert_allclose(mid_angle, angle / 2, atol=1e-7)
    for invalid in (-0.01, 1.01, np.nan):
        with pytest.raises(ValueError, match="防抖强度"):
            player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS, strength=invalid)
    # 旋转四元数换符号应表达同一姿态，交替符号不能引入平滑跳变。
    t = player.times[1]
    original = player.rotations.copy()
    player.rotations[::2] *= -1
    player._global_head[::2] *= -1
    np.testing.assert_allclose(
        player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS), filtered[1], atol=1e-7
    )
    player.rotations[:] = original
    player._global_head[::2] *= -1
    # 锁定头部后姿态归零，口型动画和单帧手动关键帧仍能独立生效。
    locked = player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS, head_follow=0)
    jaw = player.openxr_names.index("jaw_drop")
    offsets[jaw] = 0.3 if player.openxr[1, jaw] < 0.5 else -0.3
    edited = player.vertices(t, offsets, 1, gaze, smooth_ms=SMOOTH_MS, head_follow=0)
    assert np.any(locked[player.groups["lower_lip"]] != edited[player.groups["lower_lip"]])
    np.testing.assert_array_equal(
        player.vertices(t, offsets, 0, gaze, smooth_ms=SMOOTH_MS, head_follow=0), locked
    )
    for invalid in ((-1, 0, 0, 0), (0, 0, 0, np.nan)):
        with pytest.raises(ValueError):
            player.vertices(t, offsets, 1, gaze, smooth_ms=invalid)


@pytest.mark.parametrize("target", ("head", "template", "body"))
def test_animated_mesh(capture_file, tmp_path, target):
    original = capture_file.read_bytes()
    data = validate_capture(capture_file)
    directory = tmp_path / target
    rig.prepare(capture_file, directory, target)
    with pytest.raises(FileExistsError):
        rig.prepare(capture_file, directory, target)
    player = Rig(directory)
    version = gnm_numpy.GNMMajorVersion.V4
    head = gnm_numpy.GNM.from_remote(version, gnm_numpy.GNMVariant.HEAD)
    xr = gnm_numpy.GNM.from_remote(version, gnm_numpy.GNMVariant.OPENXR_HEAD)
    converter = OpenXRToPCAConverter(head, xr)
    model = head if target != "body" else gnm_numpy.GNM.from_remote(version, gnm_numpy.GNMVariant.BODY)
    identity = data["identity"] if target == "head" else None
    np.testing.assert_array_equal(player.triangles, model.triangles)
    np.testing.assert_array_equal(player.triangle_uvs, model.triangle_uvs_udim)
    for name, points in player.groups.items():
        np.testing.assert_array_equal(points, model.vertex_group_indices(name))
    np.testing.assert_array_equal(player.times, data["times"])
    assert player.openxr_names == tuple(data["openxr_names"])

    empty = np.zeros(xr.expression_dim, np.float32)
    gaze = np.zeros(4, np.float32)
    errors = []
    for idx, seconds in enumerate(player.times):
        angles = _official_rotations(model, data, idx, gaze)
        expected = model(identity=identity, expression=data["expression"][idx], rotations=angles)
        actual = player.vertices(seconds, empty, 1, gaze)
        errors.append(_compare(actual, expected))
        if idx in (0, len(player.times) - 1):
            outside = -1 if idx == 0 else player.times[-1] + 1
            np.testing.assert_array_equal(player.vertices(outside, empty, 1, gaze), actual)

    # 两个时间戳的中点应与两个姿态的旋转中点、表情平均值一致。
    start = Rotation.from_rotvec(_official_rotations(model, data, 0, gaze))
    end = Rotation.from_rotvec(_official_rotations(model, data, 1, gaze))
    middle = (start * ((start.inv() * end) ** 0.5)).as_rotvec().astype(np.float32)
    expected = model(identity=identity, expression=data["expression"][:2].mean(0), rotations=middle)
    errors.append(_compare(player.vertices(player.times[:2].mean(), empty, 1, gaze), expected))

    ts = player.times[0]
    original_points = player.vertices(ts, empty, 1, gaze)
    angles = _official_rotations(model, data, 0, gaze)
    indices = [player.openxr_names.index(s) for s in xr.expression_names]
    for name, group in (
        ("eyes_closed_l", "left_orbital_region"),
        ("lip_corner_puller_l", "upper_lip"),
        ("jaw_drop", "lower_teeth_and_gums"),
    ):
        offsets = empty.copy()
        channel = player.openxr_names.index(name)
        reference = data["openxr"][0]
        offsets[channel] = 1 if reference[channel] < 0.5 else -1
        delta = np.clip(reference + offsets, 0, 1) - reference
        edited = data["expression"][0] + 0.75 * converter(delta[indices])
        expected = model(identity=identity, expression=edited, rotations=angles)
        actual = player.vertices(ts, offsets, 0.75, gaze)
        errors.append(_compare(actual, expected))
        region = model.vertex_group_indices(group)
        assert np.any(original_points[region] != actual[region])
        np.testing.assert_array_equal(player.vertices(ts, offsets, 0, gaze), original_points)

    # 视线通道和眼球骨骼同时存在时，只有眼球角度可以改变方向。
    look = np.array([s.startswith("eyes_look_") for s in player.openxr_names], np.float32)
    np.testing.assert_array_equal(player.vertices(ts, look, 1, gaze), original_points)
    gaze_edit = np.array([15, 8, 0, 0], np.float32)
    actual = player.vertices(ts, look, 0.5, gaze_edit)
    angles = _official_rotations(model, data, 0, gaze_edit * 0.5)
    expected = model(identity=identity, expression=data["expression"][0], rotations=angles)
    errors.append(_compare(actual, expected))
    left = model.vertex_group_indices("left_eye")
    right = model.vertex_group_indices("right_eye")
    assert np.any(original_points[left] != actual[left])
    np.testing.assert_array_equal(actual[right], original_points[right])
    np.testing.assert_array_equal(player.vertices(ts, look, 0, gaze_edit), original_points)
    assert capture_file.read_bytes() == original
    print(f"{target} 最大顶点偏差为 {max(errors):.6g} 毫米")
