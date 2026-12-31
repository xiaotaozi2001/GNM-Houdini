from pathlib import Path

import hou
import numpy as np

from . import runtime


_COOK = '''
node = hou.pwd()
controls = node.parent()
directory = Path(controls.evalParm("rig_dir"))
path = directory / "rig.npz"
stat = path.stat()
key = str(path), stat.st_mtime_ns, stat.st_size
if node.cachedUserData("rig_key") != key:
    rig = Rig(directory)
    base = hou.Geometry()
    pts = base.createPoints(rig.neutral.tolist())
    # Houdini 的正面采用顺时针绕序，UV 随顶点同步反转。
    base.createPolygons(tuple(tuple(pts[i] for i in tri) for tri in rig.triangles[:, ::-1]))
    base.addAttrib(hou.attribType.Vertex, "uv", (0.0, 0.0, 0.0))
    uv = np.zeros((*rig.triangle_uvs.shape[:2], 3), dtype=np.float32)
    uv[:, :, :2] = rig.triangle_uvs[:, ::-1]
    base.setVertexFloatAttribValuesFromString("uv", uv.tobytes())
    for name, ids in rig.groups.items():
        base.createPointGroup(name).add(tuple(pts[i] for i in ids))
    node.setCachedUserData("rig_data", (rig, base))
    node.setCachedUserData("rig_key", key)
rig, base = node.cachedUserData("rig_data")
offsets = [0 if name.startswith("eyes_look_") else controls.evalParm("adj_"+name)
           for name in rig.openxr_names]
angles = [controls.evalParm(k) for k in ("left_yaw","left_pitch","right_yaw","right_pitch")]
seconds = (hou.frame() - controls.evalParm("start_frame")) / hou.fps()
smooth = None
follow = 1.0
strength = 0.0
if controls.evalParm("stabilize"):
    strength = controls.evalParm("stabilize_strength") / 100.0
    smooth = [controls.evalParm(name) for name in ("smooth_head", "smooth_eyes", "smooth_lids", "smooth_mouth")]
    follow = controls.evalParm("head_follow")
positions = rig.vertices(seconds, offsets, controls.evalParm("edit_weight"), angles,
                         smooth_ms=smooth, head_follow=follow, strength=strength)
geo = node.geometry()
geo.merge(base)
geo.setPointFloatAttribValuesFromString("P", np.ascontiguousarray(positions, dtype=np.float32).tobytes())
'''


def _slider(name, label, low, high, default=0.0):
    return hou.FloatParmTemplate(name, label, 1, default_value=(default,), min=low, max=high,
                                 min_is_strict=True, max_is_strict=True)


def _strength_slider():
    slider = _slider("stabilize_strength", "防抖强度 (%)", 0, 100, 50.0)
    slider.setHelp("0% 保留原始动作，100% 使用全部平滑效果。头部跟随和手动修正独立生效。")
    slider.setConditional(hou.parmCondType.DisableWhen, "{ stabilize == 0 }")
    return slider


def video_button():
    button = hou.ButtonParmTemplate("gnm_import_video", "导入视频…")
    root = Path(__file__).resolve().parents[1].as_posix()
    button.setScriptCallback(
        f"import sys; sys.path.insert(0, {root!r}) if {root!r} not in sys.path else None; "
        "from gnm_face.panel import show_dialog; show_dialog(kwargs['node'])"
    )
    button.setScriptCallbackLanguage(hou.scriptLanguage.Python)
    return button


def _controls(obj, directory, start_frame, names):
    group = obj.parmTemplateGroup()
    face = hou.FolderParmTemplate("gnm_face", "GNM Face")
    face.addParmTemplate(video_button())
    face.addParmTemplate(hou.StringParmTemplate(
        "rig_dir", "角色目录", 1, default_value=(directory.as_posix(),),
        string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory))
    face.addParmTemplate(hou.IntParmTemplate("start_frame", "起始帧", 1, default_value=(start_frame,)))
    face.addParmTemplate(_slider("edit_weight", "修正权重", 0, 1, 1.0))
    face.addParmTemplate(hou.ToggleParmTemplate("stabilize", "启用防抖", default_value=True))
    face.addParmTemplate(_strength_slider())
    smoothing = hou.FolderParmTemplate("motion_filter", "防抖设置")
    smoothing.addParmTemplate(_slider("head_follow", "头部跟随", 0, 1, 1.0))
    for key, label, value in zip(
        ("smooth_head", "smooth_eyes", "smooth_lids", "smooth_mouth"),
        ("头颈平滑", "眼球平滑", "眼周平滑", "口型平滑"), runtime.SMOOTH_MS, strict=True
    ):
        smoothing.addParmTemplate(_slider(key, label + " (ms)", 0, 250, value))
    smoothing.setConditional(hou.parmCondType.DisableWhen, "{ stabilize == 0 }")
    face.addParmTemplate(smoothing)
    tabs = {key: hou.FolderParmTemplate("edit_"+key, label) for key, label in (
        ("eyes", "眼睑与视线"), ("mouth", "嘴唇与嘴角"), ("jaw", "下颌与舌头"),
        ("upper", "眉毛与面颊"))}
    for key, label in (("left_yaw", "左眼水平"), ("left_pitch", "左眼垂直"),
                       ("right_yaw", "右眼水平"), ("right_pitch", "右眼垂直")):
        tabs["eyes"].addParmTemplate(_slider(key, label, -45, 45))
    for name in names:
        if name.startswith("eyes_look_"):
            continue
        if name.startswith(("eyes_", "lid_", "upper_lid")):
            tab = "eyes"
        elif "lip" in name or name.startswith("mouth"):
            tab = "mouth"
        elif name.startswith(("chin_", "jaw_", "tongue_")):
            tab = "jaw"
        else:
            tab = "upper"
        tabs[tab].addParmTemplate(_slider("adj_" + name, name.replace("_", " ").title(), -1, 1))
    for folder in tabs.values():
        face.addParmTemplate(folder)
    group.insertBefore(group.entries()[0], face)
    obj.setParmTemplateGroup(group)


def create(directory, start_frame=1):
    directory = Path(directory).resolve()
    with np.load(directory / "rig.npz", allow_pickle=False) as data:
        names = data["openxr_names"].tolist()
    with hou.undos.group("创建 GNM 面部动画"):
        obj = hou.node("/obj").createNode("geo", "gnm_face", run_init_scripts=False)
        _controls(obj, directory, start_frame, names)
        sop = obj.createNode("python", "GNM_DEFORM")
        source = Path(runtime.__file__).read_text(encoding="utf-8")
        sop.parm("python").set("import hou\n" + source + "\n" + _COOK)
        out = sop.createOutputNode("null", "OUT_FACE")
        out.setDisplayFlag(True)
        out.setRenderFlag(True)
        obj.layoutChildren()
        obj.moveToGoodPosition()
    return obj
