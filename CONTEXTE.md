# CONTEXTE.md — relecture_bridge

## Rappels de maintenance documentaire

- Toute issue qui modifie le comportement de `relecture_web` (nouveau
  badge, nouvelle action, nouveau cas de diagnostic, changement de
  garde-fou, etc.) doit vérifier si `RELECTURE_WEB_DOC.md` doit être mise
  à jour en conséquence, et le faire si besoin.
- Ce dépôt a deux rôles distincts : dépôt source de `relecture_web` (code,
  tests, `RELECTURE_WEB_DOC.md`) et dossier racine de la zone d'export
  passive (`<projet>/Non_Lu/` puis `Traités/`) alimentée par le hook
  `post-commit` des autres projets — voir `docs/contexte/zone_export.md`
  avant de toucher à l'un ou l'autre rôle.

## Index des fichiers de domaine

- `docs/contexte/zone_export.md` — à lire avant de toucher à la zone
  d'export (`Non_Lu/`, `Traités/`), au hook `post-commit` ou à la commande
  `traite`.
