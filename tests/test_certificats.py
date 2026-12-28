"""Certificats : un magasin système vieilli ne doit plus bloquer les mises à jour, ni faire dire « à jour » à tort.

Fichier commun du kit, identique dans tous les projets : le fichier de racines est celui de kit.json « racines_tls ».
"""
import datetime
import io
import json
import ssl
import sys
import urllib.error
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import reporting  # noqa: E402
import updater  # noqa: E402

KIT = json.loads((RACINE / "kit.json").read_text(encoding="utf-8"))
PEM = (RACINE / KIT["racines_tls"]).read_text(encoding="utf-8")


def _racines(n: int) -> list:
    fin = "-----END CERTIFICATE-----"
    return [ssl.PEM_cert_to_DER_cert("-----BEGIN" + b.split("-----BEGIN", 1)[1] + fin) for b in PEM.split(fin)[:n] if "-----BEGIN" in b]


def test_racines_livrees():
    """Dans « assets » : c'est ce que copient build_package.py, build_unix.py et l'archive de mise à jour."""
    assert KIT["racines_tls"] in KIT["assets"]
    ctx = reporting.contexte_tls_secours()
    noms = json.dumps(ctx.get_ca_certs())
    assert "ISRG Root X1" in noms and "ISRG Root X2" in noms
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_racines_livrees_que_des_certificats():
    """Des certificats publics seulement : jamais une clé privée dans ce fichier."""
    blocs = [ligne for ligne in PEM.splitlines() if ligne.startswith("-----BEGIN")]
    assert len(blocs) > 80 and set(blocs) == {"-----BEGIN CERTIFICATE-----"}
    assert "PRIVATE" not in PEM


def test_racines_livrees_pas_bientot_perimees():
    ctx = ssl.create_default_context(cadata=b"".join(_racines(500)))
    dans_un_an = (datetime.datetime.now() + datetime.timedelta(days=365)).timestamp()
    bonnes = [c for c in ctx.get_ca_certs() if ssl.cert_time_to_seconds(c["notAfter"]) > dans_un_an]
    assert len(bonnes) > 80


class _Magasin:
    """Contexte dont le premier certificat se dit périmé, comme le magasin d'un Windows vieilli."""

    def __init__(self, der: list, perimes: int):
        self.der, self.perimes = der, perimes

    def get_ca_certs(self, binary_form: bool = False):
        if binary_form:
            return self.der
        return [{"notAfter": "Sep 15 16:00:00 2025 GMT" if i < self.perimes else "Sep 15 16:00:00 2099 GMT"}
                for i in range(len(self.der))]


def test_certificats_perimes_ecartes_verification_gardee():
    der = _racines(3)
    propre = reporting._sans_perimes(_Magasin(der, 1))
    assert propre.get_ca_certs(binary_form=True) == der[1:]
    assert propre.verify_mode == ssl.CERT_REQUIRED and propre.check_hostname


@pytest.mark.parametrize("perimes", [0, 3])
def test_magasin_sain_ou_tout_perime_laisse_tel_quel(perimes):
    m = _Magasin(_racines(3), perimes)
    assert reporting._sans_perimes(m) is m


def test_secours_apres_certificat_refuse(monkeypatch):
    vus = []

    def urlopen(requete, timeout=None, context=None):
        vus.append(context)
        if len(vus) == 1:
            raise urllib.error.URLError(ssl.SSLCertVerificationError("certificate has expired"))
        return "réponse"

    monkeypatch.setattr(reporting.urllib.request, "urlopen", urlopen)
    assert reporting.ouvrir_url("https://exemple.invalid") == "réponse"
    assert len(vus) == 2 and all(c.verify_mode == ssl.CERT_REQUIRED and c.check_hostname for c in vus)


def test_echec_de_verification_n_est_pas_a_jour(monkeypatch):
    def panne(url):
        raise urllib.error.URLError("certificate has expired")

    monkeypatch.setattr(updater, "_open", panne)
    assert updater.check("0.0.1") is None and "expired" in updater.DERNIERE_ERREUR
    assert updater.check("") is None and updater.DERNIERE_ERREUR


def test_updater_passe_par_la_cascade(monkeypatch):
    """La recherche de mise à jour emprunte reporting.ouvrir_url, jamais urlopen en direct."""
    vus = []

    class Reponse(io.BytesIO):
        def geturl(self):
            return updater.API_LATEST

    def ouvrir(requete, timeout=None):
        vus.append(requete.full_url)
        return Reponse(b'{"tag_name": "v0.0.1", "assets": []}')

    monkeypatch.setattr(reporting, "ouvrir_url", ouvrir)
    assert updater.check("0.0.1") is None and updater.DERNIERE_ERREUR == ""
    assert vus == [updater.API_LATEST]
