import os
from importlib.resources import files
from pathlib import Path

import pytest

from gnm_face import capture


def pytest_addoption(parser):
    parser.addoption("--tracking-video", type=Path, help="需要逐帧验证人脸跟踪的单人视频")
    parser.addoption("--face-box", type=int, nargs=4, help="手动跟踪的首帧选框，按左上和右下像素输入")


@pytest.fixture(scope="session")
def video():
    return Path(files("gnm.prediction").joinpath("fitter/sample_data/video/set_01/clip_01.mp4"))


@pytest.fixture(scope="session")
def capture_file(video, tmp_path_factory):
    # 多个角色测试共享同一段官方样片的真实拟合结果。
    if "GNM_CAPTURE_FILE" in os.environ:
        return Path(os.environ["GNM_CAPTURE_FILE"])
    output = tmp_path_factory.mktemp("gnm_video") / "capture.npz"
    return capture.run(video, output, max_frames=4)
