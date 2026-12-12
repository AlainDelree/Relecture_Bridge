## Issue #139 — 2026-12-12

- `relecture_web/git_info.py` : `get_worktrees` capture désormais aussi la
  ligne `prunable [<raison>]` du format `git worktree list --porcelain`
  (deux nouvelles clés par worktree : `prunable` (bool), `prunable_raison`
  — le texte donné par git, ou `None`). `charger_etat_projet` ajoute une
  clé `dossier_disparu` par worktree (`os.path.isdir` sur son chemin,
  jamais testé pour un projet distant du PC fixe CCW — chemin Windows) et,
  quand elle est vraie, ne lance plus AUCUNE commande git ciblant ce
  chemin (`get_commits_en_attente` sauté, remplacé par un résultat vide
  avec `erreur: "dossier introuvable"`) : une entrée `prunable` dont le
  dossier a été supprimé à la main (résidu d'une copie temporaire d'un
  crochet `pre-push`, cas réel constaté sur Rummikub) ne produit donc plus
  ni erreur ni lenteur à l'affichage.
- `relecture_web/app.py` : nouvelle clé `projet["worktrees_sans_branche"]`
  (route `/projet/<nom_projet>`) — tous les worktrees secondaires sans
  branche (`branch` absent, donc jamais le worktree principal), déjà
  comptés par le badge `🌿 N worktree(s)` de la page Projets
  (`nb_worktrees_secondaires` dans `index()`, logique inchangée) mais
  jusqu'ici absents de `worktree_par_branche` et donc invisibles sur la
  page du projet.
- `relecture_web/templates/projet.html` : nouvelle section « Worktrees
  sans branche (HEAD détachée) » après la liste des branches — pour
  chacun, son chemin complet (bouton « Copier »), le badge texte `HEAD
  détachée`, et, si git le signale, un second badge `prunable (dossier
  introuvable)` suivi de la raison donnée par git, avec une info-bulle
  expliquant qu'il s'agit d'une entrée résiduelle nettoyable par `git
  worktree prune`. Affichage seulement : aucun bouton, aucune commande
  git d'écriture, le sens repose sur le texte (jamais la seule couleur).
- `relecture_web/templates/index.html` : l'info-bulle du badge `🌿 N
  worktree(s)` précise désormais que le total inclut les worktrees sans
  branche — comportement du badge lui-même inchangé.
- `relecture_web/static/style.css` : nouvelles classes
  `.liste-worktrees-sans-branche`, `.ligne-worktree-sans-branche`,
  `.chemin-worktree` (même habillage que `.ligne-branche`, sans lien
  cliquable).
- `relecture_web/test_worktrees_sans_branche.py` (nouveau) : 12 tests —
  parsing de `get_worktrees` (worktree avec branche inchangé, worktree
  détaché sans branche, worktree détaché devenu `prunable` après
  suppression manuelle de son dossier, dossier principal jamais
  `prunable`) ; `charger_etat_projet` (`dossier_disparu` correct dans les
  deux cas, et vérification explicite — en espionnant `git_info.
  _lancer_git` — qu'aucune commande git ne cible le chemin disparu) ;
  intégration via le client de test Flask (badge de la page Projets qui
  compte le worktree détaché et dont l'info-bulle mentionne « sans
  branche », page du projet qui affiche son chemin et « HEAD détachée »,
  puis « prunable (dossier introuvable) » une fois son dossier supprimé,
  aucune commande d'action d'écriture proposée sur ces lignes, section
  absente quand il n'y a aucun worktree sans branche).
- `RELECTURE_WEB_DOC.md` : section 2 (badge `🌿`, nouvelle section de la
  page du projet) et section 4 (nouveau paragraphe détaillant la section
  « Worktrees sans branche », le garde-fou `dossier_disparu`, et le cas
  réel qui a motivé cette issue) mises à jour.

Hors périmètre (explicitement exclu par l'issue) : le crochet `pre-push`
lui-même n'a pas été modifié — cette issue ne fait qu'afficher correctement
les résidus qu'il peut laisser, jamais les nettoyer automatiquement.
