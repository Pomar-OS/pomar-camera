#!/usr/bin/env python3
"""Testes do app de câmera (photobooth.py), sem tela e sem câmera (câmera falsa e ffmpeg falso).
Uso: python3 teste_photobooth.py [caminho/do/photobooth]   SO=trecho filtra os casos."""
import os
import shutil
import sys
import tempfile
import time
import traceback
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
BASE = Path(tempfile.mkdtemp(prefix='teste-photobooth-'))
PASTA = BASE / 'Fotos da câmera'
os.environ['MACBOOK_PHOTOBOOTH_PASTA'] = str(PASTA)
os.environ['MACBOOK_PHOTOBOOTH_CONTAGEM'] = '0.15'
LOG = BASE / 'ffmpeg.log'
FALSO = BASE / 'ffmpeg'
FALSO.write_text(f'#!/bin/bash\necho "$*" > {LOG}\nsaida="${{@: -1}}"\nwc -c > {BASE}/bytes\necho video > "$saida"\n')
FALSO.chmod(0o755)
os.environ['MACBOOK_PHOTOBOOTH_FFMPEG'] = str(FALSO)
PB = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('photobooth.py'))
casos = []


def caso(f):
    casos.append(f)
    return f


def main():
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QImage
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QMessageBox
    app = QApplication(sys.argv)
    spec = spec_from_file_location('photobooth', PB, loader=SourceFileLoader('photobooth', str(PB)))
    pb = module_from_spec(spec)
    spec.loader.exec_module(pb)
    pb.SOM = ''
    np = pb.np
    lixo = []

    def esperar(cond, t=5.0):
        fim = time.time() + t
        while time.time() < fim:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        app.processEvents()
        return bool(cond())

    estado = {}

    def janela():
        if 'j' not in estado:
            j = pb.PhotoBooth(pb.CameraFalsa(tamanho=(320, 180)))
            j.mover_para_lixeira = lambda c: (lixo.append(c), os.remove(c), 0)[2]
            j.show()
            assert esperar(lambda: j.ultimo is not None), 'a câmera falsa não mandou quadro'
            estado['j'] = j
        return estado['j']

    def fotos():
        return [p.name for p in sorted(PASTA.iterdir(), key=lambda p: p.stat().st_mtime_ns)]   # mais nova por último

    @caso
    def todos_os_efeitos_funcionam():
        a = (np.random.rand(90, 160, 3) * 255).astype(np.uint8)
        nomes = []
        for pg in pb.EFEITOS:
            assert len(pg) == 9 and pg[4][0] == 'Normal', [n for n, _ in pg]
            for nome, f in pg:
                r = f(a)
                assert r.shape == a.shape and r.dtype == np.uint8, (nome, r.shape, r.dtype)
                if nome != 'Normal':
                    assert not np.array_equal(r, a), f'{nome} não mudou a imagem'
                nomes.append(nome)
        assert len(set(nomes)) == 17, nomes

    @caso
    def previa_espelhada():
        j = janela()
        a = j.ultimo
        # o bloco branco da câmera falsa fica à esquerda no original: espelhado, vai para a direita
        meio = a.shape[1] // 2
        assert a[:, meio:].mean() > a[:, :meio].mean() - 40 and a[70, a.shape[1] - 1 - 70].min() == 255, 'não espelhou'
        assert j.previa.img is not None

    @caso
    def foto_com_contagem_e_flash():
        j = janela()
        antes = len(fotos())
        QTest.keyClick(j, Qt.Key_T, Qt.ControlModifier)
        assert esperar(lambda: j.previa.contagem == '3', 1), 'sem contagem'
        assert esperar(lambda: j.previa.flash > 0, 2), 'sem flash'
        assert esperar(lambda: len(fotos()) == antes + 1 and not j.ocupado, 3), fotos()
        f = PASTA / fotos()[-1]
        assert f.name.startswith(pb.marca.nome('photobooth') + ' ') and f.suffix == '.jpg', f.name
        img = QImage(str(f))
        assert (img.width(), img.height()) == (320, 180), img.size()
        assert j.tira.count() == antes + 1

    @caso
    def efeito_vai_para_a_foto():
        j = janela()
        j.bt_efeitos.click()
        assert esperar(lambda: j.previa.grade and len(j.previa.grade) == 9), 'grade de efeitos não abriu'
        QTest.mouseClick(j.previa, Qt.LeftButton, pos=j.previa.celulas()[1].center().toPoint())   # Preto e Branco
        assert j.efeito == 'Preto e Branco' and j.previa.grade is None, j.efeito
        j.disparar()
        assert esperar(lambda: not j.ocupado and j.tira.count() >= 2, 3)
        img = QImage(str(PASTA / fotos()[-1])).convertToFormat(QImage.Format_RGB888)
        a = pb.para_np(img).astype(int)
        assert np.abs(a[..., 0] - a[..., 1]).mean() < 6, 'a foto não saiu em preto e branco'
        j.escolher_efeito_nome('Normal')

    @caso
    def pagina_de_distorcoes():
        j = janela()
        j.bt_efeitos.click()
        j.prox.click()
        assert esperar(lambda: j.previa.grade and j.previa.grade[0][0] == 'Bolha'), 'não passou para as distorções'
        QTest.keyClick(j, Qt.Key_Escape)
        assert j.previa.grade is None, 'Esc não fechou os efeitos'
        j.previa.pagina_efeitos = 0

    @caso
    def quatro_fotos_numa_grade():
        j = janela()
        j.modos['4'].click()
        antes = len(fotos())
        j.disparar()
        assert esperar(lambda: not j.ocupado, 6), 'as quatro fotos não terminaram'
        assert len(fotos()) == antes + 1, 'deveria salvar uma imagem só'
        img = QImage(str(PASTA / fotos()[-1]))
        assert (img.width(), img.height()) == (640, 360), img.size()
        j.modos['foto'].click()

    @caso
    def video_com_som_pelo_ffmpeg():
        j = janela()
        j.modos['video'].click()
        assert j.disparador.modo == 'video'
        j.disparar()
        assert esperar(lambda: j.video is not None, 2), 'gravação não começou'
        assert j.disparador.gravando and j.previa.gravando is not None
        esperar(lambda: False, 0.6)
        j.disparar()     # o mesmo botão para
        assert esperar(lambda: j.video is None and not j.ocupado, 5)
        args = LOG.read_text()
        assert '-f rawvideo' in args and '-f pulse' in args and 'libx264' in args and args.strip().endswith('.mp4'), args
        assert int((BASE / 'bytes').read_text()) >= 320 * 180 * 3 * 3, 'poucos quadros enviados'
        assert fotos()[-1].endswith('.mp4')
        j.modos['foto'].click()

    @caso
    def selecionar_mostra_e_apagar_vai_para_a_lixeira():
        j = janela()
        n = j.tira.count()
        j.tira.setCurrentRow(0)
        j.tira.item(0).setSelected(True)
        assert esperar(lambda: j.vendo is not None), 'selecionar não mostrou a foto'
        alvo = j.vendo
        j.tira.setFocus()
        QTest.keyClick(j.tira, Qt.Key_Delete)
        assert lixo[-1:] == [alvo] and j.tira.count() == n - 1, (lixo, j.tira.count())
        assert j.vendo is None, 'não voltou para a câmera'

    @caso
    def tira_recarrega_o_que_ja_existe():
        j2 = pb.PhotoBooth(pb.CameraFalsa(tamanho=(320, 180)))
        assert j2.tira.count() == len(fotos()), (j2.tira.count(), fotos())
        j2.close()

    @caso
    def sem_camera_avisa():
        class Morta(pb.CameraFalsa):
            def ligar(self):
                self.erro.emit('Nenhuma câmera encontrada.')
        j3 = pb.PhotoBooth(Morta())
        j3.show()
        assert esperar(lambda: any(c.isVisible() for c in j3.findChildren(QMessageBox)), 2), 'não avisou'
        assert not j3.disparador.isEnabled()
        j3.close()

    so = os.environ.get('SO', '')
    sel = [c for c in casos if so in c.__name__]
    ok = 0
    for c in sel:
        try:
            c()
            ok += 1
            print(f'OK    photobooth: {c.__name__.replace("_", " ")}')
        except Exception as e:
            print(f'FALHA photobooth: {c.__name__.replace("_", " ")}\n        → {e}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
    print(f'== Photo Booth: {ok}/{len(sel)} OK')
    shutil.rmtree(BASE, ignore_errors=True)
    return 0 if ok == len(sel) else 1


if __name__ == '__main__':
    sys.exit(main())
