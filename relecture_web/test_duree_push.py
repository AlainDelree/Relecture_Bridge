#!/usr/bin/env python3
"""Tests de l'issue #135 : durée du dernier push abouti affichée pendant un
push en arrière-plan, et format unifié de toute durée liée au push.

Couvre :
- `push_arriere_plan.formater_duree` aux frontières du format (0 s, 59 s,
  60 s, 3599 s, 3600 s, et un cas heures+minutes+secondes).
- `push_arriere_plan.duree_secondes_valide` : dégradation prudente (issue
  #135, point 4) — absent, non numérique, booléen, négatif, NaN/infini.
- Report de `duree_dernier_push_abouti_s` au lancement d'un push (issue
  #135, point 1, `demarrer_push_arriere_plan`) : entrée précédente aboutie
  -> durée calculée depuis ses horodatages ; entrée précédente refusée ou
  interrompue -> ancienne valeur conservée telle quelle ; aucune entrée
  précédente -> absente (None).
- Ancien fichier d'état sans ce champ, et valeurs aberrantes (négative,
  chaîne, booléenne) : dégradées en « aucune durée connue », jamais
  d'exception, jamais d'erreur affichée côté page projet.
- Affichage du panneau « Dernier push » pendant un push en cours : durée
  du dernier push abouti affichée si connue, message explicite sinon.

Pas de framework de test externe dans ce dépôt (voir #107) : fichier
`unittest` autonome (stdlib uniquement), lançable par
`python3 -m unittest relecture_web.test_duree_push -v` depuis la racine du
dépôt, ou directement `python3 relecture_web/test_duree_push.py`.

Aucun accès réseau réel ; état du push redirigé vers un fichier temporaire
par test, même pattern que `test_push_arriere_plan.py`."""

import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app as app_module  # noqa: E402  (après l'ajustement de sys.path ci-dessus)
import git_info  # noqa: E402
import push_arriere_plan  # noqa: E402


class FormaterDureeTestCase(unittest.TestCase):
    """`push_arriere_plan.formater_duree` — frontières du format unique
    retenu par l'issue #135, point 3."""

    def test_zero_seconde(self):
        self.assertEqual(push_arriere_plan.formater_duree(0), "0 s")

    def test_sous_la_minute(self):
        self.assertEqual(push_arriere_plan.formater_duree(45), "45 s")
        self.assertEqual(push_arriere_plan.formater_duree(59), "59 s")

    def test_exactement_une_minute(self):
        self.assertEqual(push_arriere_plan.formater_duree(60), "1 min 00 s")

    def test_minutes_et_secondes_sur_deux_chiffres(self):
        self.assertEqual(push_arriere_plan.formater_duree(65), "1 min 05 s")

    def test_juste_sous_lheure(self):
        self.assertEqual(push_arriere_plan.formater_duree(3599), "59 min 59 s")

    def test_exactement_une_heure(self):
        self.assertEqual(push_arriere_plan.formater_duree(3600), "1 h 00 min 00 s")

    def test_heures_minutes_secondes_sur_deux_chiffres(self):
        self.assertEqual(push_arriere_plan.formater_duree(3725), "1 h 02 min 05 s")

    def test_valeur_flottante_arrondie(self):
        self.assertEqual(push_arriere_plan.formater_duree(44.6), "45 s")

    def test_valeur_invalide_donne_none(self):
        self.assertIsNone(push_arriere_plan.formater_duree(None))
        self.assertIsNone(push_arriere_plan.formater_duree(-1))
        self.assertIsNone(push_arriere_plan.formater_duree("45"))


class DureeSecondesValideTestCase(unittest.TestCase):
    """Dégradation prudente (issue #135, point 4) : un champ absent, non
    numérique, négatif, booléen ou aberrant est traité comme invalide."""

    def test_entiers_et_flottants_positifs_valides(self):
        self.assertTrue(push_arriere_plan.duree_secondes_valide(0))
        self.assertTrue(push_arriere_plan.duree_secondes_valide(42))
        self.assertTrue(push_arriere_plan.duree_secondes_valide(1.5))

    def test_none_invalide(self):
        self.assertFalse(push_arriere_plan.duree_secondes_valide(None))

    def test_chaine_invalide(self):
        self.assertFalse(push_arriere_plan.duree_secondes_valide("45"))

    def test_booleen_invalide(self):
        # bool est une sous-classe de int en Python : explicitement exclu.
        self.assertFalse(push_arriere_plan.duree_secondes_valide(True))
        self.assertFalse(push_arriere_plan.duree_secondes_valide(False))

    def test_negatif_invalide(self):
        self.assertFalse(push_arriere_plan.duree_secondes_valide(-1))

    def test_nan_et_infini_invalides(self):
        self.assertFalse(push_arriere_plan.duree_secondes_valide(math.nan))
        self.assertFalse(push_arriere_plan.duree_secondes_valide(math.inf))


class DureeDepuisHorairesTestCase(unittest.TestCase):
    """`push_arriere_plan.duree_totale`/`_duree_depuis_horaires`."""

    def test_duree_calculee_normalement(self):
        entree = {"debut": "2026-11-05T10:00:00", "fin": "2026-11-05T10:01:05"}
        self.assertEqual(push_arriere_plan.duree_totale(entree), 65.0)

    def test_fin_absente_donne_none(self):
        self.assertIsNone(push_arriere_plan.duree_totale({"debut": "2026-11-05T10:00:00", "fin": None}))

    def test_horodatage_mal_forme_donne_none(self):
        entree = {"debut": "pas une date", "fin": "2026-11-05T10:01:05"}
        self.assertIsNone(push_arriere_plan.duree_totale(entree))

    def test_fin_avant_debut_donne_none(self):
        entree = {"debut": "2026-11-05T10:01:05", "fin": "2026-11-05T10:00:00"}
        self.assertIsNone(push_arriere_plan.duree_totale(entree))


class ReportDureeDernierPushAboutiTestCase(unittest.TestCase):
    """`push_arriere_plan._duree_dernier_push_abouti_reportee`, la règle du
    point 1 de l'issue #135, isolée de `demarrer_push_arriere_plan`."""

    def test_aucune_entree_precedente_donne_none(self):
        self.assertIsNone(push_arriere_plan._duree_dernier_push_abouti_reportee(None))

    def test_entree_precedente_aboutie_calcule_la_duree(self):
        ancienne = {"etat": "pousse", "debut": "2026-11-05T10:00:00", "fin": "2026-11-05T10:01:23"}
        self.assertEqual(push_arriere_plan._duree_dernier_push_abouti_reportee(ancienne), 83.0)

    def test_entree_precedente_refusee_reporte_lancienne_valeur(self):
        ancienne = {"etat": "refuse", "debut": "2026-11-05T10:05:00", "fin": "2026-11-05T10:05:02",
                    "duree_dernier_push_abouti_s": 83.0}
        self.assertEqual(push_arriere_plan._duree_dernier_push_abouti_reportee(ancienne), 83.0)

    def test_entree_precedente_interrompue_reporte_lancienne_valeur(self):
        ancienne = {"etat": "interrompu", "duree_dernier_push_abouti_s": 120}
        self.assertEqual(push_arriere_plan._duree_dernier_push_abouti_reportee(ancienne), 120)

    def test_entree_precedente_refusee_sans_ancienne_valeur_donne_none(self):
        ancienne = {"etat": "refuse", "debut": "2026-11-05T10:05:00", "fin": "2026-11-05T10:05:02"}
        self.assertIsNone(push_arriere_plan._duree_dernier_push_abouti_reportee(ancienne))

    def test_ancienne_valeur_aberrante_nest_pas_reportee(self):
        ancienne = {"etat": "refuse", "duree_dernier_push_abouti_s": -5}
        self.assertIsNone(push_arriere_plan._duree_dernier_push_abouti_reportee(ancienne))

    def test_fichier_etat_anterieur_a_lissue_sans_le_champ(self):
        """Une entrée « pousse » telle qu'écrite avant cette issue (sans le
        champ) doit tout de même permettre de CALCULER la durée reportée
        depuis ses horodatages — elle n'a jamais eu besoin du champ pour
        ce cas-là."""
        ancienne = {"etat": "pousse", "branches": ["main"], "debut": "2026-11-05T10:00:00",
                    "fin": "2026-11-05T10:00:45", "sortie": "", "vu": True, "pid": None, "resultats": {}}
        self.assertEqual(push_arriere_plan._duree_dernier_push_abouti_reportee(ancienne), 45.0)


class DureeDernierPushAboutiAffichageTestCase(unittest.TestCase):
    """`push_arriere_plan.duree_dernier_push_abouti` : lecture défensive du
    champ persisté, pour l'affichage (issue #135, point 4)."""

    def test_valeur_valide(self):
        self.assertEqual(push_arriere_plan.duree_dernier_push_abouti({"duree_dernier_push_abouti_s": 83}), 83)

    def test_champ_absent(self):
        self.assertIsNone(push_arriere_plan.duree_dernier_push_abouti({}))

    def test_champ_non_numerique(self):
        self.assertIsNone(push_arriere_plan.duree_dernier_push_abouti({"duree_dernier_push_abouti_s": "83"}))

    def test_champ_negatif(self):
        self.assertIsNone(push_arriere_plan.duree_dernier_push_abouti({"duree_dernier_push_abouti_s": -1}))


def _init_depot_avec_remote(chemin_local, chemin_remote):
    os.makedirs(chemin_remote, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", "--bare", chemin_remote], check=True)
    os.makedirs(chemin_local, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", "-b", "main", chemin_local], check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=chemin_local, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=chemin_local, check=True)
    with open(os.path.join(chemin_local, "fichier.txt"), "w", encoding="utf-8") as f:
        f.write("contenu\n")
    subprocess.run(["git", "add", "fichier.txt"], cwd=chemin_local, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "initial"], cwd=chemin_local, check=True)
    subprocess.run(["git", "remote", "add", "origin", chemin_remote], cwd=chemin_local, check=True)
    subprocess.run(["git", "push", "--quiet", "origin", "main"], cwd=chemin_local, check=True)


def _creer_branche(chemin_local, nom):
    subprocess.run(["git", "checkout", "-b", nom], cwd=chemin_local, check=True, capture_output=True)
    with open(os.path.join(chemin_local, f"{nom}.txt"), "w", encoding="utf-8") as f:
        f.write(f"contenu {nom}\n")
    subprocess.run(["git", "add", f"{nom}.txt"], cwd=chemin_local, check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", f"commit {nom}"], cwd=chemin_local, check=True)
    subprocess.run(["git", "checkout", "main"], cwd=chemin_local, check=True, capture_output=True)


class DemarrerPushReportTestCase(unittest.TestCase):
    """Bout en bout, via `demarrer_push_arriere_plan` directement (sans
    passer par Flask) : le report a bien lieu AVANT le remplacement de
    l'entrée, pour un vrai projet avec un vrai dépôt/remote jetables."""

    def setUp(self):
        self.scratch = tempfile.mkdtemp(prefix="relecture_bridge_test_duree_push_")
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self._chemin_etat_original = push_arriere_plan.CHEMIN_ETAT_PUSH
        push_arriere_plan.CHEMIN_ETAT_PUSH = os.path.join(self.scratch, "push_etat.json")
        self.addCleanup(self._restaurer_chemin_etat)

        self.repertoire = os.path.join(self.scratch, "projet_local")
        self.remote = os.path.join(self.scratch, "projet_local_remote.git")
        _init_depot_avec_remote(self.repertoire, self.remote)
        _creer_branche(self.repertoire, "feature-a")

    def _restaurer_chemin_etat(self):
        push_arriere_plan.CHEMIN_ETAT_PUSH = self._chemin_etat_original

    def test_report_depuis_un_push_aboutit_precedent(self):
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="pousse", branches=["main"], repertoire=self.repertoire,
            debut="2026-11-05T10:00:00", fin="2026-11-05T10:01:23", sortie="", vu=True,
            pid=None, resultats={"main": {"ok": True}},
        )
        push_arriere_plan.demarrer_push_arriere_plan(self.repertoire, "projet_local", ["feature-a"])
        nouvelle_entree = push_arriere_plan.lire_entree("projet_local")
        self.assertEqual(nouvelle_entree["etat"], "en_cours")
        self.assertEqual(nouvelle_entree["duree_dernier_push_abouti_s"], 83.0)

    def test_report_depuis_un_refus_precedent_conserve_lancienne_valeur(self):
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="refuse", branches=["main"], repertoire=self.repertoire,
            debut="2026-11-05T10:05:00", fin="2026-11-05T10:05:02", sortie="ÉCHEC", vu=False,
            pid=None, resultats={"main": {"ok": False}}, duree_dernier_push_abouti_s=83.0,
        )
        push_arriere_plan.demarrer_push_arriere_plan(self.repertoire, "projet_local", ["feature-a"])
        nouvelle_entree = push_arriere_plan.lire_entree("projet_local")
        self.assertEqual(nouvelle_entree["duree_dernier_push_abouti_s"], 83.0)

    def test_aucune_entree_precedente_donne_absente(self):
        push_arriere_plan.demarrer_push_arriere_plan(self.repertoire, "projet_local", ["feature-a"])
        nouvelle_entree = push_arriere_plan.lire_entree("projet_local")
        self.assertIsNone(nouvelle_entree["duree_dernier_push_abouti_s"])


class BasePanneauPushTestCase(unittest.TestCase):
    """Harnais Flask minimal, même pattern que `test_push_arriere_plan.py`,
    pour vérifier l'affichage du panneau « Dernier push » pendant un push
    en cours."""

    def setUp(self):
        self.scratch = tempfile.mkdtemp(prefix="relecture_bridge_test_duree_push_page_")
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)

        self._autorisations_original = git_info.CHEMIN_AUTORISATIONS_PUSH
        git_info.CHEMIN_AUTORISATIONS_PUSH = os.path.join(self.scratch, "autorisations_push.log")
        self.addCleanup(self._restaurer_autorisations)

        self._chemin_etat_original = push_arriere_plan.CHEMIN_ETAT_PUSH
        push_arriere_plan.CHEMIN_ETAT_PUSH = os.path.join(self.scratch, "push_etat.json")
        self.addCleanup(self._restaurer_chemin_etat)

        self.repertoire = os.path.join(self.scratch, "projet_local")
        self.remote = os.path.join(self.scratch, "projet_local_remote.git")
        _init_depot_avec_remote(self.repertoire, self.remote)

        self.projets = [
            {
                "nom": "projet_local", "depot": "projet_local", "repertoire": self.repertoire,
                "couleur": None, "couleur_texte": None,
            },
        ]
        self._fetch_original = git_info.fetch_projets
        git_info.fetch_projets = lambda: self.projets
        self.addCleanup(self._restaurer_fetch)

        app_module.app.config["TESTING"] = True
        app_module.app.config["MDP_EXIGE"] = False
        self.client = app_module.app.test_client()

    def _restaurer_autorisations(self):
        git_info.CHEMIN_AUTORISATIONS_PUSH = self._autorisations_original

    def _restaurer_chemin_etat(self):
        push_arriere_plan.CHEMIN_ETAT_PUSH = self._chemin_etat_original

    def _restaurer_fetch(self):
        git_info.fetch_projets = self._fetch_original


class PanneauDureePendantPushEnCoursTestCase(BasePanneauPushTestCase):
    def test_duree_affichee_quand_connue(self):
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="en_cours", branches=["feature-a"], repertoire=self.repertoire,
            debut="2026-11-23T10:00:00", fin=None, sortie="", vu=False, pid=None, resultats={},
            duree_dernier_push_abouti_s=83.0,
        )
        page = self.client.get("/projet/projet_local").get_data(as_text=True)
        self.assertIn("durée du dernier push abouti", page)
        self.assertIn("1 min 23 s", page)

    def test_message_explicite_quand_duree_inconnue(self):
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="en_cours", branches=["feature-a"], repertoire=self.repertoire,
            debut="2026-11-23T10:00:00", fin=None, sortie="", vu=False, pid=None, resultats={},
        )
        page = self.client.get("/projet/projet_local").get_data(as_text=True)
        self.assertIn("aucune durée précédente connue", page)

    def test_fichier_etat_anterieur_sans_le_champ_naffiche_pas_derreur(self):
        """Une entrée « en_cours » telle qu'écrite avant cette issue (sans
        le champ `duree_dernier_push_abouti_s`) doit continuer à afficher
        la page sans erreur, avec le message explicite."""
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="en_cours", branches=["feature-a"], repertoire=self.repertoire,
            debut="2026-11-23T10:00:00", fin=None, sortie="", vu=False, pid=None, resultats={},
        )
        self.assertNotIn("duree_dernier_push_abouti_s", push_arriere_plan.lire_entree("projet_local"))
        page = self.client.get("/projet/projet_local")
        self.assertEqual(page.status_code, 200)
        self.assertIn("aucune durée précédente connue", page.get_data(as_text=True))

    def test_valeur_aberrante_degrade_en_aucune_duree_connue(self):
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="en_cours", branches=["feature-a"], repertoire=self.repertoire,
            debut="2026-11-23T10:00:00", fin=None, sortie="", vu=False, pid=None, resultats={},
            duree_dernier_push_abouti_s=-42,
        )
        page = self.client.get("/projet/projet_local").get_data(as_text=True)
        self.assertEqual(page.count("aucune durée précédente connue"), 1)

    def test_duree_totale_affichee_pour_un_push_termine(self):
        push_arriere_plan.ecrire_entree(
            "projet_local", etat="pousse", branches=["feature-a"], repertoire=self.repertoire,
            debut="2026-11-23T10:00:00", fin="2026-11-23T10:01:23", sortie="3 tests réussis", vu=True,
            pid=None, resultats={"feature-a": {"ok": True}},
        )
        page = self.client.get("/projet/projet_local").get_data(as_text=True)
        self.assertIn("durée totale : 1 min 23 s", page)


if __name__ == "__main__":
    unittest.main()
