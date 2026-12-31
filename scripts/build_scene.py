import argparse
import math
from pathlib import Path
import sys

import hou
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gnm_face import scene


def build(directory, output, start_frame, fps):
    if not hou.hipFile.isNewFile() or hou.node("/obj").children():
        raise RuntimeError("请使用独立的 hython 进程生成场景")
    if output.exists():
        raise FileExistsError(output)
    if output.suffix.lower() != ".hip" or not math.isfinite(fps) or fps <= 0:
        raise ValueError("输出文件需使用 .hip 扩展名，帧率必须为正数")
    with np.load(directory / "rig.npz", allow_pickle=False) as data:
        duration = float(data["times"][-1])
        target = str(data["target"])
    end = start_frame + math.ceil(duration * fps)
    hou.setFps(fps)
    hou.playbar.setFrameRange(start_frame, end)
    hou.playbar.setPlaybackRange(start_frame, end)
    hou.setFrame(start_frame)
    obj = scene.create(str(directory), start_frame=start_frame)
    if directory.is_relative_to(output.parent):
        hou.hipFile.setName(str(output))
        obj.parm("rig_dir").set("$HIP/" + directory.relative_to(output.parent).as_posix())
    sop = obj.node("OUT_FACE")
    sop.cook(force=True)
    if sop.errors():
        raise RuntimeError(sop.errors())
    geo = sop.geometry()
    if not geo or not geo.intrinsicValue("pointcount"):
        raise RuntimeError(f"输出为空 {sop.path()}")
    # 相机面向正 Z 的脸部，身体模式按眼球中心取近景。
    bounds = geo.boundingBox()
    center = bounds.center()
    if target == "body":
        eyes = geo.findPointGroup("left_eye").points() + geo.findPointGroup("right_eye").points()
        center = sum((pt.position() for pt in eyes), hou.Vector3()) / len(eyes)
        center[1] -= 0.04
    cam = hou.node("/obj").createNode("cam", "FACE_CAMERA")
    cam.setParms(dict(tx=center[0], ty=center[1], tz=center[2] + 1.05,
                      focal=85, resx=1080, resy=1080, near=0.01))
    cam.setDisplayFlag(False)
    cam.moveToGoodPosition()
    obj.setSelected(True, clear_all_selected=True)
    obj.setCurrent(True, clear_all_selected=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    hou.hipFile.save(str(output))
    print(f"{output}  {sop.path()}  {start_frame}–{end}  {fps:g} FPS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在独立的 hython 进程中创建 GNM 动画场景")
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start-frame", type=int, default=1)
    parser.add_argument("--fps", type=float, default=24)
    args = parser.parse_args()
    build(args.directory.resolve(), args.output.resolve(), args.start_frame, args.fps)
