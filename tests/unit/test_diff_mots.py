"""Différences mot à mot de la fenêtre d'envoi vers PrestaShop (src/utils/diff_mots.py)."""

import re
import time

from src.utils.diff_mots import cote_a_cote, en_ligne, jetons

A, R = "AJ", "RE"          # styles factices : on repère les mots marqués


def test_jetons():
    assert jetons("<p>Joint  hublot</p>") == ['<p>', 'Joint', '  ', 'hublot', '</p>']
    assert jetons('') == []


def test_en_ligne_ajout_seul():
    h = en_ligne("Joint de hublot", "Joint de hublot AWO/D 7012", A, R)
    assert h == 'Joint de hublot <span style="AJ">AWO/D</span> <span style="AJ">7012</span>'


def test_en_ligne_remplacement():
    h = en_ligne("0,8 kg", "0,65 kg", A, R)
    assert h == '<span style="RE">0,8</span> <span style="AJ">0,65</span> kg'


def test_en_ligne_echappe():
    assert en_ligne("a", "a <b>", A, R) == 'a <span style="AJ">&lt;b&gt;</span>'


def test_identiques():
    assert cote_a_cote("même texte", "même texte", A, R) == ("même texte", "même texte")


def test_cote_a_cote_code_html_echappe_les_balises():
    g, d = cote_a_cote("<p>x</p>", "<p>x</p><ul><li>y</li></ul>", A, R)
    assert g == "&lt;p&gt;x&lt;/p&gt;"
    assert d.startswith("&lt;p&gt;x&lt;/p&gt;") and '<span style="AJ">&lt;ul&gt;</span>' in d


def test_cote_a_cote_rendu_garde_les_balises():
    g, d = cote_a_cote("<p>Compatible avec de nombreux modèles</p>",
                       "<p>Compatible avec les modèles</p><ul><li>EPDM</li></ul>", A, R, rendu_html=True)
    assert g == ('<p>Compatible avec <span style="RE">de</span> <span style="RE">nombreux</span>'
                 ' modèles</p>')
    assert '<ul><li><span style="AJ">EPDM</span></li></ul>' in d
    assert '<span style="AJ">les</span>' in d
    assert '<span style="AJ"><' not in d        # jamais une balise marquée


def test_ponctuation_detachee_des_mots():
    assert jetons("d'origine.") == ["d'origine", "."]
    assert jetons("AWO/D 0,65 kg") == ['AWO/D', ' ', '0,65', ' ', 'kg']
    assert jetons("a < b") == ['a', ' ', '<', ' ', 'b']          # « < » isolé gardé
    g, d = cote_a_cote("Joint d'origine.", "Joint d'origine Whirlpool.", A, R)
    assert g == "Joint d'origine."
    assert d == 'Joint d\'origine <span style="AJ">Whirlpool</span>.'


def test_textes_trop_differents_ancien_puis_nouveau():
    h = en_ligne("Achetez votre joint", "Joint de hublot d'origine pour lave-linge", A, R)
    assert h.startswith('<span style="RE">Achetez</span>') and ' → Joint de hublot' in h


# --- Longues descriptions (liste des appareils compatibles) --------------------------------
# Fiche n° 16917 du site : ~1 700 lignes « <div>modèle - modèle</div> », 14 000 jetons très
# répétitifs ; la comparaison mot à mot directe figeait l'outil un quart d'heure.


def _longue_description(lignes=1700):
    entete = ('<div class="class_perso1">Résistance circulaire pour four</div>\n'
              '<div class="class_perso6">Puissance : 2100 W</div>\n<div>\xa0</div>\n')
    return entete + ''.join(f"<div>3HB{500 + i}XF/01 - 3HB{500 + i}XF</div>\n" for i in range(lignes))


def _sans_marques(texte):
    return re.sub(r'<span style="(?:AJ|RE)">(.*?)</span>', r'\1', texte, flags=re.S)


def _chrono(avant, apres):
    debut = time.perf_counter()
    resultat = cote_a_cote(avant, apres, A, R, rendu_html=True)
    return resultat, time.perf_counter() - debut


def test_longue_description_lignes_retirees_et_mot_change():
    d = _longue_description()
    apres = re.sub(r'(<div>3HB[^\n]*\n){30}', '', d, count=1).replace('Puissance', 'Puissance max')
    (g, dr), duree = _chrono(d, apres)
    assert duree < 2
    assert dr.count('"AJ"') == 1 and '<span style="AJ">max</span>' in dr
    assert g.count('"RE"') == 30 * 5                 # 30 lignes de 5 mots/signes barrées
    assert (_sans_marques(g), _sans_marques(dr)) == (d, apres)


def test_longue_description_balisage_change_partout():
    d = _longue_description()
    apres = d.replace('<div>', '<li>').replace('</div>', '</li>')
    (g, dr), duree = _chrono(d, apres)
    assert duree < 2
    assert '"AJ"' not in dr and '"RE"' not in g      # aucun mot changé : rien de marqué


def test_longue_description_sur_une_seule_ligne():
    d = _longue_description().replace('\n', '')
    apres = d.replace('Puissance', 'Puissance max')
    (g, dr), duree = _chrono(d, apres)
    assert duree < 2
    assert '"RE"' not in g and dr.count('"AJ"') == 1


def test_longue_description_sans_rapport_reste_rapide():
    d = _longue_description()
    (g, dr), duree = _chrono(d, d[::-1])
    assert duree < 2
    assert (_sans_marques(g), _sans_marques(dr)) == (d, d[::-1])
