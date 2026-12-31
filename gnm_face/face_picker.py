from pathlib import Path

from hutil.Qt import QtCore, QtGui, QtWidgets

from .video_job import PYTHON, ROOT, worker_env


class FacePicker(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 180)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.setCursor(QtCore.Qt.CrossCursor)
        self.image = QtGui.QImage()
        self.face_box = None
        self.anchor = None
        self.drag = None
        self.message = ""
        self.process = None
        self.delay = QtCore.QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self._decode)

    def load(self, source):
        self.delay.stop()
        if self.process is not None:
            old, self.process = self.process, None
            old.kill()
        self.image = QtGui.QImage()
        self.source = source.strip()
        self.message = "正在读取首帧…"
        self.reset()
        if self.source and not self.source.lower().endswith(".npz"):
            self.delay.start(200)

    def _decode(self):
        if not Path(self.source).is_file() or not PYTHON.is_file():
            self.message = "找不到视频或面捕环境，请检查路径。"
            self.update()
            return
        proc = QtCore.QProcess(self)
        self.process = proc
        environment = QtCore.QProcessEnvironment()
        for name, value in worker_env().items():
            environment.insert(name, value)
        proc.setProcessEnvironment(environment)
        proc.setWorkingDirectory(str(ROOT))
        proc.finished.connect(lambda code, status: self._ready(proc, code))
        proc.errorOccurred.connect(lambda error: self._error(proc, error))
        proc.start(str(PYTHON), ["-m", "gnm_face.preview", str(Path(self.source).resolve())])

    def _error(self, proc, error):
        if proc is self.process and error == QtCore.QProcess.FailedToStart:
            self.process = None
            self.message = proc.errorString()
            self.update()
            proc.deleteLater()

    def _ready(self, proc, code):
        proc.deleteLater()
        if proc is not self.process:
            return
        self.process = None
        if code:
            lines = bytes(proc.readAllStandardError()).decode("utf-8", "replace").splitlines()
            self.message = lines[-1] if lines else f"首帧解码失败，退出码 {code}"
        else:
            self.image = QtGui.QImage.fromData(proc.readAllStandardOutput())
            self.message = "首帧图像无效" if self.image.isNull() else ""
        self.changed.emit()
        self.update()

    def reset(self):
        self.anchor = self.drag = self.face_box = None
        if not self.image.isNull():
            self.message = ""
        self.changed.emit()
        self.update()

    def image_rect(self):
        # 以逻辑像素计算，去掉等比缩放产生的上下或左右留白。
        bounds = QtCore.QRectF(self.rect())
        size = QtCore.QSizeF(self.image.size()).scaled(bounds.size(), QtCore.Qt.KeepAspectRatio)
        rect = QtCore.QRectF(QtCore.QPointF(), size)
        rect.moveCenter(bounds.center())
        return rect

    def _pixel(self, point):
        rect = self.image_rect()
        return QtCore.QPoint(
            round(self.image.width() * (point.x() - rect.left()) / rect.width()),
            round(self.image.height() * (point.y() - rect.top()) / rect.height()),
        )

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.RightButton:
            self.reset()
        elif event.button() == QtCore.Qt.LeftButton and not self.image.isNull():
            if self.image_rect().contains(event.position()):
                self.anchor = event.position()
                self.drag = QtCore.QRectF(self.anchor, self.anchor)
                self.update()

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            self.drag = QtCore.QRectF(self.anchor, event.position()).normalized().intersected(self.image_rect())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.anchor is None or event.button() != QtCore.Qt.LeftButton:
            return
        self.mouseMoveEvent(event)
        a, b = self._pixel(self.drag.topLeft()), self._pixel(self.drag.bottomRight())
        self.anchor = self.drag = None
        if min(b.x() - a.x(), b.y() - a.y()) < 16:
            self.message = "选框太小，请重新拖动或恢复自动选择。"
            self.face_box = None
        else:
            self.message = ""
            self.face_box = (a.x(), a.y(), b.x(), b.y())
        self.changed.emit()
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#17191b"))
        if self.image.isNull():
            painter.setPen(QtGui.QColor("#dddddd"))
            painter.drawText(self.rect().adjusted(12, 8, -12, -8),
                             QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap, self.message)
            return
        rect = self.image_rect()
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        painter.drawImage(rect, self.image)
        selection = self.drag
        if selection is None and self.face_box:
            x, y, right, bottom = self.face_box
            sx, sy = rect.width()/self.image.width(), rect.height()/self.image.height()
            selection = QtCore.QRectF(rect.x()+x*sx, rect.y()+y*sy, (right-x)*sx, (bottom-y)*sy)
        if selection is not None:
            shade = QtGui.QPainterPath()
            shade.addRect(rect)
            shade.addRect(selection)
            painter.fillPath(shade, QtGui.QColor(0, 0, 0, 100))
            painter.setPen(QtGui.QPen(QtGui.QColor("#45ffaf"), 2))
            painter.drawRect(selection)
