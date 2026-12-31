import argparse
from pathlib import Path
import sys
import time

import hou
from hutil.Qt import QtWidgets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gnm_face.panel import VideoPanel


def wait(panel, app):
    deadline = time.monotonic() + 1800
    while panel.timer.isActive():
        if time.monotonic() > deadline:
            panel.cancel()
            raise TimeoutError(panel.status.text())
        app.processEvents()
        time.sleep(0.1)
    print(panel.status.text(), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    panel = VideoPanel()
    panel.show()
    panel.output.setText(str(args.output.resolve()))
    panel.run_button.click()
    assert not panel.timer.isActive() and "请选择" in panel.status.text()
    panel.source.setText(str(args.source.resolve()))
    panel.limit.setValue(3)
    panel.start_frame.setValue(101)
    panel.run_button.click()
    assert panel.timer.isActive(), panel.status.text()
    assert not panel.inputs.isEnabled() and not panel.import_button.isEnabled()
    wait(panel, app)
    assert panel.import_button.isEnabled(), panel.logs.toPlainText()
    panel.import_button.click()
    print(panel.status.text(), flush=True)
    obj = hou.node("/obj/gnm_face")
    assert obj and obj.parm("gnm_import_video") and obj.evalParm("start_frame") == 101
    assert "已导入" in panel.status.text()
    geo = obj.node("OUT_FACE").geometry()
    assert len(geo.points()) and not obj.node("GNM_DEFORM").errors()
    panel.run_button.click()
    assert panel.timer.isActive()
    panel.stop_button.click()
    wait(panel, app)
    assert "已取消" in panel.status.text() and not panel.import_button.isEnabled()
    assert len(hou.node("/obj").children()) == 1
    panel.close()


if __name__ == "__main__":
    main()
