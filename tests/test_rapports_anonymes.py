"""Incident reports carry a random installation identifier, never the computer's name."""
import json
import platform
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import reporting  # noqa: E402


def test_kit_en_mode_installation():
    assert json.loads((RACINE / 'kit.json').read_text(encoding='utf-8'))['rapports']['poste'] == 'installation'


def _prepare(tmp_path, monkeypatch):
    monkeypatch.setattr(platform, 'node', lambda: 'NOM-DU-POSTE')
    monkeypatch.setattr(reporting, '_dossier', tmp_path)
    monkeypatch.setattr(reporting, '_reglages_path', tmp_path.parent / 'reglages_essai.json')
    monkeypatch.setattr(reporting, '_reglages', {'envoi_autorise': True})


def test_rapport_neuf_sans_nom_de_machine(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    machine = reporting._machine()
    assert machine['poste'].startswith('install-') and 'NOM-DU-POSTE' not in json.dumps(machine)


def test_vieux_rapport_nettoye_avant_envoi(tmp_path, monkeypatch):
    _prepare(tmp_path, monkeypatch)
    (tmp_path / 'a.json').write_text(json.dumps(
        {'poste': 'NOM-DU-POSTE', 'genre': 'gel', 'texte': 'sur NOM-DU-POSTE'}), encoding='utf-8')
    recus = []
    monkeypatch.setattr(reporting, '_poster', lambda charge: recus.append(charge.decode('utf-8')) or True)
    assert reporting.vider_file() == 1
    assert 'NOM-DU-POSTE' not in recus[0] and json.loads(recus[0])['poste'].startswith('install-')
