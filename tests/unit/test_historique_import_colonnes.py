"""
Tests : entrée d'import sur deux colonnes, comme la carte PrestaShop (demande du 2026-12-15)

Le texte enregistré ne change pas (relu par log_viewer.py et history_view_dialog.py) :
seul l'affichage regroupe Fichier / Appareils / Associations, non nuls d'abord, zéros en gris.
"""

from src.ui.user_interaction_service import UserInteractionService, _regrouper_import


class _Fenetre:
    pass


IMPORT_PDF = """Import 41026940.pdf:
Fichier PDF : 434 lignes extraites
     ==> Lignes traitées : 434

Appareils :
     ==> Créés : 0
     ==> Déjà en base : 434
     ==> À compléter : 0
     ==> Doublons traités : 0
Associations de pièce :
     ==> Nouvelles : 434
     ==> Déjà associées : 0"""


def _html(message):
    service = UserInteractionService(_Fenetre())
    service.add_to_history(message)
    return service._build_history_html()


def _lignes(message):
    service = UserInteractionService(_Fenetre())
    service.add_to_history(message)
    return _regrouper_import(service._history_entries[0]['details'])


def test_blocs_regroupes_non_nuls_d_abord():
    assert _lignes(IMPORT_PDF) == [
        ('Fichier', 'PDF : 434 lignes extraites, 434 traitées'),
        ('Appareils', '434 déjà en base · <span class="zero">0 créé · 0 à compléter · '
                      '0 doublon traité</span>'),
        ('Associations', '434 nouvelles · <span class="zero">0 déjà associée</span>'),
    ]


def test_import_agora_tous_les_compteurs():
    texte = IMPORT_PDF.replace("41026940.pdf", "Agora 93X5373").replace("PDF : 434", "CSV : 55") \
        .replace("Lignes traitées : 434", "Lignes traitées : 55").replace("Créés : 0", "Créés : 48") \
        .replace("Déjà en base : 434", "Déjà en base : 7").replace("Nouvelles : 434", "Nouvelles : 55")
    assert _lignes(texte)[1] == ('Appareils', '48 créés · 7 déjà en base · '
                                              '<span class="zero">0 à compléter · 0 doublon traité</span>')


def test_carte_affichee_en_colonnes():
    html = _html(IMPORT_PDF)
    assert "Import 41026940.pdf</span>" in html or "Import 41026940.pdf<" in html     # sans « : »
    assert "Appareils :" not in html and "==&gt; Créés" not in html
    for etiquette in ("Fichier", "Appareils", "Associations"):
        assert f'<span class="etiquette">{etiquette}</span>' in html
    assert '.zero' in html


def test_multi_fichiers_et_alerte_conservees():
    texte = """Import Multi-fichiers (2 fichiers):
Fichier PDF 805101.pdf : 357 lignes extraites
Fichier PDF 805101_inverse.pdf : 1 ligne extraite
     ==> Lignes traitées : 358
     [!] Pages vides dans 805101.pdf
     ==> de AB12 à AB40

Appareils :
     ==> Créés : 1
     ==> Déjà en base : 357
     ==> À compléter : 0
     ==> Doublons traités : 0
Associations de pièce :
     ==> Nouvelles : 1
     ==> Déjà associées : 357"""
    lignes = _lignes(texte)
    assert lignes[:3] == [('Fichier', 'PDF 805101.pdf : 357 lignes extraites'),
                          ('Fichier', 'PDF 805101_inverse.pdf : 1 ligne extraite'),
                          ('Fichier', '358 lignes traitées en tout')]
    assert lignes[3:5] == ["[!] Pages vides dans 805101.pdf", "==> de AB12 à AB40"]
    html = _html(texte)
    assert html.count('<span class="etiquette">Fichier</span>') == 1       # étiquette une fois
    alerte = next(l for l in html.splitlines() if "Pages vides" in l)
    assert "font-weight:bold" in alerte                                     # alerte jaune intacte


def test_forme_inattendue_reste_telle_quelle():
    texte = "Import x.csv:\nFichier CSV : 3 lignes extraites\nAppareils :\n     ==> Créés : beaucoup"
    lignes = _lignes(texte)
    assert lignes[0] == ('Fichier', 'CSV : 3 lignes extraites')
    assert lignes[1:] == ["Appareils :", "==> Créés : beaucoup"]


def test_autres_entrees_intactes():
    html = _html("Export CSV : 12 lignes\n==> fichier.csv")
    assert 'class="etiquette"' not in html
