#!/usr/bin/env python3
"""
Restauration des références amputées par le ménage des marques (2026-12-24).

« FEE10NB » redevient « EDSON FEE10NB » / « FEE10NB EDSON ». Doublons de même
marque : l'appareil le plus ancien est gardé, avec le type du plus récent et les
pièces des deux.

Fermer l'application avant d'écrire : elle garde en mémoire les valeurs affichées.

Usage :
    python3 scripts/restaurer_references.py liste      # calcule la liste, base lue seulement
    python3 scripts/restaurer_references.py            # simulation de la liste figée
    python3 scripts/restaurer_references.py --ecrire   # applique, après sauvegarde
    options : --liste chemin.csv   --base chemin.db   --donnees dossier
              --proteger sauvegarde.db (gardée malgré la rotation)   --oui (sans question)

Retour arrière : restaurer la sauvegarde faite avant l'écriture.
Codes de sortie : 0 = fait (ou simulation), 1 = abandon/erreur, 2 = écart de
comptage après écriture.
"""

import argparse
import csv
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

LISTE_MENAGE = RACINE / "data" / "corrections" / "menage_marques.csv"
LISTE_PAR_DEFAUT = RACINE / "data" / "corrections" / "restauration_references.csv"


class _PorteurDeBase:
    """BackupService lit le chemin via `parent_window.db_manager.db_file`."""
    def __init__(self, db_manager):
        self.db_manager = db_manager


def _lecture_seule(chemin):
    return closing(sqlite3.connect(f"{Path(chemin).resolve().as_uri()}?mode=ro", uri=True))


def _chercheur_de_sources(donnees: Path):
    """Agora d'abord, puis le site et EveryParts pour ce qui reste."""
    from src.services.restauration_references_service import cle_paire

    def chercher(cles):
        trouvees = {}

        def noter(source, paires):
            for paire in paires:
                if paire in cles:
                    trouvees.setdefault(paire, source)

        agora, site = donnees / "agora.db", donnees / "reprise_site" / "compatibilites.csv"
        everyparts = donnees / "everyparts.db"
        if agora.exists():
            with _lecture_seule(agora) as cnx:
                noter('Agora', (cle_paire(*r) for r in cnx.execute(
                    "SELECT ref_tech, ref_com FROM myspace_produits")))
        else:
            print(f"ATTENTION : {agora} introuvable, Agora non consulté")
        # Le site et EveryParts écrivent « réf. - nom » en un seul texte
        noms = {f"{r} - {c}": (r, c) for r, c in cles - set(trouvees)}
        if noms and site.exists():
            with site.open(encoding='utf-8-sig', newline='') as f:
                noter('site', (noms[n] for n in ((l['modele_appareil'] or '').strip().upper()
                      for l in csv.DictReader(f, delimiter=';')) if n in noms))
        if noms and everyparts.exists():
            with _lecture_seule(everyparts) as cnx:
                noter('EveryParts', (noms[n] for n in ((nom or '').strip().upper()
                      for nom, in cnx.execute("SELECT nom FROM ep_modeles")) if n in noms))
        return trouvees
    return chercher


def _afficher_lignes(lignes):
    from src.services.restauration_references_service import resume
    for nom, n in sorted(resume(lignes).items()):
        print(f"  {nom:<30} {n}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Restauration des références amputées")
    parser.add_argument('commande', nargs='?', choices=['liste'], help="liste = calculer la liste figée")
    parser.add_argument('--liste', default=str(LISTE_PAR_DEFAUT))
    parser.add_argument('--base', help="base à traiter (défaut : appareils.db du dossier de données)")
    parser.add_argument('--donnees', default=str(RACINE / "data"),
                        help="dossier contenant agora.db, everyparts.db et reprise_site")
    parser.add_argument('--ecrire', action='store_true', help="écrire (sinon simulation)")
    parser.add_argument('--proteger', type=Path, help="sauvegarde que la rotation ne doit pas supprimer")
    parser.add_argument('--oui', action='store_true', help="ne pas demander confirmation")
    args = parser.parse_args(argv)

    from src.services import menage_marques_service as menage
    from src.services.restauration_references_service import (
        COLONNES, RestaurationReferencesService, calculer_restauration, ecrire_liste, lire_liste)

    donnees = Path(args.donnees)
    chemin_base = Path(args.base) if args.base else donnees / "appareils.db"
    if not chemin_base.exists():
        print(f"Base introuvable : {chemin_base}")
        return 1
    print(f"Base  : {chemin_base}")

    if args.commande == 'liste':
        with _lecture_seule(chemin_base) as cnx:
            appareils = cnx.execute(f"SELECT {', '.join(COLONNES)} FROM appareils").fetchall()
        lignes = calculer_restauration(menage.lire_liste(LISTE_MENAGE), appareils,
                                       _chercheur_de_sources(donnees))
        if not lignes:
            print("Rien à restaurer : la liste n'a pas été réécrite.")
            return 0
        ecrire_liste(args.liste, lignes)
        print(f"Liste écrite : {args.liste} (la base n'a pas été modifiée)")
        _afficher_lignes(lignes)
        return 0

    try:
        lignes = lire_liste(args.liste)
    except (OSError, ValueError) as e:
        print(f"Liste illisible : {e}")
        return 1

    from src.data.database_manager import DatabaseManager
    db = DatabaseManager(str(chemin_base))
    try:
        return _traiter(db, lignes, args, RestaurationReferencesService(db))
    finally:
        db.close()


def _traiter(db, lignes, args, service):
    bilan = service.preparer(lignes)
    print(f"Liste : {args.liste} ({len(lignes)} appareils)\n")
    print(f"  À restaurer        : {len(bilan.a_faire)}")
    print(f"  dont fusions       : {len(bilan.fusions)}")
    print(f"  dont types changés : {len(bilan.types_changes)}")
    for l in bilan.types_changes:
        print(f"      {l.marque} {l.ref_apres} : {l.type_avant or '(vide)'} → {l.type_apres}")
    print(f"  Déjà faits         : {len(bilan.deja_faites)}")
    print(f"  Ignorés            : {len(bilan.ignorees)}")
    for l, raison in bilan.ignorees[:20]:
        print(f"      id {l.id} {l.ref_apres} : {raison}")

    if not args.ecrire:
        print("\nSimulation : rien n'a été écrit (ajouter --ecrire pour appliquer).")
        return 0
    if not bilan.a_faire:
        print("\nRien à écrire.")
        return 0
    if not args.oui:
        print("\nFermez l'application avant de continuer.")
        if input(f"Restaurer {len(bilan.a_faire)} appareil(s) ? [oui/NON] ").strip().lower() != "oui":
            print("Abandon : rien n'a été écrit.")
            return 1

    from src.services.backup_service import BackupService
    print("\nSauvegarde de la base avant écriture…")
    copie = BackupService(parent_window=_PorteurDeBase(db)).create_backup(
        reason="restauration_references", proteger=args.proteger)
    if not copie:
        print("ÉCHEC de la sauvegarde : abandon, rien n'a été écrit.")
        return 1
    print(f"  Copie : {copie}")

    bilan = service.executer(lignes)
    if not bilan.ecrit:
        print("ÉCHEC de l'écriture (voir les journaux) : la base n'a pas été modifiée.")
        return 1
    print(f"\nÉcrit : {len(bilan.a_faire)} appareils restaurés, {len(bilan.fusions)} doublons fusionnés.")
    print(f"Appareils : {bilan.nb_appareils_avant} → {bilan.nb_appareils_apres}")
    if not bilan.comptage_conforme:
        print(f"ÉCART de comptage. Restaurer la sauvegarde si besoin : {copie}")
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
