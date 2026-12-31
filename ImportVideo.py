from pathlib import Path
import sys

# Houdini 运行外部脚本时以代码对象记录源文件路径。
root = str(Path(sys._getframe().f_code.co_filename).resolve().parent)
if root not in sys.path:
    sys.path.insert(0, root)

from gnm_face.panel import show_dialog

show_dialog()
