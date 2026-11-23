## Issue #136 — 2026-11-23

- `relecture_web/git_info.py` : nouvelle fonction `symboles_sidebar_
  projet(projet)` — calcule les deux symboles de la barre latérale
  (« worktree non fusionné », « à pousser ») à partir des seuls champs
  déjà présents dans `projet["worktrees"]` (remplis par
  `charger_etat_projet`, lui-même déjà appelé pour chaque projet local
  par `collect_etat_projets_legers`, déjà utilisée par la barre latérale
  depuis l'issue #44/#109) — AUCUNE commande git supplémentaire. « worktree
  non fusionné » reprend `worktree["merge_ok"]` (même notion que le badge
  « fusionnée » de la section 4, `est_branche_mergee` contre `branche_
  cible_comparaison`, même tolérance multi-cibles), jamais pour le
  worktree principal ni pour une branche détachée. « à pousser » reprend
  `worktree["commits"]` (même source que le badge « N commit(s) en
  attente (push) », `get_commits_en_attente`) — une branche sans amont
  (`commits == []`, erreur "aucune branche amont configurée") n'allume
  jamais ce symbole. Ne lève jamais d'exception (forme de donnée
  inattendue -> aucun symbole pour ce projet uniquement).
- `relecture_web/app.py` : `injecter_barre_laterale` (context processor
  de la barre latérale) ajoute une clé `symboles` par projet de
  `projets_sidebar`, calculée via `symboles_sidebar_projet` seulement pour
  un projet au statut `"ok"` (jamais pour un projet distant du PC fixe
  CCW resté à `"distant_a_charger"` dans la liste légère, ni pour un
  projet introuvable/injoignable/sans dépôt git — donc jamais de
  connexion SSH déclenchée par cette barre pour ces symboles).
- `relecture_web/templates/base.html` : affiche, à droite du nom de
  chaque projet qui a un symbole à signaler, 🔀 (« worktree non
  fusionné ») et/ou ⬆️ (« à pousser »), chacun avec `title`/`aria-label`
  explicite portant le nombre concerné (ex. « 2 worktrees non
  fusionnés », « 3 commits en attente de push sur master ») — ce nombre
  n'apparaît jamais à côté du symbole lui-même. Entrée strictement
  inchangée pour un projet sans objet à signaler.
- `relecture_web/static/style.css` : nouvelle classe `.symbole-sidebar-
  etat` (statique, après le nom, distincte de `.pastille-couleur` et de
  `.indicateur-push-en-cours`).
- `relecture_web/test_symboles_sidebar_worktree_push.py` (nouveau) : 25
  tests — fonction pure (`symboles_sidebar_projet` sur des dictionnaires
  fabriqués à la main : présence/absence, pluriel, exclusions worktree
  principal/branche détachée/branche sans amont, plusieurs branches à
  pousser, robustesse sur données malformées) et intégration (vrais
  dépôts git jetables + client Flask : worktree fusionné/non fusionné,
  projet à plusieurs cibles configurées, commits en avance sur l'amont,
  branche sans amont, projet distant — aucun symbole ET zéro appel SSH,
  échec de calcul sans casser le rendu de la page, fraîcheur après une
  action de `relecture_web` et après une modification git faite
  directement en terminal hors `relecture_web`, y compris un push simulé
  par avance de la référence distante).
- `RELECTURE_WEB_DOC.md`, section 2 : le paragraphe qui décrivait la
  barre latérale comme « volontairement minimale, sans compteur ni
  badge » est corrigé — documente le renversement, le sens de chacun des
  deux symboles, ce qui est exclu, la mesure de coût (aucune commande git
  ajoutée, aucun cache nécessaire) et le fait que l'affichage n'est pas
  mis à jour en direct. Section 4 : deux renvois croisés ajoutés vers ces
  symboles depuis les badges « fusionnée » et « N commit(s) en attente
  (push) » dont ils reprennent exactement la source.

Mesure de coût (voir compte rendu de clôture de l'issue pour le détail) :
sur 8 projets locaux réalistes (deux worktrees secondaires chacun), le
temps de rendu de la page d'accueil (qui calcule la barre latérale pour
TOUS les projets) n'est pas mesurablement affecté par l'ajout de ces deux
symboles — l'appel pur Python `symboles_sidebar_projet` coûte de l'ordre
de 1 à 2 microsecondes par projet, négligeable face aux commandes git déjà
exécutées par `charger_etat_projet` pour cette même barre latérale depuis
l'issue #44/#109. Aucune mise en cache n'a donc été ajoutée.
