import argparse
from pathlib import Path
import sys

import hou
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gnm_face import scene
from gnm_face.runtime import Rig, SMOOTH_MS


def points(obj):
    out = obj.node("OUT_FACE")
    geo = out.geometry()
    for node in obj.children():
        if node.errors() or node.warnings():
            raise RuntimeError((node.path(), node.errors(), node.warnings()))
    return np.frombuffer(geo.pointFloatAttribValuesAsString("P"), np.float32).reshape(-1, 3)


def strength(obj):
    slider = obj.parm("stabilize_strength")
    return slider.eval()/100 if slider is not None else 1.0


def verify(obj, rig):
    start = obj.evalParm("start_frame")
    base = np.zeros(68)
    aim = np.zeros(4)
    end = start + int(np.ceil(rig.times[-1] * hou.fps()))
    first = None
    enabled = obj.parm("stabilize")
    smooth = SMOOTH_MS if enabled and enabled.eval() else None
    slider = obj.parm("stabilize_strength")
    if slider is not None:
        assert slider.eval() == 50
    for frame in range(start-1, end+2):
        hou.setFrame(frame)
        p = points(obj)
        np.testing.assert_allclose(
            p, rig.vertices((frame-start)/hou.fps(), base, 1, aim, smooth_ms=smooth,
                            strength=strength(obj)), atol=1e-6, rtol=0
        )
        if first is None:
            first = p
    assert not np.array_equal(first, p)
    geo = obj.node("OUT_FACE").geometry()
    assert len(geo.prims()) == len(rig.triangles)
    for name, ids in rig.groups.items():
        assert {pt.number() for pt in geo.findPointGroup(name).points()} == set(ids)
    uv = np.frombuffer(geo.vertexFloatAttribValuesAsString("uv"), np.float32).reshape(-1, 3, 3)
    np.testing.assert_allclose(uv[:, ::-1, :2], rig.triangle_uvs, atol=1e-6)
    tri = rig.triangles
    normals = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    largest = int(np.linalg.norm(normals, axis=1).argmax())
    assert np.dot(normals[largest], geo.prim(largest).normal()) > 0
    if smooth:
        frame = (start + end) // 2
        hou.setFrame(frame)
        seconds = (frame - start) / hou.fps()
        enabled.set(0)
        np.testing.assert_allclose(points(obj), rig.vertices(seconds, base, 1, aim), atol=1e-6, rtol=0)
        enabled.set(1)
        if slider is not None:
            for value in (0, 25, 50, 75, 100):
                slider.set(value)
                expected = rig.vertices(seconds, base, 1, aim, smooth_ms=smooth, strength=value / 100)
                np.testing.assert_allclose(points(obj), expected, atol=1e-6, rtol=0)
            slider.set(50)
            print("防抖强度 0/25/50/75/100 检查通过")
        obj.parm("head_follow").set(0)
        locked = rig.vertices(seconds, base, 1, aim, smooth_ms=smooth, head_follow=0,
                              strength=strength(obj))
        np.testing.assert_allclose(points(obj), locked, atol=1e-6, rtol=0)
        obj.parm("head_follow").set(1)
        print("原始动画与固定头部模式检查通过")
    print(obj.path(), rig.target, p.shape, len(tri), "frames", start, end, "fps", hou.fps())


def check_keys(obj, other, rig):
    start = obj.evalParm("start_frame")
    curve = obj.parm("adj_eyes_closed_l")
    assert len(curve.keyframes()) == 3
    slider = obj.parm("stabilize_strength")
    if slider is not None:
        assert len(slider.keyframes()) == 2
    for frame in (start, start + 2, start + 4):
        hou.setFrame(frame)
        a = points(obj)
        b = points(other)
        offsets = np.zeros(68)
        offsets[rig.openxr_names.index("eyes_closed_l")] = curve.eval()
        smooth = SMOOTH_MS if obj.parm("stabilize") and obj.evalParm("stabilize") else None
        if slider is not None:
            assert np.isclose(strength(obj), (frame - start) / 4)
        expected = rig.vertices((frame-start)/hou.fps(), offsets, 1, np.zeros(4),
                                smooth_ms=smooth, strength=strength(obj))
        np.testing.assert_allclose(a, expected, atol=1e-6, rtol=0)
        assert np.array_equal(a, b) == (frame != start + 2)
    hou.setFrame(start+2)
    obj.parm("edit_weight").set(0)
    np.testing.assert_array_equal(points(obj), points(other))
    obj.parm("edit_weight").set(1)
    assert not np.array_equal(points(obj), points(other))
    print("关键帧、修正权重和实例独立性通过")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("hip", type=Path)
    parser.add_argument("--save-test", type=Path)
    parser.add_argument("--reload-test", action="store_true")
    args = parser.parse_args()
    hou.hipFile.load(str(args.hip.resolve()), suppress_save_prompt=True)
    obj = hou.node("/obj/gnm_face")
    directory = obj.evalParm("rig_dir")
    rig = Rig(directory)
    if args.reload_test:
        check_keys(obj, hou.node("/obj/gnm_face1"), rig)
        return
    verify(obj, rig)
    if args.save_test:
        if args.save_test.exists():
            raise FileExistsError(args.save_test)
        start = obj.evalParm("start_frame")
        other = scene.create(directory, start_frame=start)
        if obj.parm("stabilize") is None:
            other.parm("stabilize").set(0)
        elif obj.parm("stabilize_strength") is None:
            other.parm("stabilize_strength").set(100)
        else:
            for offset, value in ((0, 0), (4, 100)):
                key = hou.Keyframe()
                key.setFrame(start + offset)
                key.setValue(value)
                key.setExpression("linear()", hou.exprLanguage.Hscript)
                for role in (obj, other):
                    role.parm("stabilize_strength").setKeyframe(key)
        assert other.name() == "gnm_face1"
        for offset, value in ((0, 0), (2, 0.6), (4, 0)):
            key = hou.Keyframe()
            key.setFrame(start + offset)
            key.setValue(value)
            key.setExpression("linear()", hou.exprLanguage.Hscript)
            obj.parm("adj_eyes_closed_l").setKeyframe(key)
        check_keys(obj, other, rig)
        obj.parm("rig_dir").set(directory)
        hou.hipFile.save(str(args.save_test.resolve()))


if __name__ == "__main__":
    main()
