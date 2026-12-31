from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import numpy as np


VERSION = "gnm-v4.1"


@contextmanager
def staged_npz(parent, name):
    # 让最终文件继承项目目录权限，便于不同系统账户下的 Houdini 读取。
    directory = parent / f".gnm-{uuid4().hex}"
    directory.mkdir()
    path = directory / name
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)
        directory.rmdir()


def validate_capture(path: str | Path) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as archive:
        arrays = dict(archive)
    if "version" not in arrays or arrays["version"].shape != () or arrays["version"].item() != VERSION:
        raise ValueError(f"{path} 需要捕捉格式 {VERSION}")
    times = arrays["times"]
    if times.ndim != 1 or not times.size or times[0] != 0 or not np.all(np.diff(times) > 0):
        raise ValueError(f"{path} 的时间戳必须从零开始严格递增")
    count = len(times)
    shapes = {
        "times": (count,),
        "identity": (253,),
        "expression": (count, 383),
        "rotations": (count, 4, 3),
        "translation": (count, 3),
        "openxr": (count, 68),
        "fps": (),
    }
    for key, shape in shapes.items():
        value = arrays[key]
        dtype = np.float64 if key in {"times", "fps"} else np.float32
        if value.shape != shape or value.dtype != dtype or not np.isfinite(value).all():
            raise ValueError(f"{path} 的 {key} 应为 {shape}，类型 {dtype.__name__}，所有数值必须有限")
    if arrays["fps"] <= 0:
        raise ValueError(f"{path} 中的帧率必须为正数")
    for key, size in (("openxr_names", 68), ("joint_names", 4)):
        names = arrays[key]
        if names.shape != (size,) or names.dtype.kind != "U" or len(set(names)) != size or "" in names:
            raise ValueError(f"{path} 的 {key} 需要 {size} 个不同的通道名")
    if set(arrays["joint_names"]) != {"neck", "head", "left_eye", "right_eye"}:
        raise ValueError(f"{path} 的关节列表与 GNM Head 不匹配")
    if np.any((arrays["openxr"] < 0) | (arrays["openxr"] > 1)):
        raise ValueError(f"{path} 的 OpenXR 权重超出 0 到 1 范围")
    return arrays
