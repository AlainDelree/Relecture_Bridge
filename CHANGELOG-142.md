## Issue #142 — 2026-12-25

- `relecture_web/templates/base.html` : la détection du succès d'un push
  (transition « en_cours → absent » au sondage `GET /push/etat`) survit
  désormais à un rechargement complet de la page grâce à une mémoire
  `sessionStorage` (propre à l'onglet, disparaît à sa fermeture, consommée
  une seule fois) des projets vus « en_cours ». Corrige le cas où Alain
  restait sur la page du projet qui vient d'être poussé : le rechargement
  automatique toutes les 4 secondes de `templates/projet.html` pendant un
  push en cours réinitialisait jusqu'ici cette mémoire au moment même où
  le push aboutissait, empêchant le ✅ du titre de l'onglet et la fenêtre
  verte « Poussé » de se déclencher (fonctionnait déjà normalement sur les
  autres pages, jamais rechargées). Aucun changement côté serveur, dans la
  route de sondage, ni dans les actions git.
- `RELECTURE_WEB_DOC.md` : nouveau paragraphe « Détection du succès à
  travers un rechargement de page » dans la section « Affichage global sur
  toutes les pages », et complément du paragraphe « Titre de l'onglet ».
- `relecture_web/test_affichage_global_push.py` : mise à jour du
  commentaire d'en-tête pour mentionner ce mécanisme, purement côté
  navigateur et non couvert par les tests Python existants (aucun
  framework de test navigateur dans ce dépôt, voir #107).
