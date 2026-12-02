"""Différences mot à mot de la fenêtre d'envoi vers PrestaShop (src/utils/diff_mots.py)."""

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
