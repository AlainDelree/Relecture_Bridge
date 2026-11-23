## Issue #135 — 2026-11-23

- `relecture_web/push_arriere_plan.py` : nouveau champ optionnel
  `duree_dernier_push_abouti_s` dans l'état persistant — reporté AVANT le
  remplacement de l'entrée au lancement d'un push
  (`_duree_dernier_push_abouti_reportee`) : calculé depuis les horodatages
  d'un push ABOUTI qui vient d'être remplacé, sinon simplement reporté
  depuis l'ancienne entrée (refus/interruption/indétermination ne mettent
  JAMAIS cette valeur à jour avec leur propre durée). Nouvelles fonctions
  `duree_secondes_valide` (dégradation prudente — rejette absent, non
  numérique, booléen, négatif, NaN/infini), `formater_duree` (point de
  mise en forme unique côté Python : « 45 s » / « 1 min 05 s » / « 1 h 02
  min 05 s »), `duree_totale` (durée `fin` moins `debut` d'une entrée
  terminée) et `duree_dernier_push_abouti` (lecture défensive du nouveau
  champ). `entete_copie`/`contenu_copie` affichent désormais aussi la
  durée totale quand elle est disponible. `_CHAMPS_COPIE_PUBLIC` expose
  en plus `debut` (nécessaire au calcul de cette durée côté fenêtre de
  résultat globale pour un succès).
- `relecture_web/app.py` : `projet_route` précalcule `duree_dernier_push_
  abouti_formatee` et `duree_totale_formatee` sur `dernier_push` (même
  principe que `contenu_copie`, déjà précalculé) — affichage seulement,
  jamais écrit dans l'état persistant.
- `relecture_web/templates/projet.html` : pendant un push en cours, la
  durée du dernier push abouti du projet s'affiche à côté du compteur
  (« durée du dernier push abouti : 1 min 23 s », ou « aucune durée
  précédente connue » si rien n'est exploitable), avec une info-bulle
  précisant qu'il s'agit de la durée TOTALE du push (crochet de tests
  compris), pas du seul crochet. Une fois le push terminé, la ligne des
  horaires affiche aussi la durée totale à côté des horodatages bruts. Le
  compteur en cours et l'indicateur « ... en cours... Ns » du push
  synchrone (issue #49) passent par la nouvelle fonction JS unique
  `formaterDureeSecondes` plutôt que d'afficher les secondes brutes.
- `relecture_web/templates/base.html` : `formaterDureeSecondes` (format
  unifié côté navigateur, identique à `formater_duree` côté Python),
  définie dans `<head>` pour être disponible dès le premier affichage.
  Fenêtre de résultat globale (`#modal-resultat-push`) : nouvelle ligne de
  durée totale (nouvel élément `#modal-resultat-push-duree`), pour tout
  état disposant de `debut`/`fin` — y compris un succès, via le champ
  `debut` désormais renvoyé par `GET /push/<nom_projet>/sortie_pousse`.
- `relecture_web/static/style.css` : styles de la nouvelle ligne de durée
  précédente (panneau) et de la ligne de durée (fenêtre de résultat
  globale).
- Tests ajoutés dans `relecture_web/test_duree_push.py` (format aux
  frontières — 0 s/59 s/60 s/3599 s/3600 s et un cas heures+minutes+
  secondes —, validation des valeurs aberrantes, report de la durée au
  lancement dans les trois cas — abouti/refusé-interrompu/aucune entrée —,
  fichier d'état antérieur à l'issue sans le champ, et affichage du
  panneau pendant un push en cours). `test_affichage_global_push.py` et
  `test_bouton_grise_confirmation_en_cours.py` adaptés au nouveau champ
  `debut` exposé par la route dédiée et au nouveau format de l'indicateur
  « ... en cours... Ns ».
- `RELECTURE_WEB_DOC.md` (§13) : nouvelle sous-section « Durée du dernier
  push abouti et format unifié des durées », et mise à jour des
  paragraphes « État persistant » et « Affichage sur la page du projet »
  pour mentionner le nouveau champ et le format unifié.

Hors périmètre, inchangé par cette issue : le moteur du push (délai,
groupe de processus, verrou du projet, nettoyage automatique), les cinq
états et leurs libellés, les données du sondage global (`GET /push/etat`)
et la barre latérale, toute barre de progression ou estimation du temps
restant, et les autres actions.
