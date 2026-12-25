#!/usr/bin/env python3
"""Photo Booth: fotos e vídeos com a câmera, no estilo do app do macOS.

- Prévia espelhada; botão vermelho; contagem 3-2-1 com flash da tela e som de obturador.
- Modos: 4 fotos seguidas (salvas numa grade 2×2), foto única e vídeo (com som).
- Efeitos ao vivo em duas páginas de 3×3: cores (Sépia, Preto e Branco, Termal, Raio X, Pop Art…) e
  distorções (Bolha, Redemoinho, Espelho, Olho de Peixe…).
- Tira de miniaturas embaixo; a seleção mostra a foto; Apagar manda para a Lixeira.
Fotos e vídeos ficam em ~/Imagens/Photo Booth. Câmera pelo QtMultimedia, efeitos com numpy, vídeo pelo ffmpeg.
"""
import math
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
try:
    import marca                      # comum/marca.py: nomes da marca ativa (Pomar, ou o pacote instalado)
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'comum'))
    import marca
try:
    import som                        # comum/som.py: sons do sistema (Ajustes ▸ Som)
except ImportError:
    som = None
from PyQt5.QtCore import QEvent, QPointF, QProcess, QRectF, QSize, QTimer, QUrl, Qt, pyqtSignal, QObject
from PyQt5.QtGui import (QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPalette, QPen,
                         QPixmap)
from PyQt5.QtWidgets import (QAction, QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QMainWindow, QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

__version__ = '1.0.0'
FFMPEG = os.environ.get('MACBOOK_PHOTOBOOTH_FFMPEG', 'ffmpeg')
SOM = next((s for s in ('/usr/share/sounds/freedesktop/stereo/camera-shutter.oga', '/usr/share/sounds/kamoso-shutter.wav')
            if os.path.exists(s)), '')
QPS_VIDEO = 15


def pasta_fotos():
    from PyQt5.QtCore import QStandardPaths
    base = os.environ.get('MACBOOK_PHOTOBOOTH_PASTA') or os.path.join(
        QStandardPaths.writableLocation(QStandardPaths.PicturesLocation), marca.nome('photobooth'))
    os.makedirs(base, exist_ok=True)
    return base


# ---------------------------------------------------------------- imagens <-> numpy
def para_np(img):
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    ptr = img.constBits()
    ptr.setsize(h * bpl)
    return np.frombuffer(ptr, np.uint8).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3).copy()


def para_qimage(a):
    a = np.ascontiguousarray(a, dtype=np.uint8)
    h, w, _ = a.shape
    return QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def lum(a):
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def borrar(a, fator=8):
    """Desfoque rápido: reduz e amplia (suave) com o próprio Qt."""
    img = para_qimage(a)
    w, h = img.width(), img.height()
    peq = img.scaled(max(1, w // fator), max(1, h // fator), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return para_np(peq.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))


def bordas(a):
    g = lum(a)
    gx = np.abs(np.diff(g, axis=1, append=g[:, -1:]))
    gy = np.abs(np.diff(g, axis=0, append=g[-1:, :]))
    return np.clip((gx + gy) * 2.2, 0, 255)


def _lut_termal():
    x = np.linspace(0, 1, 256)
    r = np.clip(1.5 - np.abs(4 * x - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * x - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * x - 1), 0, 1)
    return (np.stack([r, g, b], 1) * 255).astype(np.uint8)


LUT_TERMAL = _lut_termal()


# ---------------------------------------------------------------- efeitos de cor
def e_normal(a):
    return a


def e_sepia(a):
    m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]])
    return np.clip(a @ m.T, 0, 255).astype(np.uint8)


def e_pb(a):
    l = lum(a)
    l = np.clip((l - 128) * 1.25 + 128, 0, 255)
    return np.repeat(l[..., None], 3, 2).astype(np.uint8)


def e_brilho(a):
    b = borrar(a, 10).astype(np.float32)
    x = a.astype(np.float32)
    return np.clip(255 - (255 - x) * (255 - b * 0.9) / 255, 0, 255).astype(np.uint8)


def e_lapis(a):
    claro = 255 - (255 - a.astype(np.float32)) * 0.45
    linhas = 1 - bordas(a)[..., None] / 255
    return np.clip(claro * linhas, 0, 255).astype(np.uint8)


def e_termal(a):
    return LUT_TERMAL[np.clip(lum(a), 0, 255).astype(np.uint8)]


def e_raiox(a):
    l = 255 - lum(a)
    return np.clip(np.stack([l * 0.75, l * 0.9, l * 1.05], 2), 0, 255).astype(np.uint8)


def e_popart(a):
    h, w, _ = a.shape
    peq = para_np(para_qimage(a).scaled(max(1, w // 2), max(1, h // 2), Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    l = lum(peq)
    nivel = (l > 85).astype(np.uint8) + (l > 170)
    cores = [((30, 20, 120), (240, 60, 140), (255, 230, 60)), ((10, 90, 60), (255, 120, 20), (120, 230, 255)),
             ((90, 10, 30), (60, 200, 90), (250, 250, 180)), ((20, 20, 20), (40, 120, 255), (255, 170, 210))]
    q = [np.array(c, np.uint8)[nivel] for c in cores]
    grade = np.vstack([np.hstack([q[0], q[1]]), np.hstack([q[2], q[3]])])
    return grade[:h, :w] if grade.shape[0] >= h and grade.shape[1] >= w else \
        para_np(para_qimage(grade).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))


def e_quadrinhos(a):
    poster = (a // 64) * 64 + 32
    linhas = bordas(a) > 60
    out = poster.copy()
    out[linhas] = 0
    return out


# ---------------------------------------------------------------- distorções (mapas pré-calculados)
_MAPAS = {}


def _mapa(nome, h, w):
    k = (nome, h, w)
    if k in _MAPAS:
        return _MAPAS[k]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w / 2, h / 2
    dx, dy = x - cx, y - cy
    r = np.sqrt(dx * dx + dy * dy)
    R = min(w, h) * 0.45
    nr = np.clip(r / R, 0, None)
    if nome == 'bolha':
        f = np.where(nr < 1, np.power(nr, 0.6) / np.maximum(nr, 1e-6), 1)
        sx, sy = cx + dx * f, cy + dy * f
    elif nome == 'amassado':
        f = np.where(nr < 1, np.power(nr, 1.8) / np.maximum(nr, 1e-6), 1)
        sx, sy = cx + dx * f, cy + dy * f
    elif nome == 'redemoinho':
        ang = np.where(nr < 1, (1 - nr) ** 2 * 2.6, 0)
        c, s = np.cos(ang), np.sin(ang)
        sx, sy = cx + dx * c - dy * s, cy + dx * s + dy * c
    elif nome == 'espremer':
        f = 1 + 0.9 * np.exp(-(dx / (w * 0.22)) ** 2)
        sx, sy = cx + dx * f, y
    elif nome == 'espelho':
        sx, sy = np.where(x < cx, x, w - 1 - x), y
    elif nome == 'tunel':
        lim = R * 0.45
        f = np.where(r > lim, lim / np.maximum(r, 1e-6), 1)
        sx, sy = cx + dx * f, cy + dy * f
    elif nome == 'olho':
        rr = np.where(nr < 1, np.arcsin(np.clip(nr, 0, 1)) / (math.pi / 2), nr)
        f = np.where(nr > 0, rr / np.maximum(nr, 1e-6), 1)
        sx, sy = cx + dx * f, cy + dy * f
    elif nome == 'esticar':
        f = 1 / (1 + 0.8 * np.exp(-(dy / (h * 0.2)) ** 2))
        sx, sy = x, cy + dy * f
    else:
        sx, sy = x, y
    m = (np.clip(sy, 0, h - 1).astype(np.intp), np.clip(sx, 0, w - 1).astype(np.intp))
    _MAPAS[k] = m
    return m


def distorcao(nome):
    def f(a):
        my, mx = _mapa(nome, a.shape[0], a.shape[1])
        return a[my, mx]
    return f


# Duas páginas, Normal no meio, como no Photo Booth
EFEITOS = [
    [('Sépia', e_sepia), ('Preto e Branco', e_pb), ('Brilho', e_brilho),
     ('Lápis de Cor', e_lapis), ('Normal', e_normal), ('Termal', e_termal),
     ('Raio X', e_raiox), ('Pop Art', e_popart), ('Quadrinhos', e_quadrinhos)],
    [('Bolha', distorcao('bolha')), ('Amassado', distorcao('amassado')), ('Redemoinho', distorcao('redemoinho')),
     ('Espremer', distorcao('espremer')), ('Normal', e_normal), ('Espelho', distorcao('espelho')),
     ('Túnel de Luz', distorcao('tunel')), ('Olho de Peixe', distorcao('olho')), ('Esticar', distorcao('esticar'))],
]
POR_NOME = {n: f for pg in EFEITOS for n, f in pg}


# ---------------------------------------------------------------- câmera
class Camera(QObject):
    """Quadros da câmera como QImage (RGB), pelo QtMultimedia (GStreamer)."""
    quadro = pyqtSignal(QImage)
    erro = pyqtSignal(str)

    def __init__(self, pai=None):
        super().__init__(pai)
        from PyQt5.QtMultimedia import (QAbstractVideoBuffer, QAbstractVideoSurface, QCamera, QCameraInfo,
                                        QCameraViewfinderSettings, QVideoFrame)
        self._mods = (QAbstractVideoBuffer, QVideoFrame)
        pai_obj = self

        class Superficie(QAbstractVideoSurface):
            def supportedPixelFormats(self, tipo=QAbstractVideoBuffer.NoHandle):
                return [QVideoFrame.Format_RGB32, QVideoFrame.Format_ARGB32, QVideoFrame.Format_BGR32,
                        QVideoFrame.Format_RGB24]

            def present(self, frame):
                pai_obj._recebido(frame)
                return True

        cams = QCameraInfo.availableCameras()
        if not cams:
            QTimer.singleShot(0, lambda: self.erro.emit('Nenhuma câmera encontrada.'))
            self.cam = None
            return
        self.cam = QCamera(cams[0])
        self.sup = Superficie()
        self.cam.setViewfinder(self.sup)
        try:
            cfg = QCameraViewfinderSettings()
            cfg.setResolution(QSize(1280, 720))
            self.cam.setViewfinderSettings(cfg)
        except Exception:
            pass
        self.cam.error.connect(lambda *_: self.erro.emit(self.cam.errorString() or 'A câmera não respondeu.'))

    def _recebido(self, frame):
        QAbstractVideoBuffer, QVideoFrame = self._mods
        f = QVideoFrame(frame)
        if not f.map(QAbstractVideoBuffer.ReadOnly):
            return
        try:
            fmt = QVideoFrame.imageFormatFromPixelFormat(f.pixelFormat())
            if fmt == QImage.Format_Invalid:
                return
            ptr = f.bits()
            ptr.setsize(f.mappedBytes())
            img = QImage(bytes(ptr), f.width(), f.height(), f.bytesPerLine(), fmt).convertToFormat(QImage.Format_RGB888)
        finally:
            f.unmap()
        self.quadro.emit(img)

    def ligar(self):
        if self.cam:
            self.cam.start()

    def desligar(self):
        if self.cam:
            self.cam.stop()


class CameraFalsa(QObject):
    """Para testes e para máquinas sem câmera: um degradê que se mexe."""
    quadro = pyqtSignal(QImage)
    erro = pyqtSignal(str)

    def __init__(self, pai=None, tamanho=(320, 180)):
        super().__init__(pai)
        self.w, self.h = tamanho
        self.t = QTimer(self)
        self.t.setInterval(33)
        self.t.timeout.connect(self._gerar)
        self.n = 0

    def _gerar(self):
        self.n += 1
        y, x = np.mgrid[0:self.h, 0:self.w]
        a = np.stack([(x * 255 // self.w), (y * 255 // self.h), np.full_like(x, (self.n * 5) % 255)], 2)
        a[self.h // 3:self.h // 2, self.w // 5:self.w // 3] = 255      # um bloco branco à esquerda
        self.quadro.emit(para_qimage(a.astype(np.uint8)))

    def ligar(self):
        self.t.start()

    def desligar(self):
        self.t.stop()


# ---------------------------------------------------------------- widgets
class Previa(QWidget):
    """Mostra a câmera (ou a foto escolhida), a contagem e o flash."""
    clicado = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.img = None
        self.contagem = ''
        self.flash = 0.0
        self.grade = None          # [(nome, QImage)] quando a grade de efeitos está aberta
        self.pagina_efeitos = 0
        self.gravando = None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(480, 270)

    def area(self, w=None, h=None):
        W, H = self.width(), self.height()
        w, h = w or 16, h or 9
        esc = min(W / w, H / h)
        return QRectF((W - w * esc) / 2, (H - h * esc) / 2, w * esc, h * esc)

    def celulas(self):
        r = self.area(16, 9)
        cw, ch = r.width() / 3, r.height() / 3
        return [QRectF(r.left() + (i % 3) * cw + 3, r.top() + (i // 3) * ch + 3, cw - 6, ch - 6) for i in range(9)]

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0))
        if self.grade:
            f = QFont(self.font())
            f.setPixelSize(13)
            f.setBold(True)
            p.setFont(f)
            for (nome, img), c in zip(self.grade, self.celulas()):
                p.drawImage(c, img)
                p.setPen(QColor(0, 0, 0, 160))
                p.drawText(c.adjusted(0, 0, 0, -9).translated(1, 1), Qt.AlignHCenter | Qt.AlignBottom, nome)
                p.setPen(Qt.white)
                p.drawText(c.adjusted(0, 0, 0, -9), Qt.AlignHCenter | Qt.AlignBottom, nome)
        elif self.img is not None:
            p.drawImage(self.area(self.img.width(), self.img.height()), self.img)
        if self.contagem:
            f = QFont(self.font())
            f.setPixelSize(int(self.height() * 0.22))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 230))
            p.drawText(self.rect().adjusted(0, 0, 0, -20), Qt.AlignHCenter | Qt.AlignBottom, self.contagem)
        if self.gravando is not None:
            seg = int(time.monotonic() - self.gravando)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 59, 48))
            p.drawEllipse(QPointF(24, 24), 7, 7)
            f = QFont(self.font())
            f.setPixelSize(15)
            f.setBold(True)
            p.setFont(f)
            p.setPen(Qt.white)
            p.drawText(QPointF(38, 30), f'{seg // 60:02d}:{seg % 60:02d}')
        if self.flash > 0:
            p.fillRect(self.rect(), QColor(255, 255, 255, int(255 * self.flash)))

    def mouseReleaseEvent(self, e):
        if self.grade:
            for i, c in enumerate(self.celulas()):
                if c.contains(QPointF(e.pos())):
                    self.clicado.emit(i)
                    return


class Disparador(QPushButton):
    """O botão vermelho: câmera (foto), ou gravar/parar (vídeo)."""

    def __init__(self):
        super().__init__()
        self.modo = 'foto'
        self.gravando = False
        self.setFixedSize(56, 56)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('Tirar foto (⌘T)')
        self.setFlat(True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(3, 3, self.width() - 6, self.height() - 6)
        p.setPen(QPen(QColor(0, 0, 0, 60), 1))
        p.setBrush(QColor(200, 30, 30) if self.isDown() else QColor(255, 59, 48) if self.isEnabled()
                   else QColor(150, 150, 150))
        p.drawEllipse(r)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        c = r.center()
        if self.gravando:
            p.drawRoundedRect(QRectF(c.x() - 8, c.y() - 8, 16, 16), 3, 3)
        elif self.modo == 'video':
            p.drawRoundedRect(QRectF(c.x() - 11, c.y() - 7, 15, 14), 3, 3)
            caminho = QPainterPath()
            caminho.moveTo(c.x() + 5, c.y() - 1)
            caminho.lineTo(c.x() + 11, c.y() - 6)
            caminho.lineTo(c.x() + 11, c.y() + 6)
            caminho.lineTo(c.x() + 5, c.y() + 1)
            p.drawPath(caminho)
        else:
            p.drawRoundedRect(QRectF(c.x() - 12, c.y() - 7, 24, 16), 3, 3)
            p.drawRect(QRectF(c.x() - 5, c.y() - 10, 10, 4))
            p.setBrush(QColor(255, 59, 48))
            p.drawEllipse(c + QPointF(0, 1), 4.5, 4.5)


class BotaoModo(QPushButton):
    def __init__(self, modo, dica):
        super().__init__()
        self.modo = modo
        self.setCheckable(True)
        self.setFixedSize(34, 26)
        self.setToolTip(dica)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cor = self.palette().color(QPalette.ButtonText)
        if self.isChecked():
            caminho = QPainterPath()
            caminho.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
            p.fillPath(caminho, QColor(128, 128, 128, 90))
        p.setPen(QPen(cor, 1.4))
        p.setBrush(Qt.NoBrush)
        c = QRectF(self.rect()).center()
        if self.modo == '4':
            for dx in (-6, 1):
                for dy in (-6, 1):
                    p.drawRect(QRectF(c.x() + dx, c.y() + dy, 5, 5))
        elif self.modo == 'foto':
            p.drawRect(QRectF(c.x() - 7, c.y() - 5, 14, 10))
        else:
            p.drawRect(QRectF(c.x() - 8, c.y() - 5, 11, 10))
            p.drawLine(QPointF(c.x() + 4, c.y() - 2), QPointF(c.x() + 8, c.y() - 5))
            p.drawLine(QPointF(c.x() + 4, c.y() + 2), QPointF(c.x() + 8, c.y() + 5))
            p.drawLine(QPointF(c.x() + 8, c.y() - 5), QPointF(c.x() + 8, c.y() + 5))


# ---------------------------------------------------------------- janela
class PhotoBooth(QMainWindow):
    def __init__(self, camera=None):
        super().__init__()
        self.setWindowTitle(marca.nome('photobooth'))
        self.resize(960, 700)
        self.setMinimumSize(640, 500)
        self.pasta = pasta_fotos()
        self.efeito = 'Normal'
        self.modo = 'foto'
        self.ultimo = None             # último quadro (numpy, já espelhado)
        self.vendo = None              # caminho da foto selecionada (fora do modo ao vivo)
        self.ocupado = False
        self.espelhar = True
        self.flash_ligado = True
        self.contagem_s = float(os.environ.get('MACBOOK_PHOTOBOOTH_CONTAGEM', '1'))
        self.video = None
        self.mostrou_erro = False

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.previa = Previa()
        self.previa.clicado.connect(self.escolher_efeito)
        v.addWidget(self.previa, 1)
        barra = QWidget()
        barra.setObjectName('barra')
        barra.setAttribute(Qt.WA_StyledBackground, True)
        barra.setFixedHeight(76)
        h = QHBoxLayout(barra)
        h.setContentsMargins(16, 8, 16, 8)
        self.modos = {}
        for m, dica in (('4', 'Tirar quatro fotos'), ('foto', 'Tirar uma foto'), ('video', 'Gravar um vídeo')):
            b = BotaoModo(m, dica)
            b.clicked.connect(lambda _=False, m=m: self.mudar_modo(m))
            self.modos[m] = b
            h.addWidget(b)
        self.modos['foto'].setChecked(True)
        h.addStretch(1)
        self.ant = QPushButton('‹')
        self.prox = QPushButton('›')
        for b, d in ((self.ant, -1), (self.prox, 1)):
            b.setObjectName('seta')
            b.setFixedSize(30, 30)
            b.clicked.connect(lambda _=False, d=d: self.pagina_efeitos(d))
            b.hide()
        h.addWidget(self.ant)
        self.disparador = Disparador()
        self.disparador.clicked.connect(self.disparar)
        h.addWidget(self.disparador)
        h.addWidget(self.prox)
        h.addStretch(1)
        self.bt_efeitos = QPushButton('Efeitos')
        self.bt_efeitos.setObjectName('efeitos')
        self.bt_efeitos.setCheckable(True)
        self.bt_efeitos.setCursor(Qt.PointingHandCursor)
        self.bt_efeitos.clicked.connect(self.alternar_efeitos)
        h.addWidget(self.bt_efeitos)
        v.addWidget(barra)
        self.tira = QListWidget()
        self.tira.setObjectName('tira')
        self.tira.setViewMode(QListWidget.IconMode)
        self.tira.setFlow(QListWidget.LeftToRight)
        self.tira.setWrapping(False)
        self.tira.setIconSize(QSize(96, 54))
        self.tira.setFixedHeight(84)
        self.tira.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tira.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tira.setMovement(QListWidget.Static)
        self.tira.setSpacing(4)
        self.tira.itemSelectionChanged.connect(self._selecionou)
        self.tira.installEventFilter(self)
        v.addWidget(self.tira)
        self.setCentralWidget(central)
        self._menus()
        self._estilo()
        self.carregar_tira()

        self.camera = camera or Camera(self)
        self.camera.quadro.connect(self._quadro)
        self.camera.erro.connect(self._erro_camera)
        self.camera.ligar()
        self.relogio_video = QTimer(self)
        self.relogio_video.setInterval(int(1000 / QPS_VIDEO))
        self.relogio_video.timeout.connect(self._quadro_video)
        self.sem_quadro = QTimer(self)
        self.sem_quadro.setSingleShot(True)
        self.sem_quadro.setInterval(6000)
        self.sem_quadro.timeout.connect(lambda: self._erro_camera('A câmera não enviou imagem.'))
        self.sem_quadro.start()

    # ---------- aparência e menus
    def _estilo(self):
        escuro = self.palette().color(QPalette.Window).lightness() < 128
        barra = '#2b2b2d' if escuro else '#e9e9eb'
        tira = '#1f1f21' if escuro else '#f6f6f7'
        texto = '#ffffff' if escuro else '#1d1d1f'
        self.setStyleSheet(f"""
            QWidget#barra {{ background: {barra}; border-top: 1px solid rgba(128,128,128,0.25); }}
            QListWidget#tira {{ background: {tira}; border: none; border-top: 1px solid rgba(128,128,128,0.2); }}
            QListWidget#tira::item:selected {{ background: rgba(10,132,255,0.35); border-radius: 4px; }}
            QPushButton#efeitos {{ color: {texto}; background: rgba(128,128,128,0.18); border: none;
                                   border-radius: 6px; padding: 5px 14px; font-weight: 600; }}
            QPushButton#efeitos:checked {{ background: rgba(10,132,255,0.85); color: white; }}
            QPushButton#seta {{ color: {texto}; background: transparent; border: none; font-size: 22px; }}
        """)

    def changeEvent(self, e):
        if e.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange) and not getattr(self, '_estilando', 0):
            self._estilando = 1
            self._estilo()
            self._estilando = 0
        super().changeEvent(e)

    def _menus(self):
        def acao(menu, nome, atalho, f, marcavel=None):
            a = QAction(nome, self)
            if atalho:
                a.setShortcuts([QKeySequence(x) for x in (atalho if isinstance(atalho, (list, tuple)) else [atalho])])
            if marcavel is not None:
                a.setCheckable(True)
                a.setChecked(marcavel)
                a.toggled.connect(f)
            else:
                a.triggered.connect(f)
            menu.addAction(a)
            return a
        m = self.menuBar().addMenu('Arquivo')
        acao(m, 'Abrir na Pré-Visualização', 'Ctrl+O', self.abrir_externo)
        acao(m, marca.texto('Mostrar {no:finder}'), 'Ctrl+Shift+R', self.mostrar_no_finder)
        m.addSeparator()
        acao(m, marca.texto('Sair {do:photobooth}'), 'Ctrl+Q', self.close)
        m = self.menuBar().addMenu('Editar')
        acao(m, 'Apagar', 'Delete', self.apagar)
        m = self.menuBar().addMenu('Visualizar')
        acao(m, 'Mostrar Efeitos', 'Ctrl+E', lambda: (self.bt_efeitos.toggle(), self.alternar_efeitos()))
        acao(m, 'Próximo Efeito', ['Ctrl+Right', 'End'], lambda: self._passo_efeito(1))
        acao(m, 'Efeito Anterior', ['Ctrl+Left', 'Home'], lambda: self._passo_efeito(-1))
        acao(m, 'Efeito Normal', 'Ctrl+Shift+E', lambda: self.escolher_efeito_nome('Normal'))
        m = self.menuBar().addMenu('Câmera')
        acao(m, 'Tirar Foto', 'Ctrl+T', self.disparar)
        acao(m, 'Ativar Flash da Tela', None, lambda v: setattr(self, 'flash_ligado', v), marcavel=True)
        acao(m, 'Espelhar a Imagem', None, lambda v: setattr(self, 'espelhar', v), marcavel=True)
        m = self.menuBar().addMenu('Janela')
        acao(m, 'Minimizar', 'Ctrl+M', self.showMinimized)
        acao(m, 'Fechar', 'Ctrl+W', self.close)

    # ---------- câmera e prévia
    def _erro_camera(self, msg):
        if self.mostrou_erro or self.ultimo is not None:
            return
        self.mostrou_erro = True
        self.disparador.setEnabled(False)
        self.previa.contagem = ''
        self.previa.img = None
        caixa = QMessageBox(QMessageBox.Warning, marca.nome('photobooth'), 'Não há câmera conectada.', QMessageBox.Ok, self)
        caixa.setInformativeText(msg + marca.texto(' Feche outros apps que estejam usando a câmera e abra {o:photobooth} de novo.'))
        caixa.open()

    def _quadro(self, img):
        self.sem_quadro.stop()
        self.ultimo_cheio = img                       # resolução da câmera, para as fotos
        largura = 640                                 # prévia e vídeo menores: leves para a CPU
        if img.width() > largura:
            img = img.scaledToWidth(largura, Qt.FastTransformation)
        a = para_np(img)
        if self.espelhar:
            a = a[:, ::-1]
        self.ultimo = np.ascontiguousarray(a)
        if self.previa.grade is not None:
            pg = EFEITOS[self.previa.pagina_efeitos]
            peq = self.ultimo[::3, ::3]
            self.previa.grade = [(n, para_qimage(f(peq))) for n, f in pg]
        elif self.vendo is None:
            self.previa.img = para_qimage(POR_NOME[self.efeito](self.ultimo))
        self.previa.update()

    # ---------- efeitos
    def alternar_efeitos(self):
        if self.bt_efeitos.isChecked() and self.vendo is None:
            self.previa.grade = []
            self.ant.show()
            self.prox.show()
        else:
            self.bt_efeitos.setChecked(False)
            self.previa.grade = None
            self.ant.hide()
            self.prox.hide()
        self.previa.update()

    def pagina_efeitos(self, d):
        self.previa.pagina_efeitos = (self.previa.pagina_efeitos + d) % len(EFEITOS)
        self.previa.update()

    def escolher_efeito(self, i):
        self.escolher_efeito_nome(EFEITOS[self.previa.pagina_efeitos][i][0])

    def escolher_efeito_nome(self, nome):
        self.efeito = nome
        self.bt_efeitos.setChecked(False)
        self.alternar_efeitos()

    def _passo_efeito(self, d):
        nomes = [n for pg in EFEITOS for n, _ in pg if n != 'Normal'] + ['Normal']
        i = nomes.index(self.efeito) if self.efeito in nomes else len(nomes) - 1
        self.efeito = nomes[(i + d) % len(nomes)]

    # ---------- modos e disparo
    def mudar_modo(self, m):
        if self.ocupado:
            self.modos[self.modo].setChecked(True)
            return
        self.modo = m
        for k, b in self.modos.items():
            b.setChecked(k == m)
        self.disparador.modo = m
        self.disparador.setToolTip({'4': 'Tirar quatro fotos (⌘T)', 'foto': 'Tirar foto (⌘T)',
                                    'video': 'Gravar vídeo (⌘T)'}[m])
        self.disparador.update()

    def disparar(self):
        if self.video is not None:
            self.parar_video()
            return
        if self.ocupado or self.ultimo is None:
            return
        self.voltar_ao_vivo()
        self.ocupado = True
        self.disparador.setEnabled(False)
        for b in self.modos.values():
            b.setEnabled(False)
        self._contar(3, self._depois_contagem)

    def _contar(self, n, fim):
        if n == 0:
            self.previa.contagem = ''
            self.previa.update()
            fim()
            return
        self.previa.contagem = str(n)
        self.previa.update()
        if som is not None:     # bipe da contagem 3-2-1
            som.tocar('countdown-tick')
        QTimer.singleShot(int(self.contagem_s * 1000 / 3) or 1, lambda: self._contar(n - 1, fim))

    def _depois_contagem(self):
        if self.modo == 'video':
            self.comecar_video()
        elif self.modo == '4':
            self._quatro([])
        else:
            a = self._clicar()
            self._salvar_foto(a)
            self._liberar()

    def _clicar(self):
        """Uma foto: flash, som e o quadro atual com o efeito escolhido."""
        if self.flash_ligado:
            self._flash()
        if som is not None:     # obturador da marca (Ajustes ▸ Som)
            som.tocar('camera-shutter')
        elif SOM:       # PipeWire (pw-play); paplay só se existir
            for prog in ('pw-play', 'paplay'):
                if subprocess.call(['which', prog], stdout=subprocess.DEVNULL) == 0:
                    QProcess.startDetached(prog, [SOM])
                    break
        a = para_np(self.ultimo_cheio)
        if self.espelhar:
            a = np.ascontiguousarray(a[:, ::-1])
        return POR_NOME[self.efeito](a).copy()

    def _flash(self):
        self.previa.flash = 1.0
        t = QTimer(self)
        inicio = time.monotonic()

        def passo():
            v = 1.0 - (time.monotonic() - inicio) / 0.35
            self.previa.flash = max(0.0, v)
            self.previa.update()
            if v <= 0:
                t.stop()
                t.deleteLater()
        t.timeout.connect(passo)
        t.start(16)

    def _quatro(self, fotos):
        fotos.append(self._clicar())
        if len(fotos) < 4:
            QTimer.singleShot(int(max(150, self.contagem_s * 1000 / 3)), lambda: self._quatro(fotos))
            return
        h, w, _ = fotos[0].shape
        grade = np.vstack([np.hstack(fotos[:2]), np.hstack(fotos[2:])])
        self._salvar_foto(grade)
        self._liberar()

    def _liberar(self):
        self.ocupado = False
        self.disparador.setEnabled(True)
        for b in self.modos.values():
            b.setEnabled(True)

    def _nome(self, ext):
        base = datetime.now().strftime(marca.nome('photobooth').replace('%', '%%') + ' %d-%m-%Y às %H.%M.%S')
        n, caminho = 1, os.path.join(self.pasta, f'{base}.{ext}')
        while os.path.exists(caminho):
            n += 1
            caminho = os.path.join(self.pasta, f'{base} ({n}).{ext}')
        return caminho

    def _salvar_foto(self, a):
        caminho = self._nome('jpg')
        para_qimage(a).save(caminho, 'JPG', 92)
        self._adicionar_na_tira(caminho, para_qimage(a))
        return caminho

    # ---------- vídeo (ffmpeg: quadros pela entrada padrão + som do microfone)
    def comecar_video(self):
        h, w, _ = self.ultimo.shape
        w, h = w - w % 2, h - h % 2
        self.video_tam = (w, h)
        self.video_arq = self._nome('mp4')
        args = ['-hide_banner', '-loglevel', 'error', '-y',
                '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(QPS_VIDEO), '-i', '-',
                '-f', 'pulse', '-thread_queue_size', '512', '-i', 'default',
                '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
                self.video_arq]
        self.video = QProcess(self)
        self.video.start(FFMPEG, args)
        if not self.video.waitForStarted(3000):
            self.video = None
            self._liberar()
            QMessageBox.warning(self, marca.nome('photobooth'), 'Não foi possível gravar o vídeo (ffmpeg não encontrado).')
            return
        self.primeiro_quadro = self.ultimo.copy()
        self.disparador.gravando = True
        self.disparador.setEnabled(True)
        self.disparador.setToolTip('Parar a gravação (⌘T)')
        self.disparador.update()
        self.previa.gravando = time.monotonic()
        self.relogio_video.start()

    def _quadro_video(self):
        if self.video is None or self.ultimo is None:
            return
        w, h = self.video_tam
        a = POR_NOME[self.efeito](self.ultimo)[:h, :w]
        self.video.write(np.ascontiguousarray(a).tobytes())
        self.previa.update()

    def parar_video(self):
        self.relogio_video.stop()
        v, self.video = self.video, None
        v.closeWriteChannel()
        if not v.waitForFinished(15000):
            v.kill()
        self.disparador.gravando = False
        self.previa.gravando = None
        self.disparador.update()
        if os.path.exists(self.video_arq):
            self._adicionar_na_tira(self.video_arq, para_qimage(POR_NOME[self.efeito](self.primeiro_quadro)))
        self._liberar()

    # ---------- tira de miniaturas
    def carregar_tira(self):
        self.tira.clear()
        arqs = sorted((os.path.join(self.pasta, f) for f in os.listdir(self.pasta)
                       if f.lower().endswith(('.jpg', '.jpeg', '.png', '.mp4'))), key=os.path.getmtime)
        for a in arqs:
            img = QImage(a) if not a.endswith('.mp4') else QImage()
            self._adicionar_na_tira(a, img, selecionar=False)

    def _adicionar_na_tira(self, caminho, img, selecionar=False):
        if img.isNull():
            px = QIcon.fromTheme('video-x-generic').pixmap(54, 54)
        else:
            px = QPixmap.fromImage(img.scaled(96, 54, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        it = QListWidgetItem(QIcon(px), '')
        it.setData(Qt.UserRole, caminho)
        it.setToolTip(os.path.basename(caminho))
        it.setSizeHint(QSize(104, 64))
        self.tira.addItem(it)
        self.tira.scrollToItem(it)
        if selecionar:
            self.tira.setCurrentItem(it)

    def _selecionou(self):
        it = self.tira.currentItem()
        if it is None or not it.isSelected():
            self.voltar_ao_vivo()
            return
        caminho = it.data(Qt.UserRole)
        self.vendo = caminho
        self.bt_efeitos.setChecked(False)
        self.alternar_efeitos()
        if caminho.endswith('.mp4'):
            self.previa.img = it.icon().pixmap(640, 360).toImage()
        else:
            self.previa.img = QImage(caminho)
        self.previa.update()

    def voltar_ao_vivo(self):
        self.vendo = None
        self.tira.blockSignals(True)
        self.tira.clearSelection()
        self.tira.setCurrentRow(-1)
        self.tira.blockSignals(False)

    def eventFilter(self, obj, e):
        if obj is self.tira and e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.apagar()
            return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            if self.previa.grade is not None:
                self.escolher_efeito_nome(self.efeito)
            else:
                self.voltar_ao_vivo()
            return
        super().keyPressEvent(e)

    def selecionado(self):
        it = self.tira.currentItem()
        return it.data(Qt.UserRole) if it is not None and it.isSelected() else None

    def apagar(self):
        c = self.selecionado()
        if not c:
            return
        r = self.mover_para_lixeira(c)
        if r == 0 or not os.path.exists(c):
            self.tira.takeItem(self.tira.currentRow())
            self.voltar_ao_vivo()

    def mover_para_lixeira(self, caminho):
        return subprocess.call(['kioclient5', 'move', caminho, 'trash:/'], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)

    def abrir_externo(self):
        c = self.selecionado()
        if c:
            QProcess.startDetached('xdg-open', [c])

    def mostrar_no_finder(self):
        c = self.selecionado() or self.pasta
        QProcess.startDetached('arquivos', [os.path.dirname(c) if os.path.isfile(c) else c])

    def closeEvent(self, e):
        if self.video is not None:
            self.parar_video()
        self.camera.desligar()
        super().closeEvent(e)


def main():
    if '--version' in sys.argv:
        print(f'macbook-photobooth {__version__}')
        return
    os.environ.setdefault('XDG_CURRENT_DESKTOP', 'KDE')
    os.environ.setdefault('KDE_FULL_SESSION', 'true')
    os.environ.setdefault('KDE_SESSION_VERSION', '5')
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    __import__('importlib.util').util.find_spec('macmenu') and __import__('macmenu').instalar(app)  # menu de texto do Mac
    app.setApplicationName(marca.nome('photobooth'))
    app.setDesktopFileName('macbook-photobooth')
    app.setWindowIcon(QIcon.fromTheme('booth', QIcon.fromTheme('camera-photo')))
    cam = CameraFalsa() if os.environ.get('MACBOOK_PHOTOBOOTH_FALSA') else None
    j = PhotoBooth(cam)
    j.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
