from pathlib import Path
import sys

import cv2

from .capture import _read_video


def main():
    # 预览和推理共享 PyAV 解码与旋转规则，使用管道传图，保留原始像素尺寸。
    frames, _, _ = _read_video(Path(sys.argv[1]), 1)
    ok, image = cv2.imencode(".png", cv2.cvtColor(frames[0], cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError("无法生成首帧预览")
    sys.stdout.buffer.write(image.tobytes())


if __name__ == "__main__":
    main()
