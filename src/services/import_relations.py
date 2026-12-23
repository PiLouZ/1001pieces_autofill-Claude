"""Modèle « par groupes » des relations entre références importées + dérivation
des états et orchestration de l'application en base.

L'utilisateur organise les réfs en GROUPES (il ne connaît pas l'ordre des chaînes,
il connaît la courante). Deux types de groupes :
- **lignée de succession** : une `courante` (réf récente, lot / base / à créer en
  fantôme) + des `members` (anciennes versions : réfs du lot, ou saisies hors lot
  — en base ou à créer en fantôme). À l'application : chaque membre →
  add_supersession(membre, courante) + mark_obsolete(membre).
- **groupe d'équivalence** : des `members` (+ `courante` repère optionnelle), tous
  valides et mutuellement équivalents (add_equivalence). Aucune obsolescence.

Une **checkbox `cross_equivalent`** par groupe : les ancres de tous les groupes
cochés sont déclarées équivalentes entre elles (cas « plusieurs courantes selon la
marque », ou « ces réfs interchangeables équivalent à cette lignée »). L'ancre est
la courante d'une lignée, ou la repère / le 1er membre d'un groupe d'équivalence
(cf. `cross_anchor`).

En plus des groupes, chaque réf isolée peut être marquée obsolète, « remplace
une réf en base », et/ou « remplacée par » une réf (carte, v3.97.0 : remplaçante
DIRECTE, qui peut elle-même être l'ancienne version d'une lignée — c'est ainsi
qu'on chaîne A → B → C sans perdre l'étape B). Pur Python ; `apply_relations` écrit via un db_manager
(`add_supersession`, `add_equivalence`, `mark_obsolete`, et `propagate_description`
si le db l'expose — cf. `_propager_libelle`).
"""

from dataclasses import dataclass, field
from typing import Optional, List, Dict, Set, Tuple

KIND_SUCCESSION = 'succession'
KIND_EQUIVALENCE = 'equivalence'


@dataclass
class Group:
    kind: str = KIND_SUCCESSION                      # 'succession' | 'equivalence'
    courante: Optional[str] = None                   # réf récente / repère (lot, base, ou à créer)
    members: List[str] = field(default_factory=list) # réfs du lot dans le groupe
    cross_equivalent: bool = False                   # « équivalente aux autres groupes cochés »


@dataclass
class CardData:
    """Données portées par la carte d'une réf (hors groupes)."""
    ref: str
    is_obsolete: bool = False
    base_replaces: Optional[str] = None              # réf base que cette réf remplace (base → ref)
    replaced_by: Optional[str] = None                # remplaçante directe (ref → replaced_by), v3.97.0


@dataclass
class DerivedModel:
    courantes: Set[str] = field(default_factory=set)         # courantes de lignées présentes dans le lot (badge)
    succ_group_of: Dict[str, int] = field(default_factory=dict)   # ref → index de lignée (liseré)
    equiv_group_of: Dict[str, int] = field(default_factory=dict)  # ref → index de groupe d'équivalence (pastille)
    obsoletes: Set[str] = field(default_factory=set)         # réfs qui seront marquées obsolètes
    cross_courantes: List[str] = field(default_factory=list) # ancres liées par la checkbox (cf. cross_anchor)
    phantoms: Set[str] = field(default_factory=set)          # réfs citées absentes du lot ET de la base
    warnings: List[Tuple[str, str]] = field(default_factory=list)


def cross_anchor(g: Group) -> Optional[str]:
    """Réf qui porte le lien « équivalente entre groupes » pour le groupe `g`.

    - Lignée : la courante (sans courante, la lignée ne peut rien relier).
    - Groupe d'équivalence : la courante repère si saisie, sinon le 1er membre.
      N'importe quel membre convient : tous seront dans le même groupe en base.

    Source unique pour `derive`, `count_planned_relations` et `apply_relations`
    (qui doivent rester des miroirs exacts).
    """
    if g.kind == KIND_SUCCESSION:
        return g.courante or None
    return g.courante or next((m for m in g.members if m), None)


def cross_anchors(groups: List[Group]) -> List[str]:
    """Ancres des groupes cochés « équivalente », sans doublon, dans l'ordre."""
    anchors = [a for a in (cross_anchor(g) for g in groups if g.cross_equivalent) if a]
    return [a for i, a in enumerate(anchors) if a not in anchors[:i]]


def remplacantes_des_cartes(cards: List[CardData]) -> Dict[str, str]:
    """{réf : remplaçante directe} saisies sur les cartes (« Remplacée par »)."""
    return {c.ref: c.replaced_by for c in cards
            if c.ref and c.replaced_by and c.replaced_by != c.ref}


def fin_de_chaine(ref: str, remplacantes: Dict[str, str], arret: Optional[str] = None) -> Optional[str]:
    """Dernière réf atteinte en suivant les « Remplacée par » des cartes depuis
    `ref` (arrêt sur `arret` s'il est rencontré). None en cas de boucle."""
    vues, cur = {ref}, ref
    while cur in remplacantes and cur != arret:
        cur = remplacantes[cur]
        if cur in vues:
            return None
        vues.add(cur)
    return cur


def raccords_lignee(g: Group, remplacantes: Dict[str, str]) -> Dict[str, str]:
    """Membres d'une lignée qui ont déjà une remplaçante sur leur carte :
    {membre : fin de sa chaîne}. C'est cette fin, et non le membre, qui est
    reliée à la courante (v3.97.1) : glisser un fichier dans la lignée suffit,
    sans ressaisir sa remplaçante. Fin = courante → déjà raccordé (« direct »)."""
    out = {}
    if g.kind != KIND_SUCCESSION or not g.courante:
        return out
    for m in g.members:
        if m and m != g.courante and m in remplacantes:
            fin = fin_de_chaine(m, remplacantes, arret=g.courante)
            if fin is not None:
                out[m] = fin
    return out


def liens_lignee(g: Group, remplacantes: Dict[str, str]) -> List[Tuple[str, str]]:
    """Liens (ancienne → courante) créés par une lignée, sans doublon.

    Membre sans remplaçante sur sa carte : membre → courante (comportement
    historique). Membre qui en a une : sa chaîne est raccordée par sa fin
    (fin → courante), le lien membre → remplaçante venant de la carte. Une
    chaîne qui boucle n'est pas raccordée (la boucle est signalée à part)."""
    if g.kind != KIND_SUCCESSION or not g.courante:
        return []
    raccords = raccords_lignee(g, remplacantes)
    liens: List[Tuple[str, str]] = []
    for m in g.members:
        if not m or m == g.courante:
            continue
        if m in remplacantes:
            fin = raccords.get(m)
            if fin is None or fin == g.courante:
                continue
            lien = (fin, g.courante)
        else:
            lien = (m, g.courante)
        if lien not in liens:
            liens.append(lien)
    return liens


def successions_prevues(groups: List[Group], cards: List[CardData]) -> List[Tuple[str, str]]:
    """Liens (ancienne, nouvelle) déclarés, dans l'ordre et sans doublon exact :
    lignées (cf. `liens_lignee`), « remplace » base → carte, carte → « remplacée par »."""
    remplacantes = remplacantes_des_cartes(cards)
    liens: List[Tuple[str, str]] = []
    for g in groups:
        liens += liens_lignee(g, remplacantes)
    for c in cards:
        if c.base_replaces and c.base_replaces != c.ref:
            liens.append((c.base_replaces, c.ref))
        if c.replaced_by and c.replaced_by != c.ref:
            liens.append((c.ref, c.replaced_by))
    return [l for i, l in enumerate(liens) if l not in liens[:i]]


def arbre_remplacements(groups: List[Group], cards: List[CardData]) -> List[Tuple[str, list]]:
    """Forêt des remplacements déclarés, pour l'aperçu : [(racine, enfants)] où
    chaque enfant est lui-même (réf, enfants). Racine = réf qui remplace sans
    être remplacée (la courante finale). Une réf déclarée avec deux remplaçantes
    apparaît sous chacune (le conflit est signalé à part) ; une boucle, sans
    racine, n'apparaît pas."""
    liens = successions_prevues(groups, cards)
    enfants: Dict[str, List[str]] = {}
    anciennes = set()
    for old, new in liens:
        enfants.setdefault(new, []).append(old)
        anciennes.add(old)
    racines = [n for n in dict.fromkeys(new for _, new in liens) if n not in anciennes]

    def _noeud(ref, chemin):
        return (ref, [_noeud(e, chemin | {e}) for e in enfants.get(ref, []) if e not in chemin])

    return [_noeud(r, {r}) for r in racines]


def conflits_remplacement(groups: List[Group], cards: List[CardData]) -> List[str]:
    """Déclarations de remplacement impossibles à enregistrer telles quelles.

    - Une réf ne peut avoir qu'UNE remplaçante (clé primaire `ref_old` de
      `piece_supersessions`) : deux remplaçantes différentes, et la dernière
      écrite effacerait l'autre sans rien dire (INSERT OR REPLACE).
    - Une boucle (A → B → A) serait refusée par la base, lien par lien.
    Ce sont des erreurs de saisie, pas des « sans effet » : la validation bloque.
    """
    return conflits_des_liens(successions_prevues(groups, cards))


def conflits_des_liens(liens: List[Tuple[str, str]]) -> List[str]:
    """Mêmes contrôles sur des liens (ancienne, nouvelle) déjà établis : import d'une
    seule source avec plusieurs pièces, chacune avec ses propres liaisons."""
    succ: Dict[str, List[str]] = {}
    for old, new in liens:
        succ.setdefault(old, [])
        if new not in succ[old]:
            succ[old].append(new)

    msgs = []
    for old, news in succ.items():
        if len(news) > 1:
            msgs.append(f"{old} est déclarée remplacée par {' et par '.join(news)} : "
                        "une réf n'a qu'une seule remplaçante. Si elles sont "
                        "interchangeables, déclarez-les équivalentes entre elles.")

    # Boucles : suivies uniquement par les liens sans ambiguïté
    unique = {o: n[0] for o, n in succ.items() if len(n) == 1}
    deja = set()
    for depart in unique:
        chemin, ref = [], depart
        while ref in unique and ref not in chemin:
            chemin.append(ref)
            ref = unique[ref]
        if ref in chemin:
            boucle = chemin[chemin.index(ref):]
            cle = frozenset(boucle)
            if cle not in deja:
                deja.add(cle)
                msgs.append("Boucle de remplacement : "
                            + " → ".join(boucle + [ref]) + ".")
    return msgs


def derive(groups: List[Group], cards: List[CardData],
           lot_refs: Set[str], base_refs: Set[str]) -> DerivedModel:
    """Dérive les états visuels et de cohérence. Pur, sans effet."""
    out = DerivedModel()
    cited_external: Set[str] = set()

    for gi, g in enumerate(groups):
        # Membres saisis hors lot (v3.91.0) : absents de la base → fantômes.
        for m in g.members:
            if m and m not in lot_refs and m not in base_refs:
                cited_external.add(m)
        if g.kind == KIND_SUCCESSION:
            if g.courante:
                if g.courante in lot_refs:
                    out.courantes.add(g.courante)
                elif g.courante not in base_refs:
                    cited_external.add(g.courante)
            for m in g.members:
                out.succ_group_of[m] = gi
                # Une courante peut figurer parmi les membres (elle y reste visible) :
                # elle n'est alors ni obsolète ni auto-remplacée (cas géré, pas une erreur).
                if g.courante and m != g.courante:
                    out.obsoletes.add(m)
                if not g.courante:
                    out.warnings.append((m, "Lignée sans courante définie."))
            for old, _ in liens_lignee(g, remplacantes_des_cartes(cards)):
                out.obsoletes.add(old)          # fins de chaîne raccordées
        else:  # équivalence
            for m in g.members:
                out.equiv_group_of[m] = gi
            if g.courante and g.courante not in lot_refs and g.courante not in base_refs:
                cited_external.add(g.courante)

    # Réfs isolées obsolètes (carte) + liens « remplace » base + « remplacée par »
    for c in cards:
        if c.is_obsolete:
            out.obsoletes.add(c.ref)
        if c.base_replaces and c.base_replaces not in lot_refs and c.base_replaces not in base_refs:
            cited_external.add(c.base_replaces)
        if c.replaced_by and c.replaced_by != c.ref:
            out.obsoletes.add(c.ref)
            if c.replaced_by not in lot_refs and c.replaced_by not in base_refs:
                cited_external.add(c.replaced_by)

    for msg in conflits_remplacement(groups, cards):
        out.warnings.append(("", msg))

    # Checkbox « équivalente entre groupes » : courantes des groupes cochés
    out.cross_courantes = [a for a in (cross_anchor(g) for g in groups if g.cross_equivalent) if a]
    if len(out.cross_courantes) == 1:
        out.warnings.append((out.cross_courantes[0],
                             "Groupe coché « équivalent » seul — au moins deux requis."))

    out.phantoms = cited_external
    return out


def count_planned_relations(groups: List[Group], cards: List[CardData]) -> Dict[str, int]:
    """Compter les relations qui SERAIENT créées par apply_relations, sans écrire.
    Miroir exact de sa logique (déduplication et cas old == new compris) —
    utilisé par le récap en direct du panneau et le garde-fou à la validation."""
    counts = {'successions': 0, 'equivalences': 0, 'obsoletes': 0}
    obsoletes: Set[str] = set()

    remplacantes = remplacantes_des_cartes(cards)
    for g in groups:
        if g.kind == KIND_SUCCESSION and g.courante:
            for old, _ in liens_lignee(g, remplacantes):
                counts['successions'] += 1
                obsoletes.add(old)
        elif g.kind == KIND_EQUIVALENCE:
            members = [m for i, m in enumerate(g.members) if m and m not in g.members[:i]]
            if g.courante and g.courante not in members:
                members = [g.courante] + members
            counts['equivalences'] += max(0, len(members) - 1)

    for c in cards:
        if c.is_obsolete:
            obsoletes.add(c.ref)
        if c.base_replaces and c.base_replaces != c.ref:
            counts['successions'] += 1
        if c.replaced_by and c.replaced_by != c.ref:
            counts['successions'] += 1
            obsoletes.add(c.ref)

    cross = cross_anchors(groups)
    counts['equivalences'] += max(0, len(cross) - 1)

    counts['obsoletes'] = len(obsoletes)
    return counts


def lignee_proposee(proposees: Dict[str, dict], refs_fichiers: Dict[str, str]
                    ) -> Optional[Tuple[str, List[str]]]:
    """Lignée de succession proposée par une source (Agora, collage) : (courante,
    membres à ranger dans la lignée), ou None si rien à proposer.

    `proposees` : {chemin : relations_source} des fichiers qui en ont ;
    `refs_fichiers` : {chemin : référence} de tous les fichiers du lot.
    Courante = la référence du fichier qui « Remplace » (s'il est seul), sinon
    celle que désignent tous les « Remplacée par » (courante sans fichier).
    Anciennes = ses références remplacées, puis les fichiers « Remplacée par »
    elle, sans doublon. La courante, si elle est un fichier du lot, est aussi
    membre (comme après un double-clic : elle quitte « Non groupées » sans être
    traitée en ancienne version)."""
    if not proposees:
        return None
    avec_remplace = [p for p, rs in proposees.items() if 'remplace' in rs]
    if len(avec_remplace) == 1:
        courante = refs_fichiers[avec_remplace[0]]
        anciennes = list(proposees[avec_remplace[0]].get('remplace') or [])
    else:
        cibles = {r for rs in proposees.values() for r in (rs.get('remplacee_par') or [])}
        if len(cibles) != 1:
            return None
        courante, anciennes = cibles.pop(), []
    for p, rs in proposees.items():
        if courante in (rs.get('remplacee_par') or []):
            anciennes.append(refs_fichiers[p])
    vus = {courante}
    anciennes = [r for r in anciennes if r and not (r in vus or vus.add(r))]
    if not anciennes:
        return None
    membres = ([courante] if courante in refs_fichiers.values() else []) + anciennes
    return courante, membres


class _Applicateur:
    """État et primitives d'une application des relations en base : `db`, le
    récap de comptes et le journal facultatif (cf. `apply_relations`)."""

    def __init__(self, db, journal: Optional[List[str]]):
        self.db = db
        self.journal = journal
        self.counts = {'successions': 0, 'equivalences': 0, 'obsoletes': 0, 'errors': 0}

    @staticmethod
    def _ok(res):
        return res[0] if isinstance(res, (tuple, list)) else bool(res)

    def _propager_libelle(self, a, b):
        """Faire hériter le libellé à celle des deux réfs qui n'en a pas.

        Une réf citée mais absente de la base est créée en fantôme SANS libellé :
        sans cette propagation, elle reste anonyme pour toujours alors que sa
        voisine porte le nom (67 des 72 cas observés en base le 2026-09-22).

        Volontairement hors du comptage et de son try/except : `db` est du
        duck-typing (les tests passent un double qui n'expose que les trois
        primitives de relation). Une absence de méthode ne doit pas se
        transformer en erreur de relation — la relation, elle, a bien été créée.
        """
        propager = getattr(self.db, 'propagate_description', None)
        if propager is None:
            return
        try:
            propager(a, b)
        except Exception as exc:
            from ..core.logger import app_logger
            app_logger.warning(f"Libellé non propagé entre {a} et {b} : {exc}")

    def _noter(self, lien, res, ok):
        if self.journal is None:
            return
        if ok:
            self.journal.append(lien)
        else:
            motif = res[1] if isinstance(res, (tuple, list)) and len(res) > 1 else ""
            self.journal.append(f"{lien} refusé" + (f" : {motif}" if motif else ""))

    def _lier(self, primitive: str, a, b, symbole, compteur):
        """Créer un lien via `db.<primitive>(a, b)`, le compter, le noter au
        journal et propager le libellé s'il a réussi. Commun aux successions (→)
        et aux équivalences (≡), jadis recopié dans deux fonctions.

        La primitive est lue DANS le try, comme avant : un double de test sans
        la méthode donne une erreur comptée, pas une exception."""
        if not a or not b or a == b:
            return
        lien = f"{a} {symbole} {b}"
        try:
            res = getattr(self.db, primitive)(a, b)
            ok = self._ok(res)
        except Exception as e:
            self.counts['errors'] += 1
            self._noter(lien, (False, str(e)), False)
            return
        self.counts[compteur if ok else 'errors'] += 1
        self._noter(lien, res, ok)
        if ok:
            self._propager_libelle(a, b)

    def superse(self, old, new):
        self._lier('add_supersession', old, new, "→", 'successions')

    def equiv(self, a, b):
        self._lier('add_equivalence', a, b, "≡", 'equivalences')

    def obsolete(self, ref):
        try:
            self.counts['obsoletes' if self.db.mark_obsolete(ref) else 'errors'] += 1
        except Exception:
            self.counts['errors'] += 1

    def remettre_en_service(self, ref):
        """Courante d'une lignée marquée obsolète (souvent : ancienne version d'une
        lignée précédente, inversée depuis) : la marque est retirée, une référence
        qui remplace les autres est fabriquée. Laissée telle quelle si la pièce
        est encore remplacée en base. Duck-typing : sans les primitives, rien."""
        statut = getattr(self.db, 'get_piece_status', None)
        retirer = getattr(self.db, 'unmark_obsolete', None)
        if statut is None or retirer is None:
            return
        try:
            etat = statut(ref) or {}
            if not etat.get('is_obsolete') or etat.get('status') == 'superseded':
                return
            if retirer(ref) and self.journal is not None:
                self.journal.append(f"{ref} n'est plus obsolète (courante de la lignée)")
        except Exception as e:
            from ..core.logger import app_logger
            app_logger.warning(f"Marque obsolète non retirée de {ref} : {e}")

    def appliquer_groupes(self, groups: List[Group], remplacantes, obsoletes: Set[str]):
        """Lignées (successions + anciennes marquées obsolètes) et groupes
        d'équivalence (le 1er membre, ou la repère, relié à chacun des autres)."""
        for g in groups:
            if g.kind == KIND_SUCCESSION and g.courante:
                for old, new in liens_lignee(g, remplacantes):
                    self.superse(old, new)
                    obsoletes.add(old)
            elif g.kind == KIND_EQUIVALENCE:
                members = [m for i, m in enumerate(g.members) if m not in g.members[:i]]
                if g.courante and g.courante not in members:
                    members = [g.courante] + members
                for m in members[1:]:
                    self.equiv(members[0], m)

    def appliquer_cartes(self, cards: List[CardData], obsoletes: Set[str]):
        """Réfs isolées obsolètes + « remplace » base + « remplacée par » (carte)."""
        for c in cards:
            if c.is_obsolete:
                obsoletes.add(c.ref)
            if c.base_replaces:
                self.superse(c.base_replaces, c.ref)
            if c.replaced_by and c.replaced_by != c.ref:
                self.superse(c.ref, c.replaced_by)
                obsoletes.add(c.ref)


def apply_relations(groups: List[Group], cards: List[CardData], db,
                    journal: Optional[List[str]] = None) -> Dict[str, int]:
    """Applique le modèle en base via `db`. Retourne un récap de comptes.
    Ne lève jamais (les primitives renvoient (ok, msg) ou bool).
    `journal` (facultatif) reçoit chaque lien créé (« A → B », « A ≡ B ») et
    chaque refus (« A → B refusé : … »), pour le log de l'import."""
    app = _Applicateur(db, journal)
    obsoletes: Set[str] = set()

    app.appliquer_groupes(groups, remplacantes_des_cartes(cards), obsoletes)
    app.appliquer_cartes(cards, obsoletes)

    for ref in obsoletes:
        app.obsolete(ref)

    # Courante d'une lignée : fabriquée, sauf si l'import la déclare obsolète
    # (00778368 restée obsolète après l'inversion de sa lignée, 2026-12-16)
    for g in groups:
        if (g.kind == KIND_SUCCESSION and g.courante and g.courante not in obsoletes
                and liens_lignee(g, remplacantes_des_cartes(cards))):
            app.remettre_en_service(g.courante)

    # Checkbox « équivalente entre groupes » : relier les ancres cochées
    cross = cross_anchors(groups)
    for c in cross[1:]:
        app.equiv(cross[0], c)

    return app.counts
