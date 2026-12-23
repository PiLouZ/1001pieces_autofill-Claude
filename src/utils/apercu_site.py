"""
Aperçu d'une description « comme sur le site » (1001pieces.com)

Le HTML des fiches porte les classes du site (class_perso1 à 6, alert alert-info…) :
la feuille ci-dessous, relevée sur une fiche en ligne, les met en forme dans les
aperçus (fiche PrestaShop, aperçu d'export, onglet Fiche de la configuration).
Modifiable dans la configuration des exports (« css_apercu », vide = cette feuille).

À L'ÉCRAN SEULEMENT : le HTML envoyé, copié ou exporté n'est jamais modifié.

QTextBrowser ne connaît qu'une partie du CSS : pas de coins arrondis, pas de
padding hors des cellules de tableau, le fond et les marges d'un <div> ne couvrent pas
les blocs qu'il contient. Les encadrés (<div class="alert …">) et la liste des appareils
(class_perso5) deviennent donc des tableaux d'une cellule.
"""

import re

CSS_SITE_PAR_DEFAUT = """\
body { font-family: Roboto, 'Helvetica Neue', Arial; font-size: 16px; color: #1b1b1b; }
a { color: #4bbfae; text-decoration: none; }
h2 { font-family: 'PT Sans', Arial; font-size: 22px; font-weight: 700; color: #02152b; margin: 0px 0px 15px 0px; }
h3 { font-family: 'PT Sans', Arial; font-size: 20px; font-weight: 700; color: #02152b; margin: 0px 0px 15px 0px; }

/* Titre, « Compatible avec », code produit */
.class_perso1 { color: #4bbfae; text-transform: uppercase; }
.class_perso2 { font-size: 18px; color: #09376d; }
.class_perso2 a { color: #09376d; }
.class_perso3 { font-weight: 700; color: #474747; }
/* « Appareils compatibles », liste des appareils */
.class_perso4 { text-decoration: underline; margin-left: 16px; }
.class_perso5 { color: #666666; padding: 0px 16px; }
/* Mentions : photos non contractuelles, références remplacées */
.class_perso6 { font-size: 14px; font-style: italic; color: #777777; }
.pl-3 { margin-left: 16px; }

/* Encadrés */
.alert { padding: 12px 20px; }
.alert-info { background-color: #dbe5f5; color: #26416b; border: 1px solid #ccdbf1; }
.alert-warning { background-color: #f8ebcc; color: #735000; border: 1px solid #f5e2b8; }
.alert-danger { background-color: #f8d7da; color: #721c24; border: 1px solid #f5c6cb; }
.alert-success { background-color: #d4edda; color: #155724; border: 1px solid #c3e6cb; }
.alert-info h3 { color: #26416b; }
.alert-warning h3 { color: #735000; }
.alert-danger h3 { color: #721c24; }
.alert-success h3 { color: #155724; }
.text-danger { color: #dc3545; }
"""

# Blocs dont le fond ou les marges doivent couvrir tout le contenu
_CLASSES_EN_TABLEAU = {'alert', 'class_perso5'}

_DIV = re.compile(r'<div\b([^>]*)>|</div\s*>', re.IGNORECASE)
_CLASSES = re.compile(r'''\bclass\s*=\s*(?:"([^"]*)"|'([^']*)')''', re.IGNORECASE)


def css_personnalise(css) -> str:
    """Valeur à enregistrer : '' pour la feuille par défaut (elle suivra ses mises à jour)."""
    css = css.strip() if isinstance(css, str) else ''
    return '' if css == CSS_SITE_PAR_DEFAUT.strip() else css


def _a_convertir(attributs: str) -> bool:
    m = _CLASSES.search(attributs)
    return bool(m) and not _CLASSES_EN_TABLEAU.isdisjoint((m.group(1) or m.group(2) or '').split())


def blocs_en_tableaux(html: str) -> str:
    """Chaque encadré ou liste d'appareils refermé devient un tableau d'une cellule, avec les
    mêmes attributs. Un <div> jamais refermé (retouche en cours) reste tel quel."""
    pile, remplacements = [], []
    for m in _DIV.finditer(html):
        if m.group(1) is not None:
            pile.append(m)
        elif pile:
            ouverture = pile.pop()
            if _a_convertir(ouverture.group(1)):
                remplacements.append((ouverture.span(), '<table width="100%" cellspacing="0"><tr>'
                                                        f'<td{ouverture.group(1)}>'))
                remplacements.append((m.span(), '</td></tr></table>'))
    morceaux, position = [], 0
    for (debut, fin), texte in sorted(remplacements):
        morceaux += [html[position:debut], texte]
        position = fin
    return ''.join(morceaux) + html[position:]


def afficher_comme_site(navigateur, html: str, css: str = '') -> None:
    """Affiche `html` dans un QTextBrowser avec la feuille `css` ('' = celle par défaut)."""
    # Avant setHtml : Qt n'applique la feuille qu'aux textes chargés ensuite
    navigateur.document().setDefaultStyleSheet(css or CSS_SITE_PAR_DEFAUT)
    navigateur.setHtml(f"<html><body>{blocs_en_tableaux(html)}</body></html>")
