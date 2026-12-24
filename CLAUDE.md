# Instructions projet : 1001pieces_autofill

Langue : français pour les commentaires, messages utilisateur et noms de variables métier.

## Architecture
- Point d'entrée : `run.py` → `src/ui/main_refactored.py::main()`
- Base de données : `data/appareils.db` (SQLite)
- Logs : `data/logs/` (créé automatiquement au premier lancement)
- Fichiers PDF de test : `tests/fixtures/pdf_samples/`
- Supersession des pièces : `docs/cdc_supersession_pieces.md`

## Conventions
- Un nouveau service hérite de `BaseService` (`src/services/`) ; une partie des anciens ne le fait pas, ne pas les convertir sans demande
- Les dialogues utilisent `show()` + callbacks, jamais `exec_()` (évite le freeze macOS) ; `exec_()` reste normal pour un `QMenu` ou un `QDrag`
- L'édition des cellules du tableau est sauvegardée par `EventDrivenSaveService`, jamais directement sur le DB manager
- Les constantes sont centralisées dans `src/core/constants.py`
- Toute évolution visible complète le Guide `docs/guide_utilisation.html` dans la même PR (section concernée + ligne « Nouveautés », sous l'en-tête « En préparation »)

## Version (depuis le 2026-10-29)
- `Config.VERSION` (`src/core/config.py`) ne change **que lorsque l'utilisateur décide de livrer**, jamais dans une PR ordinaire.
- Entre deux livraisons, les lignes « Nouveautés » du Guide s'accumulent sous « En préparation » ; pas de « (vX.Y.Z) » dans les commits ni les titres de PR.
- Livraison (« on livre ») : un seul numéro proposé à l'utilisateur, « En préparation » renommé en ce numéro, bump de `Config.VERSION`, entrée `## [X.Y.Z]` ajoutée en tête de `CHANGELOG.md` (une section par PR livrée), dans une PR dédiée.
- Correctif urgent : demander à l'utilisateur s'il veut livrer tout de suite.

## Flags de configuration clés (`src/core/config.py`)
- `Config.SEARCH_PIECES_ONLY = True` : recherche sur `pieces.ref_piece` uniquement ; l'index FTS5 (`Config.USE_FTS5 = True`) est alors inutilisé
- Reconstruire l'index FTS5 : menu Outils → « Index de recherche FTS5 » → « Construire l'index »

## Dette technique connue
- **Import Excel (.xlsx/.xls) et JSON non implémentés** dans `ImportExportService._safe_process_import_file` : seuls CSV et PDF sont supportés. Les autres formats loguent un avertissement et sont ignorés (pas d'erreur bloquante). À implémenter si le besoin se confirme.

## Outils
- GitHub CLI : `~/bin/gh`
- Lancement app : `python3 run.py` ou double-clic `1001pieces_autofill.command`
- Graphe Codebase-Memory : pour les appels en chaîne et l'impact d'un changement ; sinon, recherche et lecture classiques, moins coûteuses
