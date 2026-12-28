"""Recherche de mise à jour en échec : « impossible de vérifier » si l'utilisateur l'a demandée, silence sinon ;
jamais « à jour »."""
import os
import sys
import time
import urllib.error
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import updater  # noqa: E402

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6 import QtCore, QtGui, QtWidgets  # noqa: E402


@pytest.fixture(scope="module")
def appli():
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def boites(appli, monkeypatch):
    """Les boîtes affichées (texte, détail) ; « ouvrir la page » est cliqué."""
    vues, pages = [], []

    def executer(boite):
        vues.append((boite.text(), boite.detailedText()))
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", executer)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda boite: next(
        b for b in boite.buttons() if boite.buttonRole(b) == QtWidgets.QMessageBox.ButtonRole.AcceptRole))
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: vues.append((str(a[2]), "information")))
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: pages.append(url.toString()))
    return vues, pages


@pytest.fixture
def github_en_panne(monkeypatch):
    def panne(url):
        raise urllib.error.URLError("certificate has expired")

    monkeypatch.setattr(updater, "_open", panne)
    monkeypatch.setattr(updater, "is_packaged", lambda: True)


def _hote():
    """Les vraies méthodes de mise à jour, sur une fenêtre vide (sans construire toute l'application)."""
    from gui.main_window import AstroManagerWindow

    class Hote(QtWidgets.QMainWindow):
        _update_result_signal = QtCore.pyqtSignal(object, bool)
        _check_for_updates = AstroManagerWindow._check_for_updates
        _on_update_result = AstroManagerWindow._on_update_result
        _maj_non_verifiee = AstroManagerWindow._maj_non_verifiee
        _tr = AstroManagerWindow._tr

    hote = Hote()
    hote.lang, hote.status_bar = "fr", hote.statusBar()
    hote._update_result_signal.connect(hote._on_update_result)
    return hote


def _chercher(hote, manuel):
    hote._check_for_updates(silent=not manuel)


def _attendre(fini, delai=10.0):
    fin = time.monotonic() + delai
    while not fini() and time.monotonic() < fin:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)


def test_recherche_manuelle_en_echec(boites, github_en_panne):
    vues, pages = boites
    hote = _hote()
    _chercher(hote, True)
    _attendre(lambda: vues)
    assert len(vues) == 1 and "expired" in vues[0][1]
    assert vues[0][0].startswith(("Impossible de vérifier", "Could not check"))
    assert pages == [f"https://github.com/{updater.REPO}/releases/latest"]


def test_recherche_automatique_en_echec_silencieuse(boites, github_en_panne):
    vues, pages = boites
    hote = _hote()
    _chercher(hote, False)
    _attendre(lambda: False, 0.5)
    assert updater.DERNIERE_ERREUR and not vues and not pages
