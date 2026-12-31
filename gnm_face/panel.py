import math
from pathlib import Path
import subprocess

import hou
from hutil.Qt import QtCore, QtWidgets

from . import scene, runtime
from .face_picker import FacePicker
from .video_job import ROOT, VideoJob


class VideoPanel(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.job = None
        self.owner = None
        self.setAcceptDrops(True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(QtWidgets.QLabel("<b>GNM　视频面捕</b>"))
        hint = QtWidgets.QLabel("拖入视频后，在首帧上拖动鼠标，框住一张脸。留空时自动选择。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.inputs = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(self.inputs)
        form.setContentsMargins(0, 0, 0, 0)
        self.source = QtWidgets.QLineEdit()
        self.source.setPlaceholderText("MP4、MOV、MKV、AVI 或已有 capture.npz")
        self.source.setAcceptDrops(False)
        self.source.textChanged.connect(self._source_changed)
        self.output = QtWidgets.QLineEdit(str(ROOT / "shots"))
        self.browse = QtWidgets.QPushButton("选择视频…")
        self.browse.clicked.connect(self.choose_source)
        folder = QtWidgets.QPushButton("选择目录…")
        folder.clicked.connect(self.choose_folder)
        for label, field, button in (("素材", self.source, self.browse), ("保存到", self.output, folder)):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(field, 1)
            row.addWidget(button)
            form.addRow(label, row)
        self.selection = QtWidgets.QWidget()
        preview = QtWidgets.QVBoxLayout(self.selection)
        preview.setContentsMargins(0, 0, 0, 0)
        self.picker = FacePicker()
        self.picker.setMinimumHeight(240)
        self.picker.setMaximumHeight(420)
        preview.addWidget(self.picker)
        controls = QtWidgets.QHBoxLayout()
        self.selection_label = QtWidgets.QLabel()
        self.selection_label.setWordWrap(True)
        controls.addWidget(self.selection_label, 1)
        self.clear_box = QtWidgets.QPushButton("恢复自动选择")
        self.clear_box.clicked.connect(self.picker.reset)
        controls.addWidget(self.clear_box)
        preview.addLayout(controls)
        self.selection.hide()
        form.addRow(self.selection)
        self.picker.changed.connect(self._selection_changed)
        self.target = QtWidgets.QComboBox()
        for label, target in (("演员头部 · Head", "head"), ("模板头部 · Template", "template"),
                              ("全身角色 · Body", "body")):
            self.target.addItem(label, target)
        form.addRow("目标角色", self.target)
        self.start_frame = QtWidgets.QSpinBox()
        self.start_frame.setRange(-1000000, 1000000)
        self.start_frame.setValue(int(hou.playbar.playbackRange()[0]))
        form.addRow("起始帧", self.start_frame)
        self.limit = QtWidgets.QSpinBox()
        self.limit.setRange(0, 1000000)
        self.limit.setSpecialValueText("整段视频")
        self.limit.setToolTip("从视频开头处理指定帧数。长视频建议先截取单人镜头。")
        form.addRow("处理帧数", self.limit)
        layout.addWidget(self.inputs)
        actions = QtWidgets.QHBoxLayout()
        self.run_button = QtWidgets.QPushButton("开始面捕")
        self.run_button.setMinimumHeight(34)
        self.run_button.clicked.connect(self.start)
        self.stop_button = QtWidgets.QPushButton("取消任务")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.cancel)
        actions.addWidget(self.run_button, 1)
        actions.addWidget(self.stop_button)
        layout.addLayout(actions)
        self.status = QtWidgets.QLabel("选择素材后开始。每次处理都会创建独立的结果目录。")
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.logs = QtWidgets.QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setMinimumHeight(90)
        self.logs.setPlaceholderText("处理进度和错误信息")
        layout.addWidget(self.logs, 1)
        self.hide_source = QtWidgets.QCheckBox("导入时隐藏当前 GNM 角色，保留原节点和关键帧")
        self.hide_source.hide()
        layout.addWidget(self.hide_source)
        self.import_button = QtWidgets.QPushButton("导入当前场景")
        self.import_button.setMinimumHeight(34)
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self.import_result)
        layout.addWidget(self.import_button)
        for signal in (self.source.textChanged, self.output.textChanged,
                       self.target.currentIndexChanged, self.limit.valueChanged):
            signal.connect(self._invalidate)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)

    def set_owner(self, node):
        self.owner = node.sessionId() if node else None
        self.hide_source.setVisible(node is not None)
        self.hide_source.setChecked(node is not None)

    def _invalidate(self):
        if self.import_button.isEnabled():
            self.import_button.setEnabled(False)
            self.status.setText("素材或设置已更改，请重新处理。")

    def _source_changed(self, value):
        value = value.strip()
        cached = value.lower().endswith(".npz")
        self.selection.setVisible(bool(value) and not cached)
        self.picker.load(value)
        self.limit.setEnabled(not cached)
        self.run_button.setText("使用已有捕捉" if cached else "开始面捕")

    def _selection_changed(self):
        self._invalidate()
        box = self.picker.face_box
        self.clear_box.setEnabled(not self.picker.image.isNull())
        if box:
            x1, y1, x2, y2 = box
            text = f"已框选　左上 ({x1}, {y1})　尺寸 {x2-x1} × {y2-y1} px"
        elif self.picker.message and not self.picker.image.isNull():
            text = self.picker.message
        else:
            text = "自动选择 · 拖动框选，右键清除"
        self.selection_label.setText(text)

    def choose_source(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "选择视频或面捕文件", self.source.text(),
            "视频和捕捉 (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.npz);;所有文件 (*)")
        if path:
            self.source.setText(path)

    def choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "选择保存目录", self.output.text())
        if path:
            self.output.setText(path)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if self.inputs.isEnabled() and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = event.mimeData().urls()[0].toLocalFile()
        if Path(path).is_file() and self.inputs.isEnabled():
            self.source.setText(path)
            event.acceptProposedAction()

    def start(self):
        if self.timer.isActive():
            return
        self.import_button.setEnabled(False)
        self.logs.clear()
        try:
            if not self.source.text().strip() or not self.output.text().strip():
                raise ValueError("请选择素材和保存目录。")
            if self.picker.message and not self.picker.image.isNull():
                raise ValueError(self.picker.message)
            self.job = VideoJob(self.source.text().strip(), self.output.text().strip(),
                                self.target.currentData(), self.limit.value(), self.picker.face_box)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.inputs.setEnabled(False)
        self.run_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress.show()
        self.status.setText(f"正在本地处理。日志保存在 {self.job.log}")
        self.timer.start()

    def cancel(self):
        try:
            self.job.cancel()
        except (OSError, subprocess.CalledProcessError) as exc:
            self.status.setText(f"取消失败，请检查任务状态。{exc}")

    def refresh(self):
        code = self.job.process.poll()
        lines = self.job.tail()
        self.logs.setPlainText("\n".join(lines[-15:]))
        self.logs.verticalScrollBar().setValue(self.logs.verticalScrollBar().maximum())
        if code is None:
            return
        self.timer.stop()
        self.progress.hide()
        self.inputs.setEnabled(True)
        self.run_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        if self.job.stopped:
            self.status.setText("任务已取消，当前场景保持不变。")
        elif code or not (self.job.rig / "rig.npz").is_file():
            self.status.setText(f"未生成角色，请查看日志 {self.job.log}")
        else:
            self.status.setText(f"处理完成。可导入角色 {self.job.rig}")
            self.import_button.setEnabled(True)

    def import_result(self):
        try:
            rig = runtime.Rig(self.job.rig)
            start = self.start_frame.value()
            end = start + math.ceil(rig.times[-1] * hou.fps())
            with hou.undos.group("导入 GNM 视频面捕"):
                node = scene.create(self.job.rig, start_frame=start)
                out = node.node("OUT_FACE")
                if out.geometry() is None or out.errors():
                    raise hou.OperationFailed(str(out.errors()))
                if self.owner is not None and self.hide_source.isChecked():
                    original = hou.nodeBySessionId(self.owner)
                    if original and original.parm("rig_dir") and original.node("GNM_DEFORM"):
                        original.setDisplayFlag(False)
                node.setCurrent(True, clear_all_selected=True)
            self.set_owner(node)
            self.status.setText(f"已导入 {node.path()}，第 {start} 至 {end} 帧。请保存当前 HIP。")
            self.import_button.setEnabled(False)
        except (ValueError, KeyError, OSError, hou.Error) as exc:
            self.status.setText(f"导入失败。{exc}")


_dialog = None


def show_dialog(owner=None):
    global _dialog
    if _dialog is None:
        _dialog = QtWidgets.QDialog(hou.qt.mainWindow())
        _dialog.setWindowTitle("GNM · 导入视频")
        _dialog.resize(760, 800)
        panel = VideoPanel(_dialog)
        QtWidgets.QVBoxLayout(_dialog).addWidget(panel)
        _dialog.panel = panel
    _dialog.panel.set_owner(owner)
    _dialog.show()
    _dialog.raise_()
    _dialog.activateWindow()
    return _dialog
