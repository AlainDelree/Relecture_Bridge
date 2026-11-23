#!/usr/bin/env python3
"""Tests de l'issue #136 : deux symboles dans la barre latérale gauche
(présente sur toutes les pages), à droite du nom de chaque projet local
chargé normalement — « worktree non fusionné » (🔀) et « à pousser » (⬆️).

Les deux symboles sont calculés par `git_info.symboles_sidebar_projet`, qui
ne relit QUE des champs déjà calculés par `git_info.charger_etat_projet`
(appelée pour chaque projet local par `collect_etat_projets_legers`, déjà
utilisée par la barre latérale via `app._charger_projets` depuis l'issue
#44/#109) — AUCUNE commande git supplémentaire n'est lancée pour ces
symboles : voir la mesure de coût rapportée dans le compte rendu de
l'issue. C'est pourquoi ce fichier ne met en place aucun mécanisme de
cache à invalider : sans commande git ajoutée, il n'y a rien à mettre en
cache, et les tests d'« invalidation » ci-dessous vérifient simplement
qu'un changement (via relecture_web ou en terminal) est visible dès la
page suivante, sans jamais nécessiter de geste explicite.

Deux familles de tests :
- `SymbolesSidebarFonctionPureTestCase` : `git_info.symboles_sidebar_projet`
  appelée directement sur des dictionnaires `projet` fabriqués à la main
  (aucun git réel) — couvre la logique de sélection/pluriel/robustesse.
- `SymbolesSidebarIntegrationTestCase` (et sous-classes) : vrais petits
  dépôts git jetables dans un dossier temporaire, servis via le client de
  test Flask (même pattern que `test_chargement_a_la_demande_distant.py`)
  — couvre le rendu réel de la barre latérale, les projets à plusieurs
  cibles, les projets distants (jamais de SSH), et la fraîcheur après une
  action de relecture_web ou un changement fait directement en terminal.

Pas de framework de test externe dans ce dépôt (voir #107) : fichier
`unittest` autonome (stdlib uniquement), lançable par
`python3 -m unittest relecture_web.test_symboles_sidebar_worktree_push -v`
depuis la racine du dépôt, ou directement
`python3 relecture_web/test_symboles_sidebar_worktree_push.py`."""

import os
import subprocess
import sys
import shutil
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app as app_module  # noqa: E402  (après l'ajustement de sys.path ci-dessus)
import git_info  # noqa: E402


class SymbolesSidebarFonctionPureTestCase(unittest.TestCase):
    """`git_info.symboles_sidebar_projet` appelée directement sur des
    dictionnaires `projet` fabriqués à la main — aucun git réel, ne teste
    que la logique de sélection/formatage/robustesse."""

    def test_worktree_non_fusionne_present(self):
        projet = {"worktrees": [
            {"branch": "feature", "est_worktree_principal": False, "merge_ok": False, "commits": []},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNotNone(resultat["worktree_non_fusionne"])
        self.assertEqual(resultat["worktree_non_fusionne"]["nombre"], 1)
        self.assertIn("1 worktree non fusionné", resultat["worktree_non_fusionne"]["titre"])
        self.assertIsNone(resultat["a_pousser"])

    def test_worktree_fusionne_aucun_symbole(self):
        projet = {"worktrees": [
            {"branch": "feature", "est_worktree_principal": False, "merge_ok": True, "commits": []},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNone(resultat["worktree_non_fusionne"])

    def test_worktree_principal_jamais_compte(self):
        # Le dossier principal n'est jamais compté comme « worktree non
        # fusionné », même s'il n'est (par construction) jamais fusionné
        # dans lui-même.
        projet = {"worktrees": [
            {"branch": "master", "est_worktree_principal": True, "merge_ok": False, "commits": []},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNone(resultat["worktree_non_fusionne"])

    def test_worktree_sans_branche_jamais_compte(self):
        # HEAD détachée (branch=None) : rien à qualifier de « fusionné » ou
        # non, donc jamais compté.
        projet = {"worktrees": [
            {"branch": None, "est_worktree_principal": False, "merge_ok": False, "commits": []},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNone(resultat["worktree_non_fusionne"])

    def test_pluriel_worktrees_non_fusionnes(self):
        projet = {"worktrees": [
            {"branch": "a", "est_worktree_principal": False, "merge_ok": False, "commits": []},
            {"branch": "b", "est_worktree_principal": False, "merge_ok": False, "commits": []},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertEqual(resultat["worktree_non_fusionne"]["nombre"], 2)
        self.assertIn("2 worktrees non fusionnés", resultat["worktree_non_fusionne"]["titre"])

    def test_a_pousser_present_une_branche(self):
        projet = {"worktrees": [
            {"branch": "master", "est_worktree_principal": True, "merge_ok": False,
             "commits": ["abc1234 un commit"]},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNotNone(resultat["a_pousser"])
        self.assertEqual(resultat["a_pousser"]["nombre"], 1)
        self.assertIn("1 commit en attente de push sur master", resultat["a_pousser"]["titre"])

    def test_a_pousser_absent_sans_commits(self):
        projet = {"worktrees": [
            {"branch": "master", "est_worktree_principal": True, "merge_ok": False, "commits": []},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNone(resultat["a_pousser"])

    def test_a_pousser_branche_sans_amont_jamais_allumee(self):
        # `get_commits_en_attente` renvoie commits=[] (avec une erreur
        # "aucune branche amont configurée") pour une branche sans amont —
        # ce symbole ne doit donc jamais s'allumer dans ce cas.
        projet = {"worktrees": [
            {"branch": "feature-sans-amont", "est_worktree_principal": False, "merge_ok": False,
             "commits": [], "amont": None, "erreur": "aucune branche amont configurée"},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertIsNone(resultat["a_pousser"])

    def test_a_pousser_plusieurs_branches(self):
        projet = {"worktrees": [
            {"branch": "master", "est_worktree_principal": True, "merge_ok": False,
             "commits": ["h1", "h2"]},
            {"branch": "feature", "est_worktree_principal": False, "merge_ok": False,
             "commits": ["h3"]},
        ]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertEqual(resultat["a_pousser"]["nombre"], 3)
        self.assertIn("3 commits en attente de push sur 2 branches", resultat["a_pousser"]["titre"])

    def test_aucun_worktree_aucun_symbole(self):
        resultat = git_info.symboles_sidebar_projet({"worktrees": []})
        self.assertIsNone(resultat["worktree_non_fusionne"])
        self.assertIsNone(resultat["a_pousser"])

    def test_cle_worktrees_absente_aucun_symbole(self):
        resultat = git_info.symboles_sidebar_projet({})
        self.assertIsNone(resultat["worktree_non_fusionne"])
        self.assertIsNone(resultat["a_pousser"])

    def test_echec_calcul_jamais_d_exception_liste_malformee(self):
        # Entrée de "worktrees" qui n'est pas un dict (forme inattendue) :
        # dégrade silencieusement plutôt que de lever (issue #136, point 2 —
        # « jamais bloquant »).
        projet = {"worktrees": ["pas-un-dict", 42, None]}
        resultat = git_info.symboles_sidebar_projet(projet)
        self.assertEqual(resultat, {"worktree_non_fusionne": None, "a_pousser": None})

    def test_echec_calcul_jamais_d_exception_projet_sans_get(self):
        class ProjetSansGet:
            pass

        resultat = git_info.symboles_sidebar_projet(ProjetSansGet())
        self.assertEqual(resultat, {"worktree_non_fusionne": None, "a_pousser": None})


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


def _commit_vide(cwd, message):
    subprocess.run(
        ["git", "commit", "--quiet", "--allow-empty", "-m", message], cwd=cwd, check=True,
    )


class BaseSymbolesSidebarIntegrationTestCase(unittest.TestCase):
    """Un seul projet local réel (« projet_local »), par défaut sans
    projet distant — chaque sous-classe/méthode façonne ses propres
    branches/worktrees/remote dans `self.repertoire`."""

    AVEC_PROJET_DISTANT = False

    def setUp(self):
        self.scratch = tempfile.mkdtemp(prefix="relecture_bridge_test_symboles_")
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)

        self.repertoire = os.path.join(self.scratch, "projet_local")
        _init_depot_git_local(self.repertoire)

        self.nom_distant = "projet_distant_ccw"
        self.chemin_windows = "C:\\CCW\\projet_distant"

        self.projets = [
            {
                "nom": "projet_local", "depot": "projet_local",
                "repertoire": self.repertoire, "couleur": None, "couleur_texte": None,
            },
        ]
        if self.AVEC_PROJET_DISTANT:
            self.projets.append({
                "nom": self.nom_distant, "depot": "projet_distant",
                "repertoire": self.chemin_windows, "couleur": None, "couleur_texte": None,
            })

        self.compteur_ssh = {"n": 0}
        self.branches_cibles = {}

        def _faux_fetch_projets():
            return self.projets

        def _faux_charger_branches_cibles():
            return self.branches_cibles

        def _faux_charger_config_ccw():
            return {"host": "utilisateur@192.0.2.1", "cle": "/chemin/factice/cle"}

        def _faux_tester_connectivite_ccw():
            self.compteur_ssh["n"] += 1
            return False, git_info.CCW_HOTE_INACCESSIBLE, "🔌 injoignable"

        self._originaux = {
            "fetch_projets": git_info.fetch_projets,
            "charger_branches_cibles": git_info.charger_branches_cibles,
            "charger_config_ccw": git_info.charger_config_ccw,
            "tester_connectivite_ccw": git_info.tester_connectivite_ccw,
        }
        git_info.fetch_projets = _faux_fetch_projets
        git_info.charger_branches_cibles = _faux_charger_branches_cibles
        git_info.charger_config_ccw = _faux_charger_config_ccw
        git_info.tester_connectivite_ccw = _faux_tester_connectivite_ccw
        self.addCleanup(self._restaurer_git_info)

        app_module.app.config["TESTING"] = True
        app_module.app.config["MDP_EXIGE"] = False
        self.client = app_module.app.test_client()

    def _restaurer_git_info(self):
        for nom, original in self._originaux.items():
            setattr(git_info, nom, original)

    def _html_sidebar(self):
        reponse = self.client.get("/")
        self.assertEqual(reponse.status_code, 200)
        return reponse.get_data(as_text=True)


class SymboleWorktreeNonFusionneTestCase(BaseSymbolesSidebarIntegrationTestCase):
    def test_worktree_non_fusionne_affiche_symbole(self):
        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)
        with open(os.path.join(chemin_worktree, "f.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        _git("add", "f.txt", cwd=chemin_worktree)
        _git("commit", "--quiet", "-m", "travail non fusionné", cwd=chemin_worktree)

        texte = self._html_sidebar()
        self.assertIn("🔀", texte)
        self.assertIn("1 worktree non fusionné", texte)
        # Le nombre n'apparaît QUE dans l'info-bulle, jamais à côté du
        # symbole dans le texte visible du nom (issue #136, point 1).
        self.assertNotIn(">projet_local 1<", texte)

    def test_worktree_fusionne_aucun_symbole(self):
        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)
        with open(os.path.join(chemin_worktree, "f.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        _git("add", "f.txt", cwd=chemin_worktree)
        _git("commit", "--quiet", "-m", "travail", cwd=chemin_worktree)
        _git("merge", "--quiet", "feature", cwd=self.repertoire)

        texte = self._html_sidebar()
        self.assertNotIn("🔀", texte)

    def test_plusieurs_cibles_fusionnee_dans_une_seule(self):
        # Projet à plusieurs cibles configurées (issue #41/#50) : la
        # branche est fusionnée dans UNE SEULE des deux cibles candidates —
        # toujours considérée fusionnée (tolérance de `est_branche_mergee`),
        # donc aucun symbole, comme le badge « fusionnée » de la page
        # projet (section 4).
        _git("branch", "cible_secondaire", cwd=self.repertoire)
        self.branches_cibles = {"projet_local": ["master", "cible_secondaire"]}

        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)
        with open(os.path.join(chemin_worktree, "f.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        _git("add", "f.txt", cwd=chemin_worktree)
        _git("commit", "--quiet", "-m", "travail", cwd=chemin_worktree)
        # Fusionnée dans "master" (une des deux cibles), jamais dans
        # "cible_secondaire".
        _git("merge", "--quiet", "feature", cwd=self.repertoire)

        texte = self._html_sidebar()
        self.assertNotIn("🔀", texte)

    def test_plusieurs_cibles_non_fusionnee_dans_aucune(self):
        _git("branch", "cible_secondaire", cwd=self.repertoire)
        self.branches_cibles = {"projet_local": ["master", "cible_secondaire"]}

        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)
        with open(os.path.join(chemin_worktree, "f.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        _git("add", "f.txt", cwd=chemin_worktree)
        _git("commit", "--quiet", "-m", "jamais fusionné", cwd=chemin_worktree)

        texte = self._html_sidebar()
        self.assertIn("🔀", texte)


class SymboleAPousserTestCase(BaseSymbolesSidebarIntegrationTestCase):
    def _equiper_amont(self):
        """Ajoute un remote bare et pousse « master » dessus, pour que
        `master` ait une vraie branche amont (`@{u}`) configurée."""
        self.remote = os.path.join(self.scratch, "remote.git")
        _git("init", "--quiet", "--bare", self.remote, cwd=self.scratch)
        _git("remote", "add", "origin", self.remote, cwd=self.repertoire)
        _git("push", "--quiet", "-u", "origin", "master", cwd=self.repertoire)

    def test_commits_en_avance_affiche_symbole(self):
        self._equiper_amont()
        _commit_vide(self.repertoire, "commit pas encore poussé")

        texte = self._html_sidebar()
        self.assertIn("⬆️", texte)
        self.assertIn("1 commit en attente de push sur master", texte)

    def test_a_jour_aucun_symbole(self):
        self._equiper_amont()
        texte = self._html_sidebar()
        self.assertNotIn("⬆️", texte)

    def test_branche_sans_amont_aucun_symbole(self):
        # Jamais de `git push -u` ici : "master" n'a aucune branche amont
        # configurée — point explicite de l'issue #136 (sinon les branches
        # de travail de CCL, qui n'ont normalement pas d'amont, allumeraient
        # ce symbole en permanence).
        _commit_vide(self.repertoire, "commit local sans amont")

        texte = self._html_sidebar()
        self.assertNotIn("⬆️", texte)


class ProjetDistantAucunSymboleTestCase(BaseSymbolesSidebarIntegrationTestCase):
    AVEC_PROJET_DISTANT = True

    def test_projet_distant_aucun_symbole_et_zero_ssh(self):
        texte = self._html_sidebar()
        self.assertEqual(self.compteur_ssh["n"], 0)
        # Le projet distant n'affiche ni 🔀 ni ⬆️ — seul le projet local
        # pourrait éventuellement en afficher un (aucun ici, dépôt neuf).
        self.assertNotIn("🔀", texte)
        self.assertNotIn("⬆️", texte)
        self.assertIn(self.nom_distant, texte)


class CalculEnEchecPageNormaleTestCase(BaseSymbolesSidebarIntegrationTestCase):
    """Un projet dont les données chargées ont une forme inattendue (ex.
    échec partiel best-effort côté `charger_etat_projet`) ne doit jamais
    faire échouer le rendu de la page ni celui des AUTRES projets."""

    def test_worktrees_malformes_aucun_symbole_page_normale(self):
        original = git_info.collect_etat_projets_legers

        def _faux_collect_etat_projets_legers():
            resultat = original()
            for entree in resultat:
                if entree["nom"] == "projet_local":
                    entree["worktrees"] = ["forme-inattendue", None]
            return resultat

        git_info.collect_etat_projets_legers = _faux_collect_etat_projets_legers
        self.addCleanup(setattr, git_info, "collect_etat_projets_legers", original)

        texte = self._html_sidebar()
        self.assertNotIn("🔀", texte)
        self.assertNotIn("⬆️", texte)
        self.assertIn("projet_local", texte)


class FraicheurSansCacheTestCase(BaseSymbolesSidebarIntegrationTestCase):
    """Aucun cache n'est mis en place (voir le module docstring) : un
    changement fait par une action de relecture_web, OU directement en
    terminal hors relecture_web, doit être visible dès la page suivante,
    sans aucun geste d'invalidation explicite."""

    def test_invalidation_apres_action_relecture_web_qui_modifie_le_depot(self):
        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)
        with open(os.path.join(chemin_worktree, "f.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        _git("add", "f.txt", cwd=chemin_worktree)
        _git("commit", "--quiet", "-m", "travail", cwd=chemin_worktree)

        self.assertIn("🔀", self._html_sidebar())

        reponse = self.client.post(
            "/projet/projet_local/merger",
            data={"branches": ["feature"]},
        )
        self.assertIn(reponse.status_code, (200, 302))

        self.assertNotIn("🔀", self._html_sidebar())

    def test_invalidation_apres_modification_git_hors_relecture_web(self):
        # Rien via relecture_web ici : worktree créé et commit fait
        # directement en terminal, comme CCL ou Alain le feraient en
        # dehors de cette interface.
        self.assertNotIn("🔀", self._html_sidebar())

        chemin_worktree = os.path.join(self.scratch, "wt_feature")
        _git("worktree", "add", "-b", "feature", chemin_worktree, cwd=self.repertoire)
        with open(os.path.join(chemin_worktree, "f.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        _git("add", "f.txt", cwd=chemin_worktree)
        _git("commit", "--quiet", "-m", "travail hors relecture_web", cwd=chemin_worktree)

        self.assertIn("🔀", self._html_sidebar())

    def test_invalidation_apres_push_simule_hors_relecture_web(self):
        remote = os.path.join(self.scratch, "remote.git")
        _git("init", "--quiet", "--bare", remote, cwd=self.scratch)
        _git("remote", "add", "origin", remote, cwd=self.repertoire)
        _git("push", "--quiet", "-u", "origin", "master", cwd=self.repertoire)
        _commit_vide(self.repertoire, "commit pas encore poussé")

        self.assertIn("⬆️", self._html_sidebar())

        # « Push simulé » directement en terminal (hors relecture_web) : on
        # avance la référence distante pour représenter un push déjà fait.
        _git("push", "--quiet", "origin", "master", cwd=self.repertoire)

        self.assertNotIn("⬆️", self._html_sidebar())


if __name__ == "__main__":
    unittest.main()
