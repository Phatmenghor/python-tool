"""Native playback for a finished video export."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout


class VideoPreview(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"Video Preview · {path.name}")
        self.resize(880, 560)
        layout = QVBoxLayout(self)
        video = QVideoWidget(self)
        layout.addWidget(video, 1)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(video)
        controls = QHBoxLayout()
        play = QPushButton("Play")
        play.clicked.connect(self.toggle_play)
        controls.addWidget(play)
        self.player.playbackStateChanged.connect(
            lambda state: play.setText("Pause" if state == QMediaPlayer.PlaybackState.PlayingState else "Play")
        )
        seek = QSlider(Qt.Orientation.Horizontal)
        seek.setAccessibleName("Video position")
        seek.setRange(0, 0)
        seek.sliderMoved.connect(self.player.setPosition)
        self.player.durationChanged.connect(seek.setMaximum)
        self.player.positionChanged.connect(lambda value: seek.setValue(value) if not seek.isSliderDown() else None)
        controls.addWidget(seek, 1)
        volume = QSlider(Qt.Orientation.Horizontal)
        volume.setAccessibleName("Volume")
        volume.setRange(0, 100)
        volume.setValue(75)
        self.audio.setVolume(.75)
        volume.valueChanged.connect(lambda value: self.audio.setVolume(value / 100))
        controls.addWidget(volume)
        layout.addLayout(controls)
        status = QLabel()
        status.setWordWrap(True)
        status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(status)
        self.player.errorOccurred.connect(lambda _error, message: status.setText(message))
        self.finished.connect(self.player.stop)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()
