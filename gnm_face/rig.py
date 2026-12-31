from pathlib import Path

import numpy as np
from gnm.shape import gnm_numpy
from gnm.shape.conversion.openxr.openxr_to_pca.openxr_to_pca_converter import OpenXRToPCAConverter
from scipy.spatial.transform import Rotation

from .runtime import GROUP_NAMES, RIG_VERSION, Rig
from .schema import staged_npz, validate_capture


JOINTS = ("neck", "head", "left_eye", "right_eye")


def _model(variant):
    return gnm_numpy.GNM.from_remote(gnm_numpy.GNMMajorVersion.V4, variant)


def _rotation_track(capture):
    indices = [capture["joint_names"].tolist().index(name) for name in JOINTS]
    vectors = capture["rotations"][:, indices]
    rotations = Rotation.from_rotvec(vectors.reshape(-1, 3)).as_quat().reshape(-1, 4, 4)
    # 只有根关节使用 OpenCV 相机坐标，其他关节都是相对父关节的局部旋转。
    camera_to_yup = Rotation.from_matrix(np.diag([1.0, -1.0, -1.0]))
    rotations[:, 0] = (camera_to_yup * Rotation.from_rotvec(vectors[:, 0])).as_quat()
    return rotations.astype(np.float32)


def _geometry(model, identity):
    indices = [model.joint_names.index(name) for name in JOINTS]
    parents = model.joint_parent_indices[indices[1:]]
    if not np.array_equal(parents, [indices[0], indices[1], indices[1]]):
        raise ValueError(f"{model.variant} 的颈部、头部或眼球层级不兼容")
    if model.pose_correctives_regressor is not None and np.any(model.pose_correctives_regressor):
        raise ValueError(f"{model.variant} 含有此版本未支持的姿态修正形变")

    # 仅保存实际受表情影响的点。身体、四肢与扭转辅助关节保持静止。
    active = np.flatnonzero(np.any(model.expression_basis, axis=(0, 2)))
    return {
        "neutral": model.vertex_positions_bind_pose(identity, np.zeros(383, np.float32)),
        "triangles": model.triangles,
        "triangle_uvs": model.triangle_uvs_udim,
        **{f"group_{name}": model.vertex_group_indices(name).astype(np.int32) for name in GROUP_NAMES},
        "joints": model.joint_positions_bind_pose(identity)[indices],
        "weights": model.skinning_weights[indices],
        "active": active,
        "basis": np.ascontiguousarray(model.expression_basis[:, active]),
    }


def _projection(head, names):
    xr = _model(gnm_numpy.GNMVariant.OPENXR_HEAD)
    if set(names) != set(xr.expression_names):
        raise ValueError("捕捉通道与 GNM OpenXR Head 的通道名称不匹配")
    # 对单位基应用官方线性投影，运行时只需按捕捉通道顺序混合矩阵行。
    converter = OpenXRToPCAConverter(head, xr)
    matrix = converter(np.eye(xr.expression_dim, dtype=np.float32))
    return matrix[[xr.expression_names.index(name) for name in names]]


def prepare(capture_path: str | Path, directory: str | Path, target: str) -> Path:
    directory = Path(directory)
    if directory.exists():
        raise FileExistsError(f"角色目录已存在 {directory}")
    if target not in ("head", "template", "body"):
        raise ValueError(f"不支持的 GNM 角色 {target}")
    capture = validate_capture(capture_path)
    print(f"生成 {target} 的 GNM 表情映射和角色数据", flush=True)
    head = _model(gnm_numpy.GNMVariant.HEAD)
    projection = _projection(head, capture["openxr_names"])
    model = _model(gnm_numpy.GNMVariant.BODY) if target == "body" else head
    if model.expression_names != head.expression_names:
        raise ValueError("目标角色的表情基顺序与 GNM Head 不一致")
    identity = capture["identity"] if target == "head" else np.zeros(model.identity_dim, np.float32)

    directory.parent.mkdir(parents=True, exist_ok=True)
    with staged_npz(directory.parent, "rig.npz") as staged:
        np.savez_compressed(
            staged,
            version=RIG_VERSION,
            target=target,
            times=capture["times"],
            expression=capture["expression"],
            openxr=capture["openxr"],
            openxr_names=capture["openxr_names"],
            rotations=_rotation_track(capture),
            projection=projection,
            **_geometry(model, identity),
        )
        Rig(staged.parent)
        directory.mkdir()
        staged.rename(directory / "rig.npz")
    return directory
