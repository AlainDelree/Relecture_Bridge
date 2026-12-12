# Domaine : zone_export

À lire avant de toucher à la zone d'export passive (dossiers `Non_Lu/` et
`Traités/` de chaque projet), au hook `post-commit` ou à la commande
`traite`.

## Nature de la zone

Ce dépôt a un second rôle en plus d'héberger le code source de
`relecture_web` : il sert de dossier racine à une zone d'export passive,
peuplée par un hook git `post-commit` installé dans chacun des autres
projets Bridge_Agent (liste à jour : BRIDGE_AGENT_DOC.md §2), pas dans ce
dépôt lui-même. Les sous-dossiers `<projet>/Non_Lu/` et `<projet>/Traités/`
ne contiennent donc jamais de code source : seulement des exports de
lecture.

## Fichiers produits par le hook

À chaque commit sur un projet surveillé, le hook dépose dans
`<projet>/Non_Lu/` :

- `<hash>_<message>.diff` — le diff complet du commit (équivalent `git show`) ;
- `<hash>_<message>_resume.md` — un résumé de relecture fonctionnelle en
  trois sections (nature du changement / intention probable / points
  d'attention), généré via le CLI Claude Code.

Le hash court figure seul sur la toute première ligne du `.diff`, pour
rester facilement sélectionnable en double-clic. D'anciens fichiers
`_annote.md` (explications pédagogiques insérées au-dessus des lignes
structurelles du diff) peuvent subsister dans `Non_Lu/` ou `Traités/` :
c'est l'ancien format produit avant le passage au résumé fonctionnel,
toujours reconnu par `traite`, mais plus généré par le hook actuel.

Le hook lui-même, installé par `installer.sh`, et le script de résumé ne
font pas partie du code applicatif de `relecture_web` : ils ne sont ni
modifiés ni appelés par celui-ci.

## Flux de relecture et commande `traite`

Alain parcourt les fichiers de `Non_Lu/`, demande au besoin des
explications, puis marque un commit comme lu et validé avec `traite
<hash>` (ou `traite <hash_debut> <hash_fin>` pour une plage) : cette
commande déplace les fichiers correspondants vers `Traités/` sans rien
supprimer ni modifier. `Non_Lu/` ne contient donc à tout instant que ce
qui reste à relire. Cette commande ne concerne que cette zone d'export —
elle n'agit jamais sur le code source de `relecture_web`.
