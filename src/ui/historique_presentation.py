"""
Présentation des entrées de l'historique : titre court, puis lignes « étiquette | valeur ».

Modèle commun (demande du 2026-12-15), celui de la carte PrestaShop : étiquette grise à
gauche, valeurs alignées à droite, plusieurs lignes par bloc si besoin, sans « ==> » ni
crochets ni guillemets.

Tout se passe à l'affichage : le texte enregistré garde sa forme. Il est relu ailleurs
(regroupement des modifications, log_viewer.py, history_view_dialog.py) et les entrées des
sessions précédentes en profitent aussi. Une forme non reconnue reste telle quelle.

presenter(entry) → (titre, lignes) ; une ligne est soit le texte d'origine (rendu comme
avant : alertes « [!] » surlignées, sous-éléments « - »…), soit (étiquette, valeur HTML
déjà échappée). Deux lignes de suite de même étiquette n'en montrent qu'une.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from src.utils.pluriel import accorder, forme

Ligne = Any          # str (ligne d'origine) ou Tuple[str, str] (étiquette, valeur HTML)

# Étiquette plus longue : la ligne reste telle quelle (la colonne ne s'élargit pas)
LONGUEUR_ETIQUETTE_MAX = 14
_APPAREILS_AFFICHES = 8


def echapper(texte: str) -> str:
    return texte.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _sans_guillemets(texte: str) -> str:
    """« Pièce 'S136AA2564FS' » → « Pièce S136AA2564FS » (références sans espace seulement)."""
    return re.sub(r"'([^'\s]+)'", r"\1", texte)


# --- Modifications d'appareil -----------------------------------------------------------
_RE_EDIT_SIMPLE = re.compile(r"^\[(.+?)\]\s+'(.*)'\s*→\s*'(.*)'$")
_RE_EDIT_MULTI = re.compile(r"^\[(.+)\]$")
_RE_CHANGEMENT = re.compile(r"^==>\s*(.+?)\s*:\s*'(.*)'\s*→\s*'(.*)'$")


def _changement(avant: str, apres: str) -> str:
    """Texte d'un changement de valeur : la nouvelle seule si le champ était vide."""
    if not avant:
        return apres
    if not apres:
        return f"vidé (était {avant})"
    return f"{avant} → {apres}"


# --- Relations ----------------------------------------------------------------------------
_RE_PAIRE = re.compile(r"^==>\s*'([^']*)'\s*→\s*(?:'([^']*)'|(\(.*\)))$")
_RE_LIBELLE = re.compile(r"^==>\s*(\d+)\s+(\S+(?:\s\S+)?)\s+→\s+«\s*(.+?)\s*»\s*(?:\((.*)\))?$")

# --- Imports (voir aussi src/ui/main_refactored.py, _log_import_summary) -------------------
_RE_COMPTEUR = re.compile(r"^==>\s*(.+?)\s*:\s*(\d+)\s*$")
_RE_FICHIER = re.compile(r"^Fichier\s+(.+?)\s*:\s*(\d+)\s+lignes? extraites?\s*$")
_BLOCS_IMPORT = {"Appareils :": "Appareils", "Associations de pièce :": "Associations",
                 "Liaisons entre pièces :": "Liaisons"}
_FORMES_COMPTEURS = {
    "Créés": ("créé", "créés"),
    "Déjà en base": ("déjà en base", "déjà en base"),
    "À compléter": ("à compléter", "à compléter"),
    "Doublons traités": ("doublon traité", "doublons traités"),
    "Nouvelles": ("nouvelle", "nouvelles"),
    "Déjà associées": ("déjà associée", "déjà associées"),
    "Successions enregistrées": ("succession", "successions"),
    "Équivalences enregistrées": ("équivalence", "équivalences"),
    "Pièces marquées obsolètes": ("pièce marquée obsolète", "pièces marquées obsolètes"),
}

# --- Exports, suppressions, EveryParts ------------------------------------------------------
_RE_EXPORT_FICHIER = re.compile(r"^==>\s*(\S+)\s+\((\d+)\s+lignes?\)$")
_RE_PRESSE_PAPIER = re.compile(r"^==>\s*(\d+)\s+(\S+)\s+export\w*\s+dans le presse-papier\s*(?:\[(.+)\])?$")
_RE_DOUBLON = re.compile(r"^Doublon\s+«\s*(.+?)\s*»\s+fusionné dans\s+«\s*(.+?)\s*»\s*(?:\(id\s+(\d+)\))?$")
_RE_SUPPRESSION_PIECE = re.compile(r"^Suppression de la pièce\s+'([^']+)'\s*\((.+)\)$")
_RE_BILAN_FINAL = re.compile(r"^(.+?)\s*\((\d[^()]*)\)$")
_RE_ETIQUETTE = re.compile(r"^==>\s*([^:'→«]+?)\s*:\s*(.+)$")
_RE_VALEUR_CHANGEE = re.compile(r"^'(.*)'\s*→\s*'(.*)'$")
_PREFIXE_SOURCE = "(source :"


def _compteurs_html(compteurs: List[Tuple[str, int]]) -> str:
    """« 434 déjà en base · 0 créé · … » : non nuls d'abord, zéros en gris."""
    morceaux = []
    for nom, n in compteurs:
        sing, plur = _FORMES_COMPTEURS.get(nom, (nom[:1].lower() + nom[1:],) * 2)
        morceaux.append((n, echapper(f"{n} {plur if n > 1 else sing}")))
    pleins = [t for n, t in morceaux if n]
    zeros = [t for n, t in morceaux if not n]
    html = ' · '.join(pleins)
    if zeros:
        html += (' · ' if pleins else '') + f'<span class="zero">{" · ".join(zeros)}</span>'
    return html


def regrouper_import(details: List[str]) -> List[Ligne]:
    """Fichiers et blocs de compteurs d'un import en lignes étiquetées ; le reste tel quel."""
    sortie: List[Any] = []
    fichiers: List[Tuple[str, int]] = []
    i = 0
    while i < len(details):
        ligne = details[i]
        m = _RE_FICHIER.match(ligne)
        if m:
            fichiers.append((m.group(1), int(m.group(2))))
            sortie.append(['Fichier', f"{echapper(m.group(1))} : {accorder(int(m.group(2)), 'ligne extraite')}"])
            i += 1
            continue
        m = _RE_COMPTEUR.match(ligne)
        if m and m.group(1) == 'Lignes traitées' and fichiers:
            n = int(m.group(2))
            if len(fichiers) == 1 and sortie and isinstance(sortie[-1], list):
                sortie[-1][1] += f", {n} {forme(n, 'traitée')}"
            else:
                sortie.append(['Fichier', echapper(f"{accorder(n, 'ligne traitée')} en tout")])
            i += 1
            continue
        if ligne in _BLOCS_IMPORT:
            compteurs = []
            j = i + 1
            while j < len(details) and (c := _RE_COMPTEUR.match(details[j])):
                compteurs.append((c.group(1), int(c.group(2))))
                j += 1
            if compteurs:
                sortie.append([_BLOCS_IMPORT[ligne], _compteurs_html(compteurs)])
                i = j
                continue
        sortie.append(ligne)
        i += 1
    return [tuple(x) if isinstance(x, list) else x for x in sortie]


def _lignes_generiques(lignes: List[Ligne]) -> List[Ligne]:
    """Pour toute entrée : « (source : …) » → Source ; « ==> Étiquette : valeur » courte →
    ligne étiquetée. Les lignes d'un bloc d'alerte (« [!] » et ses « ==> ») et les
    sous-éléments « - » restent telles quelles."""
    sortie: List[Ligne] = []
    en_alerte = False
    # « ==> » sans étiquette courte : colonne des valeurs, sans étiquette
    for ligne in lignes:
        if not isinstance(ligne, str):
            en_alerte = False
            sortie.append(ligne)
            continue
        debut = ligne.lstrip()
        if debut.startswith('[!]'):
            en_alerte = True
        elif not debut.startswith('==>') and not debut.startswith('- '):
            en_alerte = False
        if en_alerte or debut.startswith('- '):
            sortie.append(ligne)
            continue
        if debut.startswith(_PREFIXE_SOURCE) and debut.endswith(')'):
            sortie.append(('Source', echapper(debut[len(_PREFIXE_SOURCE):-1].strip())))
            continue
        m = _RE_ETIQUETTE.match(debut)
        if m and len(m.group(1)) <= LONGUEUR_ETIQUETTE_MAX:
            etiquette, valeur = m.group(1), m.group(2)
            if (c := _RE_VALEUR_CHANGEE.match(valeur)):
                valeur = _changement(c.group(1), c.group(2))      # « 'a' → 'b' » sans guillemets
            sortie.append((etiquette[:1].upper() + etiquette[1:], echapper(valeur)))
            continue
        if debut.startswith('==>'):
            # Étiquette trop longue ou absente : le texte passe dans la colonne des valeurs
            sortie.append(('', echapper(debut[3:].strip())))
            continue
        sortie.append(ligne)
    return sortie


def _ligne_appareils(entry: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    appareils = entry.get('devices') or []
    if not appareils:
        return None
    refs = ', '.join(appareils[:_APPAREILS_AFFICHES])
    if len(appareils) > _APPAREILS_AFFICHES:
        refs += f', … (+{len(appareils) - _APPAREILS_AFFICHES})'
    return (forme(len(appareils), 'Appareil'), echapper(refs))


def _relations(titre: str, details: List[str]) -> Optional[List[Ligne]]:
    """Succession, Équivalence, Réf. associée : « ==> 'a' → 'b' » ; Libellé harmonisé."""
    paires = [m for d in details if (m := _RE_PAIRE.match(d))]
    if paires and len(paires) == len(details):
        cibles = {m.group(2) for m in paires}
        if titre == 'Succession' and len(cibles) == 1 and None not in cibles:
            anciennes = [m.group(1) for m in paires]
            liste = ', '.join(anciennes[:_APPAREILS_AFFICHES])
            if len(anciennes) > _APPAREILS_AFFICHES:
                liste += f', … (+{len(anciennes) - _APPAREILS_AFFICHES})'
            return [('Nouvelle réf.', echapper(cibles.pop())),
                    (forme(len(anciennes), 'Ancienne'), echapper(liste))]
        return [('Réf.', echapper(f"{m.group(1)} → {m.group(2) if m.group(2) is not None else m.group(3)}"))
                for m in paires]
    if titre == 'Libellé' and len(details) == 1 and (m := _RE_LIBELLE.match(details[0])):
        lignes = [('Libellé', echapper(f"« {m.group(3)} »")),
                  (forme(int(m.group(1)), m.group(2).split()[0].capitalize()),
                   echapper(m.group(1) + (f" : {m.group(4)}" if m.group(4) else '')))]
        return lignes
    return None


def presenter(entry: Dict[str, Any]) -> Tuple[str, List[Ligne]]:
    """(titre, lignes) d'une entrée pour l'affichage."""
    type_action = entry.get('action_type')
    titre = entry.get('title', '')
    details = list(entry.get('details') or [])

    # Carte PrestaShop : déjà étiquetée à la source (« étiquette⇥valeur »)
    if type_action == 'prestashop':
        return titre, details

    appareils = _ligne_appareils(entry)
    lignes: List[Ligne] = []

    if type_action == 'import':
        titre = titre.rstrip(' :')
        lignes = regrouper_import(details)
    elif (m := _RE_EDIT_SIMPLE.match(titre)):
        champ, avant, apres = m.groups()
        titre = f"{champ} : {_changement(avant, apres)}"
        lignes = details
    elif (m := _RE_EDIT_MULTI.match(titre)) and any(_RE_CHANGEMENT.match(d) for d in details):
        titre = m.group(1)
        for d in details:
            c = _RE_CHANGEMENT.match(d)
            lignes.append((c.group(1), echapper(_changement(c.group(2), c.group(3)))) if c else d)
    else:
        titre = titre.rstrip()
        if titre.endswith(':'):
            titre = titre[:-1].rstrip()
        relations = _relations(titre, details)
        if relations is not None:
            lignes = relations
        elif (m := _RE_DOUBLON.match(titre)):
            titre = "Doublon fusionné"
            garde = echapper(m.group(2)) + (f' <span class="zero">(id {m.group(3)})</span>' if m.group(3) else '')
            lignes = [('Supprimé', echapper(m.group(1))), ('Gardé', garde)] + details
        elif (m := _RE_SUPPRESSION_PIECE.match(titre)):
            titre = f"Pièce {m.group(1)} supprimée"
            lignes = [('Bilan', echapper(m.group(2)))] + details
        elif titre.startswith('EveryParts : ') and ' · ' in titre:
            morceaux = titre[len('EveryParts : '):].split(' · ')
            titre = "EveryParts"
            lignes = [('Bilan', echapper(morceau)) for morceau in morceaux] + details
        else:
            titre = _sans_guillemets(titre).replace(' avec succès', '')
            if titre.startswith('SEO: '):
                titre = titre[len('SEO: '):]
            if (m := _RE_BILAN_FINAL.match(titre)) and not titre.startswith('Pièce '):
                titre = m.group(1)
                lignes.append(('Bilan', echapper(m.group(2))))
            for d in details:
                if (e := _RE_EXPORT_FICHIER.match(d)):
                    n = int(e.group(2))
                    lignes.append(('Fichier', echapper(f"{e.group(1)} · {accorder(n, 'ligne')}")))
                elif (e := _RE_PRESSE_PAPIER.match(d)):
                    n = int(e.group(1))
                    texte = f"{n} {forme(n, e.group(2).rstrip('s'))}" + (f" · {e.group(3)}" if e.group(3) else '')
                    lignes.append(('Presse-papier', echapper(texte)))
                else:
                    lignes.append(d)

    lignes = _lignes_generiques(lignes)
    if appareils is not None:
        # Appareils après les changements, avant la provenance
        rang = next((i for i, l in enumerate(lignes) if isinstance(l, tuple) and l[0] == 'Source'),
                    len(lignes))
        lignes.insert(rang, appareils)
    return titre, lignes


def type_affiche(entry: Dict[str, Any]) -> str:
    """Type d'action pour le badge. Les métas SEO enregistrées avant le 2026-12-15 portent
    « Annul. » à tort (« redo » trouvé dans « Redonnez vie… ») : elles reprennent « Système »."""
    type_action = entry.get('action_type', 'system')
    if type_action == 'undo' and entry.get('title', '').startswith('SEO'):
        return 'system'
    return type_action
