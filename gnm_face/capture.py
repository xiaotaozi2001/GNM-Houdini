from dataclasses import replace
from itertools import islice
from pathlib import Path

import av
import numpy as np

from .schema import VERSION, staged_npz, validate_capture


def _read_video(path: Path, max_frames: int | None):
    if max_frames is not None and (type(max_frames) is not int or max_frames <= 0):
        raise ValueError("max_frames 必须为正整数")
    if not path.is_file():
        raise FileNotFoundError(f"找不到视频文件 {path}")
    if not path.stat().st_size:
        raise ValueError(f"视频文件为空 {path}")

    frames, timestamps = [], []
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError(f"文件中没有视频流 {path}")
        stream = container.streams.video[0]
        if stream.average_rate is None or stream.average_rate <= 0:
            raise ValueError(f"无法读取视频的平均帧率 {path}")
        fps = float(stream.average_rate)
        for index, frame in enumerate(islice(container.decode(stream), max_frames), 1):
            if frame.pts is None or frame.time_base is None:
                raise ValueError(f"第 {index} 帧缺少显示时间戳")
            timestamp = frame.pts * frame.time_base
            if timestamps and timestamp <= timestamps[-1]:
                raise ValueError(f"第 {index} 帧的时间戳未递增")
            if frame.is_corrupt:
                raise ValueError(f"第 {index} 帧损坏")
            if frame.rotation % 90:
                raise ValueError(f"第 {index} 帧的显示旋转角度不受支持 {frame.rotation}°")
            rgb = frame.to_ndarray(format="rgb24")
            frames.append(np.ascontiguousarray(np.rot90(rgb, frame.rotation // 90)))
            timestamps.append(timestamp)
        if stream.frames and len(frames) < min(stream.frames, max_frames or stream.frames):
            raise ValueError(f"视频解码提前结束，只读到 {len(frames)} 帧")
    if not frames:
        raise ValueError(f"视频没有可解码的帧 {path}")
    # 先用有理数计算帧间时间，保留可变帧率素材的实际显示时间。
    times = np.asarray([t - timestamps[0] for t in timestamps], dtype=np.float64)
    return frames, times, fps


def _selected_track(tracker, frames, face_box):
    from gnm.prediction.fitter.bounding_box import BoundingBox
    from gnm.prediction.predictors.detectors.detector import BoundingBox as Detection

    height, width = frames[0].shape[:2]
    x1, y1, x2, y2 = face_box
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height) or min(x2-x1, y2-y1) < 16:
        raise ValueError(f"首帧选框超出 {width} × {height} 画面或小于 16 像素，请重新框选人脸。")
    seed = Detection(top_left=(x1, y1), size=(x2-x1, y2-y1), confidence=1.0)
    print(f"首帧手动框选人脸，左上角 ({x1}, {y1})，右下角 ({x2}, {y2})", flush=True)
    # 只有第一帧使用手动选框，后续位置由每帧的 GLR 关键点更新。
    seeds = [(seed,)] + [()] * (len(frames) - 1)
    # 手选模式允许短时不确定度上升，同时检查绝对置信度和连续帧的位置。
    # GLR 以相对增量百分比计量，200 表示当前不确定度达到局部基准的三倍。
    selected = replace(tracker, percentile_change_threshold=200.0)
    tube = selected.track_in_video(frames, boxes_per_frame=seeds)[0]
    previous = seed
    for index, current in enumerate(tube.boxes, 1):
        if current is None or current.confidence < 0.95:
            raise ValueError(f"第 {index} 帧人脸关键点不可靠，请检查运动模糊、遮挡或切镜。")
        if index == 1 and (not (x1 <= current.center[0] <= x2 and y1 <= current.center[1] <= y2)
                           or seed.iou(current) < 0.2):
            raise ValueError("首帧定位结果与选框不符，请紧贴一张脸的轮廓重新框选。")
        if index > 1 and previous.iou(current) < 0.2:
            raise ValueError(f"第 {index} 帧人脸位置跳变，已停止处理以避免切换人物。")
        previous = current
    return BoundingBox.create(tube.boxes_xyxy, confidence=tube.per_box_confidence)


def _track(frames, head, face_box=None):
    from gnm.prediction.fitter import collection, parameters
    from gnm.prediction.fitter.processors import box, image_io, intrinsics, landmark_weights
    from gnm.prediction.fitter.processors.landmarks import DenseLandmarksProcessor
    from gnm.prediction.fitter.scenarios.collection_builder import CollectionBuilder
    from gnm.prediction.fitter.scenarios.scenario import Scenario
    from gnm.prediction.models.catalog import LandmarkModelPreset
    from gnm.prediction.predictors.detectors.sliding_window_detector import SlidingWindowDetector
    from gnm.prediction.predictors.landmarks import LandmarkModel
    from gnm.prediction.predictors.trackers.landmark_tracker import LandmarkTracker

    print("跟踪面部并提取 GLR 关键点", flush=True)
    model = LandmarkModel.from_remote(
        version=head.major_version, variant=head.variant, preset=LandmarkModelPreset.EDGE_XXS
    )
    # 局部比较关键点不确定度，避免镜头早期的清晰度影响后续帧的有效性判断。
    tracker = LandmarkTracker(
        model=model, detector=SlidingWindowDetector(model=model),
        num_frames_for_past_percentile=6, num_frames_for_future_percentile=6,
    )
    builder = CollectionBuilder.from_scenario(
        Scenario.SINGLE_PERSON_VIDEO,
        gnm_np=head,
        image_processor=image_io.ImageProcessor.from_images(frames),
    )
    data, params = builder.processors[0].process(
        collection.Collection(), parameters.FittingParameters()
    )
    if face_box is None:
        data, params = box.DetectorTrackerBoxProcessor(tracker=tracker).process(data, params)
    else:
        data = data.replace(boxes=_selected_track(tracker, frames, face_box))
    missing = np.flatnonzero(~np.asarray(data.boxes.mask)[0, :, 0])
    if missing.size:
        runs = np.split(missing + 1, np.flatnonzero(np.diff(missing) > 1) + 1)
        ranges = "、".join(
            str(span[0]) if len(span) == 1 else f"{span[0]}–{span[-1]}" for span in runs
        )
        raise ValueError(
            f"共 {len(frames)} 帧，第 {ranges} 帧未能跟踪到人脸（共 {missing.size} 帧）。"
            "请检查这些位置的遮挡、出画或切镜。"
        )
    print(f"人脸跟踪完成，共 {len(frames)} 帧，正在提取逐帧关键点", flush=True)
    for processor in (
        DenseLandmarksProcessor(model=model, refinement_steps=1),
        *builder.processors[1:],
        landmark_weights.OutOfFrameWeightsProcessor(),
        intrinsics.IntrinsicsFromImageSizeProcessor(),
    ):
        data, params = processor.process(data, params)
    return data, params


def _initialize(head, data, params):
    from gnm.prediction.fitter.processors.gmr import GMRProcessor
    from gnm.prediction.fitter.processors.pnp_initializer import GNMPnPInitializer
    from gnm.prediction.models.catalog import GMRModelPreset
    from gnm.prediction.predictors.gmr import GMRModel

    print("估计 GMR 初始参数并计算相机姿态", flush=True)
    model = GMRModel.from_remote(
        version=head.major_version,
        variant=head.variant,
        preset=GMRModelPreset.VIT_LARGE,
        signature="inference_with_camera_to_image",
    )
    data, params = GMRProcessor(model=model, gnm_np=head).process(data, params)
    return GNMPnPInitializer(gnm_np=head).process(data, params)


def _fit(head, data, params, count):
    from gnm.prediction.fitter import forward
    from gnm.prediction.fitter.first_order_fitter import FirstOrderFitter
    from gnm.prediction.fitter.losses.face_losses import build_face_loss
    from gnm.prediction.fitter.scenarios.presets import video_preset
    from gnm.shape import gnm_jax

    print("拟合共享脸型和逐帧动作", flush=True)
    model = gnm_jax.GNM.from_gnm(head)
    calibration, temporal = video_preset()
    # 短镜头只计算实际帧，避免 JAX 为补齐整段窗口分配内存。
    if count < temporal.sampler.chunk_size:
        sampler = temporal.sampler.replace(chunk_size=count, overlap=min(1, count - 1))
        temporal = replace(temporal, sampler=sampler)
    fitter = FirstOrderFitter(
        stages=(calibration, temporal),
        forward_fn=lambda parameters, collection: forward.landmark_fitting_forward(
            gnm_jnp=model, parameters=parameters, collection=collection
        ),
        losses=build_face_loss(gnm_np=head),
        verbose=True,
    )
    _, fitted = fitter.process(data, params)
    arrays = fitted.gnm.as_dict(broadcast_identity=False)
    return {
        "identity": np.asarray(arrays["identity"][0, 0, 0], dtype=np.float32),
        **{
            name: np.asarray(arrays[name][0, :, 0], dtype=np.float32)
            for name in ("expression", "rotations", "translation")
        },
    }


def _map_channels(head, arrays):
    from gnm.shape.conversion.openxr.openxr_conversion import OpenXRConversion

    print("转换 OpenXR 通道和双眼方向", flush=True)
    converter = OpenXRConversion.from_remote(head.major_version)
    joints = tuple(head.joint_names)
    rotations = arrays["rotations"]
    arrays["openxr"] = converter.pca_to_openxr(
        arrays["expression"],
        left_eye_rotation=rotations[:, joints.index("left_eye")],
        right_eye_rotation=rotations[:, joints.index("right_eye")],
    )
    names = converter.output_expression_names
    if names is None:
        raise ValueError("OpenXR 映射模型缺少通道名称")
    arrays["openxr_names"] = np.asarray(names, dtype=str)
    arrays["joint_names"] = np.asarray(joints, dtype=str)


def _publish(output, arrays):
    output.parent.mkdir(parents=True, exist_ok=True)
    with staged_npz(output.parent, "capture.npz") as staged:
        np.savez(staged, **arrays)
        validate_capture(staged)
        # 同一卷上的硬链接可原子发布新结果，目标已存在时由文件系统拒绝覆盖。
        output.hardlink_to(staged)


def run(video: str | Path, output: str | Path, max_frames: int | None = None, face_box=None) -> Path:
    output = Path(output)
    if output.suffix.lower() != ".npz":
        raise ValueError(f"捕捉结果必须保存为 NPZ 文件 {output}")
    if output.exists():
        raise FileExistsError(f"捕捉结果已存在 {output}")
    print(f"解码视频 {video}", flush=True)
    frames, times, fps = _read_video(Path(video), max_frames)
    print(f"读取到 {len(frames)} 帧，平均帧率 {fps:g}，加载 GNM Head v4", flush=True)

    from gnm.prediction.gnm_loader import load_gnm_from_remote
    from gnm.shape import gnm_numpy

    head = load_gnm_from_remote(
        gnm_numpy.GNM, gnm_numpy.GNMMajorVersion.V4, gnm_numpy.GNMVariant.HEAD
    )
    data, params = _track(frames, head, face_box)
    tracked_boxes = np.asarray(data.boxes.xyxy)[0, :, 0]
    del frames
    data, params = _initialize(head, data, params)
    arrays = _fit(head, data, params, len(times))
    _map_channels(head, arrays)
    arrays.update(times=times, fps=np.float64(fps), version=VERSION, tracked_boxes=tracked_boxes)
    if face_box is not None:
        arrays["face_box"] = np.asarray(face_box, dtype=np.int32)
    _publish(output, arrays)
    print(f"已保存捕捉结果 {output}", flush=True)
    return output
