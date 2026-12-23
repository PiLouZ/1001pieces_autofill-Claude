"""
Correspondance entre le texte affiché par Qt et le code HTML dont il vient

Permet de modifier une description dans son aperçu SANS demander son HTML à Qt
(toHtml() réécrirait toutes les balises) : le code reste la source, chaque retouche
est reportée à sa place, le reste ne change pas d'un caractère.

Chaque caractère affiché garde son morceau de code (« & » : « &amp; ») et les balises
qui le précèdent. Le code complet est la mise bout à bout de ces morceaux.

Vocabulaire : un « bloc » est une ligne issue d'une balise (<div>, <p>, <h3>…) ;
un <br> passe à la ligne à l'intérieur d'un bloc.
"""

import html
import re
from typing import List, Optional, Tuple

IMAGE = '\ufffc'
SAUT_LIGNE = '\u2028'               # <br>
_FIN_BLOC = '\u2029'
_COUPURES = {_FIN_BLOC, '\ufdd0', '\ufdd1'}      # fin de bloc, bords de tableau
_BLANCS = ' \t\r\n\f'
_INSECABLE = '\xa0'

_JETON = re.compile(r'<!--.*?-->|<[^>]*>|&#?\w+;|.', re.S)
_BALISE = re.compile(r'<!--.*?-->|<(/?)([A-Za-z][\w:-]*)([^>]*)>', re.S)
_DERNIERE_OUVERTE = re.compile(r'<([A-Za-z][\w:-]*)\b[^<>]*(?<!/)>\s*$')
_PREMIERE_FERMEE = re.compile(r'^\s*</([A-Za-z][\w:-]*)\s*>')
_FUSIONNABLES = re.compile(r'^\s*</(div|p|li)\s*>\s*<\1\b([^<>]*)>\s*$', re.IGNORECASE)
_EN_LIGNE = {'a', 'abbr', 'b', 'em', 'font', 'i', 'small', 'span', 'strong', 'sub', 'sup', 'u'}
_EN_LIGNE_VIDE = re.compile(r'<(' + '|'.join(sorted(_EN_LIGNE)) + r')\b[^<>]*></\1\s*>', re.IGNORECASE)
_VIDES = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
          'source', 'track', 'wbr'}
_TABLEAU = {'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th'}
# Encadrés et liste d'appareils : Entrée y ajoute un <br>, pas un second encadré
_CONTENEUR = re.compile(r'\b(?:alert|class_perso5)\b')


class NonAlignable(ValueError):
    """Le texte affiché ne se retrouve pas dans le code : pas d'édition possible."""


def unites(texte: str) -> List[str]:
    """Caractères comptés comme Qt (UTF-16) : un émoji en vaut deux."""
    res = []
    for c in texte:
        n = ord(c) - 0x10000
        res += [c] if n < 0 else [chr(0xD800 + (n >> 10)), chr(0xDC00 + (n & 0x3FF))]
    return res


def _coder(c: str) -> str:
    return '&nbsp;' if c == _INSECABLE else html.escape(c, quote=False)


class Correspondance:
    """Texte affiché et code HTML, modifiés ensemble. Les positions sont celles de Qt."""

    def __init__(self, source: str, affiche: str):
        self.texte: List[str] = []      # caractères affichés
        self._avant: List[str] = []     # balises (et blancs non affichés) avant chacun
        self._code: List[str] = []      # code de chacun ('' : fin de bloc)
        self._fin = ''                  # balises après le dernier
        self.a_reafficher = False       # la dernière opération a changé des balises
        self._aligner(source, affiche)

    # ─── Construction ────────────────────────────────────────────────────────

    def _aligner(self, source: str, affiche: str) -> None:
        jetons = []                     # (caractère ou None pour une balise, code)
        for m in _JETON.finditer(source):
            code = m.group()
            if len(code) > 1 and code[0] == '<':
                nom = re.match(r'</?([A-Za-z]*)', code).group(1).lower()
                jetons.append(({'br': SAUT_LIGNE, 'img': IMAGE}.get(nom), code))
            else:
                morceaux = unites(html.unescape(code))
                jetons.append((morceaux[0], code))
                jetons += [(c, '') for c in morceaux[1:]]
        j, attente = 0, []
        for c in affiche:
            code = ''
            if c in _COUPURES:
                self._ajouter(c, '', '')         # ses balises vont au caractère suivant
                continue
            while j < len(jetons):
                car, brut = jetons[j]
                if (c == ' ' and car is not None and car in _BLANCS
                        and (not self.texte or self.texte[-1] in _COUPURES)
                        and self._bloc_a_venir(jetons, j)):
                    attente.append(brut)         # blanc du code entre deux blocs, non affiché
                    j += 1
                    continue
                if car == c or (c == ' ' and car is not None and car in _BLANCS):
                    code = brut
                    j += 1
                    if c == ' ':                 # blancs qui se suivent : une seule espace
                        while j < len(jetons) and jetons[j][0] is not None and jetons[j][0] in _BLANCS:
                            code += jetons[j][1]
                            j += 1
                    break
                if car is not None and car not in _BLANCS and car not in (SAUT_LIGNE, IMAGE):
                    if c in (' ', SAUT_LIGNE, IMAGE):
                        break                    # ajouté par Qt, absent du code
                    raise NonAlignable(f"« {c} » attendu, « {car} » dans le code")
                attente.append(brut)
                j += 1
            else:
                if c not in (' ', SAUT_LIGNE, IMAGE):
                    raise NonAlignable(f"« {c} » absent du code")
            self._ajouter(c, ''.join(attente), code)
            attente = []
        if any(car is not None and car not in _BLANCS and car not in (SAUT_LIGNE, IMAGE)
               for car, _ in jetons[j:]):
            raise NonAlignable("texte du code non affiché")
        self._fin = ''.join(attente) + ''.join(brut for _, brut in jetons[j:])
        if self.source() != source:
            raise NonAlignable("code non restitué à l'identique")

    @staticmethod
    def _bloc_a_venir(jetons, j) -> bool:
        """Une balise de bloc sépare-t-elle ce blanc du prochain caractère ?"""
        for k in range(j, len(jetons)):          # sans recopier la liste (fiches de 250 000 caractères)
            car, brut = jetons[k]
            if car is None:
                m = _BALISE.match(brut)
                if m and m.group(2) and m.group(2).lower() not in _EN_LIGNE:
                    return True
            elif car not in _BLANCS:
                return False
        return False

    def _ajouter(self, c, avant, code):
        self.texte.append(c)
        self._avant.append(avant)
        self._code.append(code)

    # ─── Lecture ─────────────────────────────────────────────────────────────

    def source(self) -> str:
        return ''.join(m for paire in zip(self._avant, self._code) for m in paire) + self._fin

    def signature(self) -> str:
        """Texte sans les blancs ni les coupures : ce qu'un nouvel affichage doit redonner."""
        return ''.join(c for c in self.texte
                       if c not in _COUPURES and c not in _BLANCS and c != SAUT_LIGNE)

    def bloc(self, p: int) -> Tuple[int, int]:
        """Bornes [début, fin[ du bloc qui contient la position p."""
        d = f = p
        while d > 0 and self.texte[d - 1] not in _COUPURES:
            d -= 1
        while f < len(self.texte) and self.texte[f] not in _COUPURES:
            f += 1
        return d, f

    def bloc_blanc(self, d: int, f: int) -> bool:
        return all(c in _BLANCS or c in (_INSECABLE, SAUT_LIGNE) for c in self.texte[d:f])

    def modifiable(self, p: int) -> bool:
        """Un bloc sans aucun caractère n'a pas de place sûre dans le code (bord de tableau)."""
        d, f = self.bloc(p)
        return f > d or not self.texte or all(c in _COUPURES for c in self.texte)

    def caractere_entier(self, p: int, apres: bool = False) -> int:
        """Position ramenée au bord de l'émoji (deux unités) qu'elle couperait."""
        if 0 < p < len(self.texte) and '\udc00' <= self.texte[p] <= '\udfff':
            return p + 1 if apres else p - 1
        return p

    def repere(self, p: int) -> Tuple[bool, int]:
        """Place du curseur dans le CODE : elle survit à un nouvel affichage."""
        au_debut = p < len(self.texte) and p == self.bloc(p)[0]
        n = p + 1 if au_debut else p
        fin = sum(map(len, self._avant[:n])) + sum(map(len, self._code[:p]))
        return au_debut, fin

    def position(self, repere: Tuple[bool, int]) -> int:
        """Inverse de repere(), dans la correspondance du nouvel affichage."""
        au_debut, cible = repere
        total, res = 0, 0
        for i, c in enumerate(self.texte):
            debut = total + len(self._avant[i])
            total = debut + len(self._code[i])
            if c in _COUPURES:
                continue
            if au_debut:
                if debut >= cible:
                    return i
                res = i + 1
            elif total <= cible:
                res = i + 1
            else:
                break
        return res

    # ─── Retouches : rendent la nouvelle position du curseur ─────────────────

    def remplacer(self, a: int, b: int, texte: str = '') -> int:
        """Remplace [a, b[ par `texte` (sans saut de ligne). Les lignes entièrement
        couvertes par une sélection de plusieurs lignes disparaissent avec leurs balises."""
        self.a_reafficher = False
        d, f = self.bloc(a)
        blanc = f > d and self.texte[d:f] == [_INSECABLE]
        if texte and blanc and b <= f:           # ligne vide « &nbsp; » : le texte la remplace
            if not texte.strip(_BLANCS):
                return a
            a, b = d, f
            self.a_reafficher = True
        if not texte and a < b and all(c in _COUPURES for c in self.texte[a:b]):
            return self._joindre_au_precedent(self.bloc(b)[0])       # seul le retour à la ligne
        ajout = unites(texte)
        if ajout:
            self._inserer(a, ajout, texte, dans_les_balises=b > a or a == d)
        self._supprimer(a + len(ajout), b + len(ajout))
        return min(a + len(ajout), len(self.texte))

    def _inserer(self, p, ajout, texte, dans_les_balises):
        codes = []
        for c in texte:
            codes += [_coder(c)] + [''] * (len(unites(c)) - 1)
        avants = [''] * len(ajout)
        if dans_les_balises and p < len(self.texte) and self.texte[p] not in _COUPURES:
            avants[0], self._avant[p] = self._avant[p], ''
        self.texte[p:p] = ajout
        self._avant[p:p] = avants
        self._code[p:p] = codes

    def _supprimer(self, a, b):
        if b <= a:
            return
        blocs, p = [], a
        while p <= b:
            d, f = self.bloc(p)
            blocs.append((d, f))
            p = f + 1
        plusieurs = len(blocs) > 1
        for d, f in reversed(blocs):             # de la fin au début : les positions restent justes
            debut, fin = max(a, d), min(b, f)
            if f == d:
                continue
            if plusieurs and debut == d and fin == f and self._retirer_bloc(d, f):
                continue
            if fin <= debut:
                continue
            if all(c in _BLANCS for c in self.texte[d:debut] + self.texte[fin:f]):
                # Ligne vidée : « &nbsp; » à la place du texte, comme les lignes vides des
                # gabarits, pour qu'elle reste affichée et qu'on puisse y écrire
                self.texte[d], self._code[d] = _INSECABLE, '&nbsp;'
                self._retirer(d + 1, f)
                self.a_reafficher = True
            else:
                self._retirer(debut, fin)
        if plusieurs:
            self.a_reafficher = True

    def _retirer(self, a, b):
        """Retire les caractères [a, b[ ; les balises qui les séparaient sont gardées."""
        if b <= a:
            return
        balises = ''.join(self._avant[a:b])
        del self.texte[a:b], self._avant[a:b], self._code[a:b]
        self._poser_avant(a, balises)

    def _poser_avant(self, p, balises):
        if p < len(self._avant):
            self._avant[p] = self._sans_vides(balises, self._avant[p])
        else:
            self._fin = self._sans_vides(balises, self._fin)

    @staticmethod
    def _sans_vides(gauche: str, droite: str) -> str:
        """Colle les deux, sans les <b></b> que la suppression vient de vider."""
        if not gauche:
            return droite
        colle, avant = gauche + droite, None
        while colle != avant:
            avant, colle = colle, _EN_LIGNE_VIDE.sub('', colle)
        return colle

    def _balises_autour(self, d, f) -> Tuple[int, int, str, str]:
        """Balises entre le caractère précédent et le bloc, puis entre le bloc et le suivant."""
        q = d
        while q > 0 and self.texte[q - 1] in _COUPURES:
            q -= 1
        n = f
        while n < len(self.texte) and self.texte[n] in _COUPURES:
            n += 1
        apres = ''.join(self._avant[f:n]) + (self._avant[n] if n < len(self.texte) else self._fin)
        return q, n, ''.join(self._avant[q:d + 1]), apres

    def _retirer_bloc(self, d, f) -> bool:
        """Retire une ligne avec ses balises, et les blocs parents qu'elle laisse vides."""
        q, n, avant, apres = self._balises_autour(d, f)
        apres = ''.join(self._avant[d + 1:f]) + apres      # balises au milieu du texte retiré
        precedent = None
        while apres != precedent:
            precedent, apres = apres, _EN_LIGNE_VIDE.sub('', apres)
        bloc_retire = False
        while True:
            ouverte, fermee = _DERNIERE_OUVERTE.search(avant), _PREMIERE_FERMEE.match(apres)
            if not (ouverte and fermee):
                break
            nom = ouverte.group(1).lower()
            if nom != fermee.group(1).lower() or nom in _TABLEAU:
                break
            avant, apres = avant[:ouverte.start()], apres[fermee.end():]
            bloc_retire = bloc_retire or nom not in _EN_LIGNE
        if not bloc_retire:
            return False
        # Les fins de bloc d'avant restent ; celles d'après partent avec la ligne
        for k in range(q, d):
            self._avant[k] = ''
        if n < len(self.texte):
            self._avant[n] = avant + apres
        else:
            self._fin = avant + apres
        del self.texte[d:n], self._avant[d:n], self._code[d:n]
        self.a_reafficher = True
        return True

    def effacer_arriere(self, p: int) -> int:
        """Retour arrière sans sélection."""
        self.a_reafficher = False
        d, f = self.bloc(p)
        if f > d and self.bloc_blanc(d, f) and SAUT_LIGNE not in self.texte[d:p]:
            if not self._retirer_bloc(d, f):
                return p
            while d > 0 and self.texte[d - 1] in _COUPURES:
                d -= 1
            return d
        if p > d:
            n = 2 if p - d > 1 and '\udc00' <= self.texte[p - 1] <= '\udfff' else 1
            return self.remplacer(p - n, p)
        return self._joindre_au_precedent(d)

    def effacer_avant(self, p: int) -> int:
        """Touche Suppr sans sélection."""
        self.a_reafficher = False
        d, f = self.bloc(p)
        if p < f and not (f - d == 1 and self.bloc_blanc(d, f)):
            n = 2 if '\ud800' <= self.texte[p] <= '\udbff' else 1
            return self.remplacer(p, p + n)
        if f > d and self.bloc_blanc(d, f):
            self._retirer_bloc(d, f)
            return min(d, len(self.texte))
        suivant = f
        while suivant < len(self.texte) and self.texte[suivant] in _COUPURES:
            suivant += 1
        if suivant < len(self.texte):
            ds, fs = self.bloc(suivant)
            if self.bloc_blanc(ds, fs):
                self._retirer_bloc(ds, fs)
            else:
                self._joindre_au_precedent(ds)
        return p

    def _joindre_au_precedent(self, d: int) -> int:
        """Début de ligne : retire la ligne vide au-dessus, ou réunit deux lignes voisines
        de même balise (la seconde prend le style de la première). Sinon, rien."""
        q, _, balises, _ = self._balises_autour(d, d)
        if q == 0 or q == d:
            return d
        dp, fp = self.bloc(q)
        if self.bloc_blanc(dp, fp):
            taille = len(self.texte)
            self._retirer_bloc(dp, fp)
            return d - (taille - len(self.texte))
        m = _FUSIONNABLES.match(balises)
        if not m or _CONTENEUR.search(m.group(2)):
            return d
        self._avant[d] = ''
        del self.texte[q:d], self._avant[q:d], self._code[q:d]
        self.a_reafficher = True
        return q

    # ─── Entrée ──────────────────────────────────────────────────────────────

    def nouvelle_ligne(self, p: int) -> int:
        """Entrée : nouvelle ligne de même style (</div><div class=…>) ; un <br> dans une
        liste en <br>, un encadré, un titre, une cellule."""
        self.a_reafficher = False
        d, f = self.bloc(p)
        coupure = None if SAUT_LIGNE in self.texte[d:f] else self._coupure_de_bloc(p, f)
        if coupure is None:
            if self.texte[d:f] == [_INSECABLE]:
                p = d + 1                        # ligne vide : le <br> suit son espace
            self._inserer(p, [SAUT_LIGNE], ' ', dans_les_balises=p == d)
            self._code[p] = '<br>'
            return p + 1
        self.a_reafficher = True
        if p == d:                               # au début : ligne vide au-dessus
            self.texte[d:d] = [_INSECABLE, _FIN_BLOC]
            self._code[d:d] = ['&nbsp;', '']
            self._avant[d:d] = [self._avant[d], '']
            self._avant[d + 2] = coupure
            return d + 2
        if not ''.join(self.texte[p:f]).strip(_BLANCS):      # à la fin : ligne vide au-dessous
            self.texte[p:p] = [_FIN_BLOC, _INSECABLE]
            self._code[p:p] = ['', '&nbsp;']
            self._avant[p:p] = ['', coupure]
            return p + 1
        self.texte.insert(p, _FIN_BLOC)
        self._code.insert(p, '')
        self._avant.insert(p, '')
        self._avant[p + 1] = self._sans_vides(coupure, self._avant[p + 1])
        return p + 1

    def _coupure_de_bloc(self, p: int, f: int) -> Optional[str]:
        """« </b></div><div class=…><b> » à la position p, None si la ligne ne se coupe pas."""
        pile = []
        for m in _BALISE.finditer(self.source()[:self.repere(p)[1]]):
            nom = (m.group(2) or '').lower()
            if not nom or nom in _VIDES or m.group().endswith('/>'):
                continue
            if not m.group(1):
                pile.append((nom, m.group()))
            elif any(n == nom for n, _ in pile):
                while pile.pop()[0] != nom:
                    pass
        en_ligne = []
        while pile and pile[-1][0] in _EN_LIGNE:
            en_ligne.insert(0, pile.pop())
        if not pile or pile[-1][0] not in ('div', 'p', 'li') or _CONTENEUR.search(pile[-1][1]):
            return None
        nom, ouverte = pile[-1]
        # Le bloc doit se refermer juste après la ligne (pas d'autre bloc dedans)
        apres = self._balises_autour(p, f)[3]
        suite = next((m for m in _BALISE.finditer(apres)
                      if (m.group(2) or '').lower() not in _EN_LIGNE | {''}), None)
        if suite is None or not suite.group(1) or suite.group(2).lower() != nom:
            return None
        return (''.join(f'</{n}>' for n, _ in reversed(en_ligne)) + f'</{nom}>'
                + ouverte + ''.join(b for _, b in en_ligne))
