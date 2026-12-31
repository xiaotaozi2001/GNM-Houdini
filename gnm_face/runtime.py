from pathlib import Path

import numpy as np


RIG_VERSION = "gnm-rig-v4.1"
# 依次为头颈、眼球、眼周和下半脸的高斯标准差，单位为毫秒。
SMOOTH_MS = (75.0, 55.0, 32.0, 27.0)
GROUP_NAMES = (
    "skin", "left_eye", "right_eye", "upper_teeth_and_gums", "lower_teeth_and_gums",
    "tongue", "pupils", "irises", "scleras", "eye_interiors", "eye_exteriors",
    "upper_lip", "lower_lip", "teeth", "gums",
)


def _compose(a, b):
    av, bv = a[..., :3], b[..., :3]
    aw, bw = a[..., 3:], b[..., 3:]
    xyz = aw * bv + bw * av + np.cross(av, bv)
    return np.concatenate((xyz, aw * bw - np.sum(av * bv, axis=-1, keepdims=True)), axis=-1)


def _mean_rotation(values, center, weights):
    # q 和 -q 表示同一旋转，求均值前统一到当前帧所在的半球。
    dots = np.sum(values * center, axis=-1, keepdims=True)
    q = np.einsum("i,ijk->jk", weights, np.where(dots < 0, -values, values))
    return q / np.linalg.norm(q, axis=-1, keepdims=True)


def _blend_rotation(a, b, t):
    # 先选取同一半球的四元数，再对相邻视频帧做归一化线性插值。分量顺序为 xyzw。
    sign = np.where(np.sum(a * b, axis=1, keepdims=True) < 0, -1.0, 1.0)
    q = a * (1 - t) + b * sign * t
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    return q


def _rotation_matrix(q):
    x, y, z, w = q.T
    rows = [
        [1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
        [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
        [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)],
    ]
    return np.asarray(rows, np.float32).transpose(2, 0, 1)


def _eye_offset(horizontal, vertical):
    # 水平正方向为演员自身左侧，垂直正方向向上。
    yaw, pitch = np.deg2rad([horizontal, vertical])
    cy, sy = np.cos(yaw), np.sin(yaw)
    cp, sp = np.cos(pitch), np.sin(pitch)
    return np.array([[cy, -sy*sp, sy*cp], [0, cp, sp], [-sy, -cy*sp, cy*cp]], np.float32)


def _check(name, array, shape, kinds="f"):
    if array.shape != shape or array.dtype.kind not in kinds or not np.isfinite(array).all():
        raise ValueError(f"{name} 数据无效，要求形状 {shape}、类型 {kinds} 和有限数值")


def _skin(points, local, joints, weights):
    # 剩余骨骼处于静止姿态，四个活动关节只需累加相对静止点的位移。
    world = local.copy()
    pivots = joints.copy()
    for joint, parent in ((1, 0), (2, 1), (3, 1)):
        world[joint] = world[parent] @ local[joint]
        pivots[joint] = pivots[parent] + world[parent] @ (joints[joint] - joints[parent])
    result = points.copy()
    for rotation, pivot, bind, influence in zip(world, pivots, joints, weights):
        result += influence[:, None] * ((points - bind) @ rotation.T + pivot - points)
    return result


class Rig:
    def __init__(self, directory):
        path = Path(directory) / "rig.npz"
        with np.load(path, allow_pickle=False) as data:
            if str(data["version"]) != RIG_VERSION:
                raise ValueError(f"角色数据版本不兼容 {path}")
            self.target = str(data["target"])
            if self.target not in ("head", "template", "body"):
                raise ValueError(f"不支持的角色 {self.target}")
            self.times = data["times"]
            self.openxr_names = tuple(data["openxr_names"].tolist())
            self.triangles = data["triangles"]
            self.triangle_uvs = data["triangle_uvs"]
            self.groups = {name: data[f"group_{name}"] for name in GROUP_NAMES}
            self.neutral = data["neutral"]
            self.joints = data["joints"]
            self.weights = data["weights"]
            self.active = data["active"]
            self.basis = data["basis"]
            self.expression = data["expression"]
            self.rotations = data["rotations"]
            self.openxr = data["openxr"]
            self.projection = data["projection"]
        self._look = np.array([s.startswith("eyes_look_") for s in self.openxr_names])
        self._validate()
        # 独立稳定颈部和头部的整体朝向，保留两关节间的补偿关系。
        self._global_head = self.rotations[:, :2].copy()
        self._global_head[:, 1] = _compose(self.rotations[:, 0], self.rotations[:, 1])
        self._intervals = np.gradient(self.times) if len(self.times) > 1 else np.ones(1)
        self._blink = self.openxr[:, [self.openxr_names.index("eyes_closed_" + side)
                                     for side in ("l", "r")]]
        self._eye_channels = [
            [i for i, name in enumerate(self.openxr_names)
             if name.endswith("_" + side) and any(key in name for key in ("eye", "lid", "brow"))]
            for side in ("l", "r")
        ]

    def _validate(self):
        frames, points = self.times.size, len(self.neutral)
        _check("times", self.times, (frames,))
        if not frames or self.times[0] != 0 or np.any(np.diff(self.times) <= 0):
            raise ValueError("角色时间戳必须从零开始严格递增")
        if len(set(self.openxr_names)) != 68 or len(self.openxr_names) != 68 or self._look.sum() != 8:
            raise ValueError("角色应包含 68 个不同的 OpenXR 通道，其中 8 个为视线通道")
        _check("neutral", self.neutral, (points, 3))
        _check("triangles", self.triangles, (len(self.triangles), 3), "iu")
        _check("triangle_uvs", self.triangle_uvs, (len(self.triangles), 3, 2))
        for name, indices in self.groups.items():
            _check(name, indices, (indices.size,), "iu")
        _check("active", self.active, (self.active.size,), "iu")
        for indices in (self.triangles, self.active, *self.groups.values()):
            if not indices.size or indices.min() < 0 or indices.max() >= points:
                raise ValueError("角色顶点索引超出范围")
        _check("joints", self.joints, (4, 3))
        _check("weights", self.weights, (4, points))
        _check("basis", self.basis, (383, self.active.size, 3))
        _check("expression", self.expression, (frames, 383))
        _check("rotations", self.rotations, (frames, 4, 4))
        if not np.allclose(np.linalg.norm(self.rotations, axis=2), 1.0):
            raise ValueError("角色关节四元数长度无效")
        _check("openxr", self.openxr, (frames, 68))
        if np.any((self.openxr < 0) | (self.openxr > 1)):
            raise ValueError("角色的 OpenXR 参考值超出 0 到 1 范围")
        _check("projection", self.projection, (68, 383))

    def _sample(self, seconds):
        if seconds <= self.times[0]:
            return 0, 0, 0.0
        if seconds >= self.times[-1]:
            return -1, -1, 0.0
        upper = np.searchsorted(self.times, seconds, side="right")
        lower = upper - 1
        elapsed = seconds - self.times[lower]
        return lower, upper, float(elapsed / (self.times[upper] - self.times[lower]))

    def _window(self, index, ms):
        sigma = ms / 1000
        center = self.times[index]
        start, stop = np.searchsorted(self.times, [center - 3.5*sigma, center + 3.5*sigma])
        section = slice(start, stop)
        distances = (self.times[section] - center) / sigma
        weights = np.exp(-0.5 * distances**2) * self._intervals[section]
        return section, weights / weights.sum()

    def _pose(self, index, smooth_ms, strength=1.0):
        if smooth_ms is None or self.times.size == 1 or strength == 0:
            return self.expression[index], self.rotations[index], self.openxr[index]
        head, eyes, lids, mouth = smooth_ms
        rotation = self.rotations[index].copy()
        expression = self.expression[index].copy()
        reference = self.openxr[index].copy()
        if head:
            section, weights = self._window(index, head)
            neck, world = _mean_rotation(self._global_head[section], self._global_head[index], weights)
            rotation[0] = neck
            rotation[1] = _compose(neck * [-1, -1, -1, 1], world)
        if eyes:
            section, weights = self._window(index, eyes)
            rotation[2:] = _mean_rotation(self.rotations[section, 2:], rotation[2:], weights)
        if mouth:
            section, weights = self._window(index, mouth)
            expression[200:382] = weights @ self.expression[section, 200:382]
            reference = (weights @ self.openxr[section]).astype(np.float32)
        if lids:
            section, weights = self._window(index, lids)
            # 眨眼时降低眼睑开合程度不同的邻帧权重，避免抹掉短促闭眼。
            difference = self._blink[section] - self._blink[index]
            eyelid_weights = weights[:, None] * np.exp(-0.5 * (difference / 0.16)**2)
            eyelid_weights /= eyelid_weights.sum(axis=0)
            for side in range(2):
                channels = slice(side * 100, side * 100 + 100)
                expression[channels] = eyelid_weights[:, side] @ self.expression[section, channels]
        if lids or mouth:
            for side, indices in enumerate(self._eye_channels):
                if lids:
                    reference[indices] = eyelid_weights[:, side] @ self.openxr[section][:, indices]
                else:
                    reference[indices] = self.openxr[index, indices]
        if strength < 1:
            # 在姿态空间混合，避免直接混合网格导致大幅转头时轮廓收缩。
            expression = (1 - strength) * self.expression[index] + strength * expression
            reference = (1 - strength) * self.openxr[index] + strength * reference
            rotation = _blend_rotation(self.rotations[index], rotation, strength)
        return expression, rotation, reference

    def vertices(self, seconds, offsets, weight, gaze, *, smooth_ms=None, head_follow=1.0,
                 strength=1.0):
        offsets = np.asarray(offsets, np.float32)
        gaze = np.asarray(gaze, np.float32)
        _check("offsets", offsets, (68,))
        _check("gaze", gaze, (4,))
        if not np.isfinite(seconds) or not 0 <= weight <= 1:
            raise ValueError("时间必须有限，修正权重必须介于 0 和 1 之间")
        if smooth_ms is not None:
            smooth_ms = np.asarray(smooth_ms, dtype=np.float64)
            _check("smooth_ms", smooth_ms, (4,))
            if np.any((smooth_ms < 0) | (smooth_ms > 250)):
                raise ValueError("平滑时间必须介于 0 和 250 毫秒之间")
            smooth_ms = np.where(smooth_ms < 0.01, 0, smooth_ms)
        if not 0 <= head_follow <= 1:
            raise ValueError("头部跟随必须介于 0 和 1 之间")
        if not 0 <= strength <= 1:
            raise ValueError("防抖强度必须介于 0 和 1 之间")
        lower, upper, t = self._sample(seconds)
        a = self._pose(lower, smooth_ms, strength)
        b = self._pose(upper, smooth_ms, strength) if t else a
        expression = (1 - t) * a[0] + t * b[0]
        if weight and np.any(offsets):
            reference = (1 - t) * a[2] + t * b[2]
            delta = np.clip(reference + offsets, 0, 1) - reference
            delta[self._look] = 0
            expression += weight * (delta @ self.projection)
        points = self.neutral.copy()
        points[self.active] += np.einsum("i,ijk->jk", expression, self.basis)
        q = _blend_rotation(a[1], b[1], t)
        if head_follow < 1:
            # 跟随为零时固定为中性朝向，保留眼球和表情。
            q[:2] = _blend_rotation(np.broadcast_to([0, 0, 0, 1], (2, 4)), q[:2], head_follow)
        local = _rotation_matrix(q)
        if weight and np.any(gaze):
            for idx, angles in enumerate((weight * gaze).reshape(2, 2), 2):
                local[idx] = _eye_offset(*angles) @ local[idx]
        return _skin(points, local, self.joints, self.weights)
