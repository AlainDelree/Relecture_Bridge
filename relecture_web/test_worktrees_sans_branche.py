#!/usr/bin/env python3
"""Tests de l'issue #139 : un worktree sans branche (HEAD détachée) compté
par le badge `🌿 N worktree(s)` de la page Projets (`index()`, voir
`app.py`) doit aussi apparaître sur la page du projet
(`/projet/<nom_projet>`) — avant cette issue, un tel worktree restait
invisible, puisque la page du projet ne rattachait un worktree qu'à une
branche (`git_info.get_worktrees` ne renvoie `branch: None` que pour une
entrée détachée, exclue de `worktree_par_branche` dans `app.py`).

Trois volets :
- `GetWorktreesParsingTestCase` : `git_info.get_worktrees` sur un vrai
  dépôt jetable, lecture seule, pour vérifier le parsing des lignes
  `detached`/`prunable` du format `--porcelain` (y compris l'entrée
  `prunable` que git ajoute une fois le dossier du worktree supprimé à la
  main — cas réel constaté sur Rummikub, résidu du crochet `pre-push` qui
  teste une copie temporaire).
- `ChargerEtatProjetTestCase` : `git_info.charger_etat_projet` sur le même
  genre de dépôt — vérifie `dossier_disparu` et, point explicitement
  demandé par l'issue, qu'AUCUNE commande git n'est lancée avec le chemin
  disparu comme répertoire cible (pas d'erreur ni de lenteur à l'affichage
  pour une entrée `prunable` dont le dossier n'existe plus).
- `PageProjetIntegrationTestCase` : rendu réel via le client de test Flask
  (même pattern que `test_symboles_sidebar_worktree_push.py`) — le badge de
  la page Projets et la nouvelle section de la page du projet doivent
  concorder, sans jamais proposer d'action d'écriture sur ces lignes.

Pas de framework de test externe dans ce dépôt (voir #107) : fichier
`unittest` autonome (stdlib uniquement), lançable par
`python3 -m unittest relecture_web.test_worktrees_sans_branche -v` depuis
la racine du dépôt, ou directement
`python3 relecture_web/test_worktrees_sans_branche.py`."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app as app_module  # noqa: E402  (après l'ajustement de sys.path ci-dessus)
import git_info  # noqa: E402


def _init_depot_git_local(chemin, branche="master"):
    os.makedirs(chemin, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", "-b", branche], cwd=chemin, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=chemin, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=chemin, check=True)
    with open(os.path.join(chemin, "fichier.txt"), "w", encoding="utf-8") as f:
        f.write("contenu\n")
    subprocess.run(["git", "add", "fichier.txt"], cwd=chemin, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "initial"], cwd=chemin, check=True)


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class GetWorktreesParsingTestCase(unittest.TestCase):
    """`git_info.get_worktrees` sur un vrai dépôt jetable — aucun mock,
    comportement réel de `git worktree list --porcelain`."""

    def setUp(self):
        self.scratch = tempfile.mkdtemp(prefix="relecture_bridge_test_wt_sans_branche_")
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.repertoire = os.path.join(self.scratch, "depot")
        _init_depot_git_local(self.repertoire)

    def test_worktree_avec_branche_inchange(self):
        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)

        worktrees = git_info.get_worktrees(self.repertoire)
        wt = next(w for w in worktrees if w["path"] == chemin_worktree)
        self.assertEqual(wt["branch"], "feature")
        self.assertFalse(wt["detache"])
        self.assertFalse(wt["prunable"])
        self.assertIsNone(wt["prunable_raison"])

    def test_worktree_detache_sans_branche(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)

        worktrees = git_info.get_worktrees(self.repertoire)
        wt = next(w for w in worktrees if w["path"] == chemin_worktree)
        self.assertIsNone(wt["branch"])
        self.assertTrue(wt["detache"])
        self.assertFalse(wt["prunable"])

    def test_worktree_detache_dossier_supprime_devient_prunable(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)
        shutil.rmtree(chemin_worktree)

        worktrees = git_info.get_worktrees(self.repertoire)
        wt = next(w for w in worktrees if w["path"] == chemin_worktree)
        self.assertIsNone(wt["branch"])
        self.assertTrue(wt["detache"])
        self.assertTrue(wt["prunable"])
        self.assertIsNotNone(wt["prunable_raison"])

    def test_dossier_principal_jamais_prunable(self):
        worktrees = git_info.get_worktrees(self.repertoire)
        wt = next(w for w in worktrees if os.path.realpath(w["path"]) == os.path.realpath(self.repertoire))
        self.assertFalse(wt["prunable"])
        self.assertIsNotNone(wt["branch"])


class ChargerEtatProjetTestCase(unittest.TestCase):
    """`git_info.charger_etat_projet` : `dossier_disparu` et le garde-fou
    « aucune commande git sur un chemin disparu » (point explicite de
    l'issue #139)."""

    def setUp(self):
        self.scratch = tempfile.mkdtemp(prefix="relecture_bridge_test_wt_sans_branche_")
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.repertoire = os.path.join(self.scratch, "depot")
        _init_depot_git_local(self.repertoire)
        self.projet = {
            "nom": "depot", "depot": "depot", "repertoire": self.repertoire,
            "couleur": None, "couleur_texte": None,
        }

        original_charger_branches_cibles = git_info.charger_branches_cibles
        git_info.charger_branches_cibles = lambda: {}
        self.addCleanup(setattr, git_info, "charger_branches_cibles", original_charger_branches_cibles)

    def test_worktree_detache_dossier_present_non_marque_disparu(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)

        entree = git_info.charger_etat_projet(self.projet)
        wt = next(w for w in entree["worktrees"] if w["path"] == chemin_worktree)
        self.assertFalse(wt["dossier_disparu"])
        self.assertFalse(wt["est_worktree_principal"])
        self.assertIsNone(wt["commande_merge"])
        self.assertIsNone(wt["commande_suppression"])

    def test_worktree_detache_dossier_supprime_marque_disparu_sans_erreur(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)
        shutil.rmtree(chemin_worktree)

        entree = git_info.charger_etat_projet(self.projet)
        wt = next(w for w in entree["worktrees"] if w["path"] == chemin_worktree)
        self.assertTrue(wt["prunable"])
        self.assertTrue(wt["dossier_disparu"])
        self.assertEqual(wt["commits"], [])
        self.assertEqual(wt["erreur"], "dossier introuvable")
        # Aucune action d'écriture n'est jamais proposée sur un worktree
        # sans branche, prunable ou pas (déjà garanti par `worktree["branch"]`
        # falsy dans `peut_agir`, revérifié explicitement ici).
        self.assertIsNone(wt["commande_merge"])
        self.assertIsNone(wt["commande_suppression"])
        self.assertFalse(wt["merge_ok"])

    def test_aucune_commande_git_ciblant_le_dossier_disparu(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)
        shutil.rmtree(chemin_worktree)

        repertoires_appeles = []
        original_lancer_git = git_info._lancer_git

        def _lancer_git_espion(repertoire, *args, **kwargs):
            repertoires_appeles.append(repertoire)
            return original_lancer_git(repertoire, *args, **kwargs)

        git_info._lancer_git = _lancer_git_espion
        self.addCleanup(setattr, git_info, "_lancer_git", original_lancer_git)

        git_info.charger_etat_projet(self.projet)

        self.assertNotIn(chemin_worktree, repertoires_appeles)


class PageProjetIntegrationTestCase(unittest.TestCase):
    """Rendu réel des pages Projets et « branches d'un projet » via le
    client de test Flask — même pattern que
    `test_symboles_sidebar_worktree_push.py`."""

    def setUp(self):
        self.scratch = tempfile.mkdtemp(prefix="relecture_bridge_test_wt_sans_branche_")
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.repertoire = os.path.join(self.scratch, "projet_local")
        _init_depot_git_local(self.repertoire)

        self.projets = [{
            "nom": "projet_local", "depot": "projet_local",
            "repertoire": self.repertoire, "couleur": None, "couleur_texte": None,
        }]

        self._originaux = {
            "fetch_projets": git_info.fetch_projets,
            "charger_branches_cibles": git_info.charger_branches_cibles,
        }
        git_info.fetch_projets = lambda: self.projets
        git_info.charger_branches_cibles = lambda: {}
        self.addCleanup(self._restaurer_git_info)

        app_module.app.config["TESTING"] = True
        app_module.app.config["MDP_EXIGE"] = False
        self.client = app_module.app.test_client()

    def _restaurer_git_info(self):
        for nom, original in self._originaux.items():
            setattr(git_info, nom, original)

    def test_badge_index_compte_le_worktree_detache(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)

        reponse = self.client.get("/")
        self.assertEqual(reponse.status_code, 200)
        texte = reponse.get_data(as_text=True)
        self.assertIn("🌿 1 worktree", texte)
        # L'info-bulle précise que le total inclut les worktrees sans branche.
        self.assertIn("sans branche", texte)

    def test_page_projet_affiche_le_worktree_detache(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)

        reponse = self.client.get("/projet/projet_local")
        self.assertEqual(reponse.status_code, 200)
        texte = reponse.get_data(as_text=True)
        self.assertIn(chemin_worktree, texte)
        self.assertIn("HEAD détachée", texte)
        self.assertNotIn("prunable", texte)

    def test_page_projet_affiche_prunable_dossier_introuvable(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)
        shutil.rmtree(chemin_worktree)

        reponse = self.client.get("/projet/projet_local")
        self.assertEqual(reponse.status_code, 200)
        texte = reponse.get_data(as_text=True)
        self.assertIn(chemin_worktree, texte)
        self.assertIn("HEAD détachée", texte)
        self.assertIn("prunable", texte)
        self.assertIn("dossier introuvable", texte)

    def test_page_projet_aucune_action_ecriture_sur_worktree_sans_branche(self):
        chemin_worktree = os.path.join(self.scratch, "wt_detache")
        _git("worktree", "add", "--detach", chemin_worktree, "HEAD", cwd=self.repertoire)
        shutil.rmtree(chemin_worktree)

        reponse = self.client.get("/projet/projet_local")
        texte = reponse.get_data(as_text=True)
        # Aucune commande git de ce worktree ne doit être proposée nulle
        # part dans la page (section affichage seulement).
        self.assertNotIn(f"worktree remove {chemin_worktree}", texte)
        self.assertNotIn(f"merge {chemin_worktree}", texte)

    def test_page_projet_sans_worktree_sans_branche_section_absente(self):
        reponse = self.client.get("/projet/projet_local")
        texte = reponse.get_data(as_text=True)
        self.assertNotIn("Worktrees sans branche", texte)


if __name__ == "__main__":
    unittest.main()
