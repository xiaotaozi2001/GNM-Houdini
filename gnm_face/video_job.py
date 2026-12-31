from pathlib import Path
import os
import subprocess
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT.parent / ".agent_tmp"
PYTHON = WORK / "gnm_venv/Scripts/python.exe"


def worker_env():
    env = os.environ.copy()
    # 隔离 Houdini 自带的 Python、Qt 和动态链接库。
    for key in ("PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH",
                "GNM_PREDICTION_CACHE_DIR", "PYTHONEXECUTABLE"):
        env.pop(key, None)
    if "HFS" in env:
        hfs = os.path.normcase(env["HFS"])
        env["PATH"] = os.pathsep.join(
            item for item in env["PATH"].split(os.pathsep)
            if not os.path.normcase(item).startswith(hfs)
        )
    env.update(GNM_CACHE_DIR=str(WORK / "gnm_models"), PYTHONUTF8="1",
               PYTHONIOENCODING="utf-8", OPENBLAS_NUM_THREADS="2")
    return env


class VideoJob:
    def __init__(self, source, output, target, limit, face_box=None):
        source = Path(source).resolve()
        if not source.is_file() or source.stat().st_size == 0:
            raise ValueError(f"请选择非空的视频文件或 capture.npz 文件。{source}")
        if not PYTHON.is_file():
            raise FileNotFoundError(f"找不到面捕环境，请运行 {ROOT / 'setup.ps1'}")
        if target not in ("head", "body", "template") or limit < 0:
            raise ValueError("角色类型或处理帧数无效")
        folder = Path(output).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{source.stem[:48]}_{target}_{uuid4().hex[:8]}"
        self.folder = folder / name
        self.rig = self.folder / target
        self.log = folder / (name + ".log")
        self.stopped = False
        cmd = [str(PYTHON), "-u", "-m", "gnm_face"]
        if source.suffix.lower() == ".npz":
            if face_box is not None:
                raise ValueError("已有捕捉不能更换人物，请选择原视频。")
            cmd.extend(["prepare", str(source), str(self.rig)])
        else:
            cmd.extend(["build", str(source), str(self.folder)])
            if limit:
                cmd.extend(["--max-frames", str(limit)])
            if face_box is not None:
                cmd.extend(["--face-box", *map(str, face_box)])
        with self.log.open("xb") as log:
            self.process = subprocess.Popen(
                [*cmd, "--target", target], cwd=ROOT, env=worker_env(), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )

    def tail(self):
        with self.log.open("rb") as stream:
            stream.seek(max(0, self.log.stat().st_size - 12288))
            return stream.read().decode("utf-8", errors="replace").splitlines()

    def cancel(self):
        if self.process.poll() is None:
            # Windows 的 venv 启动器和实际解释器属于同一个进程树。
            subprocess.run(
                ["taskkill.exe", "/PID", str(self.process.pid), "/T", "/F"],
                creationflags=subprocess.CREATE_NO_WINDOW, check=True, capture_output=True,
            )
            self.stopped = True
