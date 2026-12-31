import argparse
from pathlib import Path
from time import perf_counter

from .schema import validate_capture


def main():
    parser = argparse.ArgumentParser(description="在本地拟合 GNM 视频并准备 Houdini 可编辑角色")
    commands = parser.add_subparsers(dest="command", required=True)
    for action, description in (
        ("capture", "提取单人视频表演"),
        ("prepare", "将已有捕捉应用到 GNM 角色"),
        ("build", "从视频生成捕捉和角色"),
        ("inspect", "检查已有捕捉"),
    ):
        cmd = commands.add_parser(action, help=description)
        if action in ("build", "capture"):
            cmd.add_argument("video", type=Path)
            cmd.add_argument("--max-frames", type=int, help="仅处理视频开头的指定帧数")
            cmd.add_argument("--face-box", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
                             help="首帧人脸选框的左上角和右下角像素坐标")
        else:
            cmd.add_argument("capture", type=Path)
        if action != "inspect":
            cmd.add_argument("output", type=Path, help="新建 NPZ 文件或输出目录")
        if action in ("build", "prepare"):
            cmd.add_argument("--target", choices=("head", "template", "body"), default="head")

    args = parser.parse_args()
    start = perf_counter()
    if args.command in ("capture", "build"):
        from .capture import run

        destination = args.output.resolve()
        if args.command == "build":
            if destination.exists():
                raise FileExistsError(f"输出目录已存在 {destination}")
            destination = destination / "capture.npz"
        capture_path = run(args.video, destination, args.max_frames, args.face_box)
    else:
        capture_path = args.capture.resolve()

    data = validate_capture(capture_path)
    print(f"{capture_path}  {len(data['times'])} 帧  {data['fps']:g} FPS  "
          f"末帧 {data['times'][-1]:.3f} 秒  格式 {data['version']}", flush=True)
    if args.command in ("prepare", "build"):
        from .rig import prepare

        directory = args.output.resolve()
        if args.command == "build":
            directory /= args.target
        prepare(capture_path, directory, args.target)
        print(f"Houdini 角色目录 {directory}")
    print(f"用时 {perf_counter() - start:.1f} 秒")


if __name__ == "__main__":
    main()
