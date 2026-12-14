"""Branchement EveryParts : envoi des compatibilités par l'API (src/utils/everyparts/).

- `client` : accès à l'API (jeton, enveloppe, quota mensuel) ;
- `base` : base locale `data/everyparts.db` (référentiel des modèles, file d'attente, appels) ;
- `rapprochement` : appareils de l'outil → modèles EveryParts ;
- `envoi` : mise en file d'une fiche et envoi groupé de la file.

Sans Qt : la fenêtre est dans src/ui/everyparts_dialog.py.
"""
