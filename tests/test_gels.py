# -*- coding: utf-8 -*-
"""Premier lancement : la liste des polices de matplotlib ne fige pas la fenêtre.

Gel relevé en 1.5.5 sur macOS (14 s) : un onglet à graphiques importait
matplotlib dans le fil graphique, et matplotlib attendait `system_profiler`.
Ici, l'appel équivalent sous Linux (`fc-list`) est ralenti, dans un processus
neuf et sans cache de polices, comme au premier lancement.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip('PyQt6')
pytest.importorskip('matplotlib')

RACINE = Path(__file__).resolve().parent.parent


def _lancer(code, tmp_path):
    env = {**os.environ, 'HOME': str(tmp_path), 'APPDATA': str(tmp_path),
           'MPLCONFIGDIR': str(tmp_path / 'mpl'), 'QT_QPA_PLATFORM': 'offscreen',
           'PYTHONPATH': str(RACINE)}
    r = subprocess.run([sys.executable, '-c', textwrap.dedent(code)], cwd=str(RACINE),
                       capture_output=True, text=True, timeout=180, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='ralentit fc-list')
@pytest.mark.parametrize('dernier', ['', 'sky_chart_tab', 'analytics_tab'])
def test_polices_lentes_sans_gel(tmp_path, dernier):
    sortie = _lancer(f"""
        import subprocess, sys, time, os
        LENTEUR = 6.0
        vrai, appels = subprocess.check_output, []
        def lent(cmd, *a, **k):
            if 'fc-list' in str(cmd[0]) and not appels:
                appels.append(1)
                time.sleep(LENTEUR)
            return vrai(cmd, *a, **k)
        subprocess.check_output = lent
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        app = QApplication([])
        from core.config import get_config
        get_config().set('ui.last_tab', {dernier!r})
        from gui.main_window import AstroManagerWindow
        trous, t = [], [time.monotonic()]
        def battre():
            n = time.monotonic(); trous.append(n - t[0]); t[0] = n
        win = AstroManagerWindow()
        win.show()
        battre()
        m = QTimer(); m.timeout.connect(battre); m.start(10)
        fin = time.monotonic() + 90
        while win._lazy_tabs and time.monotonic() < fin:
            app.processEvents(); time.sleep(0.002)
        battre()
        assert appels, 'la recherche des polices n a pas eu lieu'
        assert not win._lazy_tabs, list(win._lazy_tabs)
        if {dernier!r}:
            assert win._current_tab_attr() == {dernier!r}
            assert win._current_tab() is not None
        assert max(trous) < LENTEUR / 2, max(trous)
        print('PLUS LONG TROU', max(trous), flush=True)
        os._exit(0)
    """, tmp_path)
    assert 'PLUS LONG TROU' in sortie


def test_liste_des_onglets_a_graphiques(tmp_path):
    """Tout onglet qui charge matplotlib à sa construction est déclaré."""
    sortie = _lancer("""
        import os, sys
        from PyQt6.QtWidgets import QApplication
        app = QApplication([])
        import gui.main_window as mw
        mw._warm_up_matplotlib = lambda: None
        win = mw.AstroManagerWindow()
        for attr in list(win._lazy_tabs):
            if attr not in mw._MATPLOTLIB_TABS:
                win._build_tab(attr)
                assert 'matplotlib.font_manager' not in sys.modules, attr
        assert set(win._lazy_tabs) <= mw._MATPLOTLIB_TABS
        print('COMPLET', flush=True)
        os._exit(0)
    """, tmp_path)
    assert 'COMPLET' in sortie
