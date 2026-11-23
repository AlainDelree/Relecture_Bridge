#!/usr/bin/env python3
"""
Push en arrière-plan pour les projets équipés d'un crochet `pre-push`
(issue #122).

Contexte : un crochet `pre-push` qui lance une suite de tests (~80-90s)
avant chaque push rend le push synchrone actuel (`pousser_branche`,
`TIMEOUT_GIT_LONG` = 120s, voir `git_info.py`) peu praticable — un push
proche ou au-delà de 120s bloquerait la page, et le message « n'a PAS
abouti » pourrait même être faux (même piège que l'issue #66, mais plus
probable avec un crochet qui allonge franchement chaque push).

Ce module ne concerne QUE les projets « équipés » d'un crochet `pre-push`
exécutable (voir `git_info.projet_equipe_hook_pre_push`) — un projet non
équipé continue d'utiliser `git_info.pousser_branche` de façon synchrone,
inchangé, directement depuis `app.py`.

Le process git est lancé dans son propre groupe de processus
(`start_new_session=True`) : au dépassement du délai propre à ce module
(`TIMEOUT_PUSH_ARRIERE_PLAN`, distinct de `TIMEOUT_GIT_LONG`), tuer
seulement le process git laisserait tourner les tests lancés par le
crochet (ses enfants, dans le même groupe), qui pourraient alors
chevaucher le push suivant — `os.killpg` arrête tout le groupe d'un coup.

État persistant (une entrée par projet, voir `CHEMIN_ETAT_PUSH`) : sert
aussi de verrou — un projet est considéré verrouillé par un push tant que
son entrée a `etat == "en_cours"` (voir `projet_verrouille_par_push`). Ce
verrou survit à la durée de vie du thread (relu depuis le fichier à chaque
requête), mais pas à un redémarrage du process relecture_web : une entrée
restée « en_cours » après un redémarrage ne peut provenir que d'un thread
disparu avec l'ancien process — voir `reconcilier_au_demarrage`, appelée
une seule fois au lancement de `app.py`.
"""

import json
import math
import os
import re
import signal
import subprocess
import tempfile
import threading
from datetime import datetime

import git_info
import resumes_info

# Délai propre au push en arrière-plan (issue #122) — distinct de
# `git_info.TIMEOUT_GIT_LONG` (120s, push synchrone des projets non
# équipés) : un crochet pre-push qui lance une suite de tests peut
# légitimement prendre plusieurs minutes, sans bloquer l'interface puisque
# ce délai ne s'applique plus qu'à un thread serveur, jamais à la requête
# HTTP elle-même.
TIMEOUT_PUSH_ARRIERE_PLAN = 600

# Taille bornée de la sortie conservée dans l'état persistant (issue #122,
# point 4) — fin du crochet et de git seulement, jamais la totalité : un
# crochet de tests verbeux ne doit jamais faire grossir indéfiniment le
# fichier d'état.
MAX_LIGNES_SORTIE_PUSH = 60
MAX_CARACTERES_SORTIE_PUSH = 20000

# Filtrage des secrets (issue #127, point 4), appliqué AVANT troncature (voir
# `_tronquer_sortie`) donc avant tout affichage, succès comme échecs — un
# filet de sécurité au mieux des cas courants, PAS une garantie :
# - identifiants (utilisateur, et mot de passe s'il y en a un) dans une URL
#   de dépôt (`https://user:token@host/...`) ;
# - jetons GitHub reconnaissables par leur préfixe (classiques `ghp_`/
#   `gho_`/`ghu_`/`ghs_`/`ghr_`, ou fine-grained `github_pat_`) ;
# - valeur d'un en-tête `Authorization:` (ligne entière après les deux
#   points, qu'elle commence par `Bearer`/`Basic`/`token` ou non).
# Ceci ne peut PAS deviner un secret de forme arbitraire qu'un test ou le
# crochet imprimerait sans ce format reconnaissable (mot de passe en clair
# sans contexte, clé API maison...) : la vraie protection reste que le
# crochet et les tests n'impriment eux-mêmes aucun secret, jamais ce
# filtrage après coup.
_MARQUEUR_SECRET = "***secret masqué***"
_RE_IDENTIFIANTS_URL = re.compile(r"://[^/\s:@]+(?::[^/\s@]*)?@")
_RE_JETON_GITHUB = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"
)
_RE_AUTORISATION = re.compile(r"(?im)^(.*\bAuthorization\s*:\s*)\S.*$")


def _filtrer_secrets(texte):
    """Remplace, dans `texte`, les formes de secrets reconnues ci-dessus par
    `_MARQUEUR_SECRET` — ne touche jamais au reste de la ligne (le `host`
    d'une URL, le nom de l'en-tête, le texte autour d'un jeton restent
    lisibles), pour que le diagnostic (lignes de comptage des tests...)
    reste possible."""
    if not texte:
        return texte
    texte = _RE_IDENTIFIANTS_URL.sub("://" + _MARQUEUR_SECRET + "@", texte)
    texte = _RE_JETON_GITHUB.sub(_MARQUEUR_SECRET, texte)
    texte = _RE_AUTORISATION.sub(r"\1" + _MARQUEUR_SECRET, texte)
    return texte


# Fichier local, ignoré par git comme les autres journaux de ce dossier
# (`changelog_fusion.log`, `decisions_fichiers_ignores.log`,
# `bruit_projets.log` — voir le `.gitignore` racine) : une entrée par
# projet, jamais commise.
CHEMIN_ETAT_PUSH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "push_arriere_plan_etat.json")

# Un seul verrou process-wide pour toute lecture-modification-écriture du
# fichier d'état : protège la vérification « déjà en cours ? » suivie de
# l'écriture de l'entrée « en_cours » contre une course entre deux requêtes
# simultanées sur le même projet (issue #122, point 3) — la durée réelle du
# push, elle, n'est jamais tenue sous ce verrou (seulement ces écritures
# brèves), donc ne bloque jamais une requête sur un AUTRE projet.
_VERROU_ECRITURE = threading.Lock()


def _maintenant_iso():
    return datetime.now().isoformat(timespec="seconds")


# Format unifié de toute durée liée au push (issue #135, point 3) — un seul
# point de mise en forme côté Python, utilisé par `app.py` pour préparer
# l'affichage du panneau « Dernier push » (compteur en cours, durée du
# dernier push abouti, durée totale d'un push terminé). L'équivalent côté
# navigateur est `formaterDureeSecondes` dans `base.html` (même algorithme,
# volontairement dupliqué une seule fois : aucun code n'est partagé entre
# les deux langages).
def duree_secondes_valide(valeur):
    """True si `valeur` est une durée en secondes exploitable (issue #135,
    point 4 — dégradation prudente) : un nombre (jamais un booléen, qui est
    une sous-classe de `int` en Python), fini, positif ou nul. Un champ
    absent (None), une chaîne, NaN/infini, ou une valeur négative sont
    toutes des formes « aberrantes » à traiter comme « aucune durée
    connue » par l'appelant — jamais lever d'exception."""
    return (
        isinstance(valeur, (int, float))
        and not isinstance(valeur, bool)
        and math.isfinite(valeur)
        and valeur >= 0
    )


def formater_duree(secondes):
    """Formate une durée en secondes (déjà validée par `duree_secondes_
    valide` ; toute autre valeur renvoie None plutôt que de lever une
    exception) dans le format unique retenu pour tout affichage de durée
    lié au push (issue #135, point 3) : « 45 s » sous la minute, « 1 min
    05 s » (secondes sur deux chiffres) sous l'heure, « 1 h 02 min 05 s »
    (minutes ET secondes sur deux chiffres) au-delà."""
    if not duree_secondes_valide(secondes):
        return None
    total = int(round(secondes))
    if total < 60:
        return f"{total} s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes} min {secs:02d} s"
    heures, minutes = divmod(minutes, 60)
    return f"{heures} h {minutes:02d} min {secs:02d} s"


def _duree_depuis_horaires(debut_iso, fin_iso):
    """Durée en secondes entre deux horodatages ISO (`debut`/`fin` de
    l'état persistant), ou None si l'un des deux est absent, mal formé, ou
    si `fin` précède `debut` (horloge système modifiée, fichier
    corrompu...) — jamais d'exception remontée à l'appelant."""
    if not debut_iso or not fin_iso:
        return None
    try:
        debut = datetime.fromisoformat(debut_iso)
        fin = datetime.fromisoformat(fin_iso)
    except (TypeError, ValueError):
        return None
    delta = (fin - debut).total_seconds()
    return delta if delta >= 0 else None


def duree_totale(entree):
    """Durée totale (`fin` moins `debut`) de `entree`, pour affichage
    seulement (panneau « Dernier push », fenêtre de résultat globale) —
    jamais stockée dans l'état persistant. None si `entree` n'est pas
    terminée, ou si ses horodatages sont absents/incohérents (dégradation
    prudente, issue #135, point 4)."""
    if not isinstance(entree, dict):
        return None
    return _duree_depuis_horaires(entree.get("debut"), entree.get("fin"))


def duree_dernier_push_abouti(entree):
    """Durée (en secondes) du dernier push ABOUTI connu pour le projet de
    `entree`, telle que conservée par le champ `duree_dernier_push_abouti_s`
    — déjà validée (issue #135, point 4) : None si absente, non numérique,
    négative ou aberrante (fichier d'état antérieur à cette issue, ou
    modifié à la main). Ne lève jamais d'exception."""
    if not isinstance(entree, dict):
        return None
    valeur = entree.get("duree_dernier_push_abouti_s")
    return valeur if duree_secondes_valide(valeur) else None


def _duree_dernier_push_abouti_reportee(ancienne_entree):
    """Valeur à écrire dans `duree_dernier_push_abouti_s` de la NOUVELLE
    entrée, au lancement d'un push, avant que `ancienne_entree` ne soit
    remplacée (issue #135, point 1) :

    - si `ancienne_entree` est elle-même un push abouti (`etat ==
      "pousse"`), calculée à partir de ses propres horodatages
      début/fin ;
    - sinon (refus, interruption, indétermination, ou aucune entrée),
      reportée telle quelle depuis la valeur déjà conservée par
      `ancienne_entree`, si elle en a une.

    Un refus/une interruption/un état indéterminé ne remplacent JAMAIS
    cette valeur par leur propre durée : un push refusé s'arrête souvent
    tôt, sa durée donnerait une fausse idée du temps normal — ils se
    contentent de faire suivre la dernière valeur connue. Retourne None si
    rien d'exploitable (premier push du projet, ancien fichier d'état sans
    ce champ, valeur devenue aberrante...) — jamais d'exception."""
    if not isinstance(ancienne_entree, dict):
        return None
    if ancienne_entree.get("etat") == "pousse":
        duree = _duree_depuis_horaires(ancienne_entree.get("debut"), ancienne_entree.get("fin"))
        return duree if duree_secondes_valide(duree) else None
    return duree_dernier_push_abouti(ancienne_entree)


def _lire_etat_brut(chemin_etat):
    """Dégradation systématique vers un état vide (issue #122, point 4) :
    fichier absent, illisible, JSON corrompu, ou contenu qui n'est pas un
    objet -> `{}`, jamais d'exception, jamais d'erreur affichée."""
    try:
        with open(chemin_etat, encoding="utf-8") as fichier:
            etat = json.load(fichier)
    except (OSError, json.JSONDecodeError):
        return {}
    return etat if isinstance(etat, dict) else {}


def _ecrire_etat_brut(etat, chemin_etat):
    """Écriture atomique (fichier temporaire puis `os.replace`) pour qu'un
    lecteur concurrent (page projet, à chaque affichage) ne voie jamais un
    JSON à moitié écrit. Retourne False sans lever d'exception si
    l'écriture échoue (dossier en lecture seule, disque plein...) — une
    écriture impossible ne doit jamais empêcher ni masquer un push (issue
    #122, garde-fou), seulement déclencher un avertissement côté appelant."""
    dossier = os.path.dirname(chemin_etat) or "."
    try:
        descripteur, chemin_tmp = tempfile.mkstemp(dir=dossier, prefix=".push_arriere_plan_etat_")
    except OSError:
        return False
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as fichier:
            json.dump(etat, fichier, ensure_ascii=False, indent=2)
        os.replace(chemin_tmp, chemin_etat)
        return True
    except OSError:
        try:
            os.remove(chemin_tmp)
        except OSError:
            pass
        return False


def _tronquer_sortie(texte):
    """Fin de la sortie seulement, taille bornée (issue #122, point 4) :
    d'abord un plafond de caractères (pour qu'une seule ligne géante ne
    contourne pas le plafond de lignes), puis un plafond de lignes. Filtrage
    des secrets (issue #127, point 4, voir `_filtrer_secrets`) appliqué EN
    PREMIER, sur le texte complet avant toute coupe — pour qu'un identifiant
    ou un jeton ne soit jamais tronqué au milieu d'une façon qui le
    laisserait partiellement lisible."""
    if not texte:
        return ""
    texte = _filtrer_secrets(texte)
    if len(texte) > MAX_CARACTERES_SORTIE_PUSH:
        texte = texte[-MAX_CARACTERES_SORTIE_PUSH:]
    lignes = texte.splitlines()
    if len(lignes) > MAX_LIGNES_SORTIE_PUSH:
        lignes = lignes[-MAX_LIGNES_SORTIE_PUSH:]
    return "\n".join(lignes)


def lire_entree(nom_projet, chemin_etat=None):
    """Entrée actuelle de `nom_projet`, ou None si aucune (jamais eu de
    push en arrière-plan, ou fichier d'état absent/corrompu)."""
    return _lire_etat_brut(chemin_etat or CHEMIN_ETAT_PUSH).get(nom_projet)


def ecrire_entree(nom_projet, chemin_etat=None, **champs):
    """Met à jour (fusion, pas remplacement) l'entrée de `nom_projet` avec
    `champs`, sous le verrou d'écriture. Retourne le succès de l'écriture
    (voir `_ecrire_etat_brut`)."""
    chemin = chemin_etat or CHEMIN_ETAT_PUSH
    with _VERROU_ECRITURE:
        etat = _lire_etat_brut(chemin)
        entree = dict(etat.get(nom_projet) or {})
        entree.update(champs)
        etat[nom_projet] = entree
        return _ecrire_etat_brut(etat, chemin)


def marquer_vu(nom_projet, chemin_etat=None):
    """Acquitte le résultat affiché (bouton « Vu », issue #122, point 5) —
    ne change jamais `etat` ni aucun autre champ, seulement `vu`."""
    return ecrire_entree(nom_projet, chemin_etat=chemin_etat, vu=True)


def marquer_masque(nom_projet, chemin_etat=None):
    """Ferme explicitement, sur la page projet, le panneau d'un push abouti
    (bouton « Masquer », issue #127, point 2) — champ dédié `masque`,
    DIFFÉRENT de `vu` : un push abouti reçoit déjà `vu=True` automatiquement
    dès la fin du thread (voir `_executer_push_arriere_plan`), consommé par
    la barre latérale/la route de sondage/la fenêtre globale (#123) pour ne
    plus jamais signaler ce succès ailleurs — `masque` n'a AUCUN effet sur
    ces trois-là (ils ignorent ce champ, voir `etats_a_signaler`), seulement
    sur `entree_affichable` ci-dessous. N'est utilisé par l'interface que
    pour un push abouti ; appelé sur un autre état, il est simplement sans
    effet visible (voir `entree_affichable`)."""
    return ecrire_entree(nom_projet, chemin_etat=chemin_etat, masque=True)


# Champs exposés par `etats_a_signaler` (issue #123) à la route de sondage
# HTTP et à la barre latérale — jamais `repertoire` ni `pid`, propres à
# cette machine et sans intérêt pour l'affichage.
_CHAMPS_ETAT_PUBLIC = ("etat", "vu", "debut", "fin", "branches", "sortie", "resultats")


def _affichable(entree):
    """True si `entree` doit encore être signalée quelque part (barre
    latérale et fenêtre globale, issue #123 ; panneau de la page projet,
    issue #125) : un push en cours, ou un résultat pas encore acquitté
    (`vu` faux). Un push abouti (« pousse ») reçoit `vu=True` dès son
    écriture (voir `_executer_push_arriere_plan`) — considéré vu à la
    fermeture de sa fenêtre de résultat (#123), jamais retenu ici une fois
    terminé. Un refus/interruption/indétermination, en revanche, reste
    affichable tant que personne n'a cliqué « Vu ». Cette règle reste
    inchangée par l'issue #127 : l'exception qu'elle introduit pour un push
    abouti (sortie visible malgré `vu=True`) ne vaut QUE pour le panneau de
    la page projet, via `entree_affichable` ci-dessous — jamais ici, donc
    jamais pour la barre latérale/la route de sondage/la fenêtre globale."""
    return entree.get("etat") == "en_cours" or not entree.get("vu")


def etats_a_signaler(chemin_etat=None):
    """Sous-ensemble de l'état persistant à afficher globalement (issue
    #123, point 1) : seuls les projets dont un push est en cours, ou dont
    le dernier résultat n'a pas encore été acquitté (`vu` faux) — un projet
    jamais poussé en arrière-plan, ou dont le dernier résultat est déjà
    acquitté, n'y figure pas du tout (c'est précisément ce qui permet à la
    barre latérale de redevenir normale une fois un refus vu). Réutilisé à
    la fois par la route `/push/etat` (sondage JS) et par la barre latérale
    côté serveur (premier rendu de page, avant que le JS n'ait sondé quoi
    que ce soit)."""
    etat = _lire_etat_brut(chemin_etat or CHEMIN_ETAT_PUSH)
    resultat = {}
    for nom_projet, entree in etat.items():
        if not isinstance(entree, dict) or not _affichable(entree):
            continue
        resultat[nom_projet] = {champ: entree.get(champ) for champ in _CHAMPS_ETAT_PUBLIC}
    return resultat


def entree_affichable(nom_projet, chemin_etat=None):
    """Entrée de `nom_projet` à afficher dans le panneau « Dernier push »
    de la page projet, ou `None` si le panneau doit rester masqué.

    Pour tout état AUTRE que `pousse`, même règle que `etats_a_signaler`
    (`_affichable`, issue #125) : affichable tant qu'un push est en cours,
    ou que son résultat n'a pas encore été acquitté (`vu` faux) — cohérent
    avec la barre latérale/fenêtre globale (#123).

    EXCEPTION délibérée pour un push abouti (`etat == "pousse"`, issue
    #127, point 2) : il reçoit `vu=True` automatiquement dès la fin du
    thread (voir `_executer_push_arriere_plan`), ce qui suffit à ce qu'il
    ne soit plus jamais signalé dans la barre latérale, la route de
    sondage ou la fenêtre globale (#123, tous trois basés sur
    `etats_a_signaler`/`vu`, qui ignorent cette exception — voir
    `_affichable`). Mais SUR CETTE SEULE PAGE, il reste affichable — avec
    la fin de sa sortie (lignes de comptage des tests du crochet) — jusqu'au
    push suivant (nouvelle entrée écrite par `demarrer_push_arriere_plan`,
    sans le champ `masque`) ou jusqu'au clic explicite sur le bouton
    « Masquer » (`marquer_masque`, champ dédié `masque`, SÉPARÉ de `vu`
    précisément pour que l'ancien bouton « Vu » — déjà sans effet puisque
    `vu` est déjà vrai — ne masque jamais ce panneau).

    L'entrée elle-même n'est jamais modifiée ni purgée par cette fonction :
    elle reste lisible par `lire_entree` (debug, autre appelant), seul son
    affichage ici est conditionné."""
    entree = lire_entree(nom_projet, chemin_etat)
    if not entree:
        return None
    if entree.get("etat") == "pousse":
        return None if entree.get("masque") else entree
    return entree if _affichable(entree) else None


# Champs exposés par `entree_pour_copie` (issue #132, point 5) à la route
# dédiée de lecture seule `GET /push/<nom_projet>/sortie_pousse` — jamais
# `repertoire` ni `pid`, même restriction que `_CHAMPS_ETAT_PUBLIC`. `debut`
# ajouté par l'issue #135, point 3, pour que la fenêtre de résultat globale
# puisse afficher la durée totale d'un succès (déjà exposé par
# `_CHAMPS_ETAT_PUBLIC` pour les autres états) — sans effet sur le reste de
# cette route ni sur son principe (lecture seule, jamais `repertoire`/`pid`).
_CHAMPS_COPIE_PUBLIC = ("etat", "sortie", "fin", "branches", "debut")


def entree_pour_copie(nom_projet, chemin_etat=None):
    """Lecture seule, en plus de `etats_a_signaler` (issue #132, point 5) :
    sortie d'un push ABOUTI pour `nom_projet`, destinée uniquement à la
    fenêtre de résultat globale quand elle doit copier le résultat d'un
    succès qu'elle n'a pas reçu par le sondage habituel — un push abouti
    reçoit `vu=True` dès la fin du thread (voir `_executer_push_arriere_
    plan`), donc `etats_a_signaler` l'exclut déjà ; la fenêtre détecte un
    succès par la seule disparition d'une entrée `en_cours` (voir
    `base.html`), sans jamais recevoir sa sortie par ce chemin. Jamais
    ajoutée au sondage global lui-même (`etats_a_signaler`, inchangée).

    Champs vides si l'entrée actuelle n'est pas un push abouti (projet
    inconnu, push en cours, refus...) — jamais le détail d'un autre état,
    jamais `repertoire` ni `pid`. Ne modifie jamais l'entrée ni aucun de
    ses champs (`vu` compris) : purement une lecture."""
    entree = lire_entree(nom_projet, chemin_etat) or {}
    if entree.get("etat") != "pousse":
        entree = {}
    return {champ: entree.get(champ) for champ in _CHAMPS_COPIE_PUBLIC}


# Libellés courts pour l'en-tête copiée (issue #132, point 3) — mêmes
# préfixes que ceux déjà affichés par le panneau « Dernier push » et la
# fenêtre de résultat globale (voir `projet.html`/`base.html`), jamais une
# nouvelle terminologie.
_LIBELLES_ETAT_COPIE = {
    "pousse": "✅ Poussé",
    "refuse": "❌ Refusé",
    "interrompu": "⚠️ Interrompu",
    "indetermine": "❓ Indéterminé",
}


def entete_copie(nom_projet, entree):
    """Ligne d'en-tête préfixée au texte copié par le bouton « Copier »
    (issue #132, point 3) — pour que le contenu du presse-papiers reste
    lisible sans contexte une fois collé ailleurs (ex. dans une
    conversation avec un agent) : projet, résultat, branches concernées,
    heure de fin. Jamais le détail par branche ni aucun champ interne
    (`repertoire`, `pid`) — seulement ce qu'affiche déjà le panneau/la
    fenêtre."""
    libelle = _LIBELLES_ETAT_COPIE.get(entree.get("etat"), entree.get("etat") or "?")
    ligne = f"Projet : {nom_projet} — {libelle}"
    branches = entree.get("branches") or []
    if branches:
        ligne += " — branche(s) : " + ", ".join(branches)
    fin = entree.get("fin")
    if fin:
        ligne += f" — terminé {fin}"
        # Durée totale (issue #135, point 3) : seulement si `debut` est
        # aussi disponible (absent pour un ancien fichier d'état, ou pour
        # une entrée construite à la main sans ce champ) — jamais d'erreur
        # sinon, simplement pas de durée affichée (`duree_totale` dégrade
        # déjà vers None).
        duree = formater_duree(duree_totale(entree))
        if duree:
            ligne += f" (durée totale : {duree})"
    return ligne


def contenu_copie(nom_projet, entree):
    """Texte complet copié par le bouton « Copier » (issue #132, point 3) :
    l'en-tête ci-dessus suivi de la sortie déjà filtrée des secrets et
    tronquée telle qu'affichée (`entree["sortie"]`) — jamais rien
    d'autre."""
    return entete_copie(nom_projet, entree) + "\n\n" + (entree.get("sortie") or "")


def projet_verrouille_par_push(nom_projet, chemin_etat=None):
    """True si un push en arrière-plan est actuellement en cours pour
    `nom_projet` — sert de verrou (issue #122, point 3) : un second push
    sur ce même projet, ou toute autre action git qui le modifie, doit
    être refusé tant que ceci est vrai. Une entrée `en_cours` ne peut
    provenir que d'un thread réellement actif DANS CE PROCESS (voir le
    docstring de ce module) — sauf juste après un redémarrage, corrigé une
    fois pour toutes par `reconcilier_au_demarrage`."""
    entree = lire_entree(nom_projet, chemin_etat)
    return bool(entree) and entree.get("etat") == "en_cours"


def _etat_global(tue_par_timeout, code_retour, resultats):
    """État global du projet à l'issue d'une tentative de push (issue
    #122) à partir du résultat réel par branche (`resultats`, même forme
    que `git_info.verifier_push_apres_timeout` : {"ok": True/False/None,
    ...}, jamais la seule supposition du code de sortie ou du timeout) :

    - `tue_par_timeout` (le groupe de processus a été tué par ce module,
      délai dépassé) -> toujours "interrompu" : le process n'est jamais
      allé jusqu'au bout de ses propres termes, sa sortie est
      nécessairement incomplète, même si le résultat réel révèle que le
      push a malgré tout abouti juste avant le coup de `killpg` (même
      piège que l'issue #66) — le détail par branche reste consultable.
    - sinon, code de sortie 0 ET toutes les branches confirmées poussées
      -> "pousse".
    - sinon, au moins une branche confirmée NON poussée -> "refuse" (le
      crochet ou git a rejeté le push — cas normal à afficher avec la fin
      de sortie des tests, jusqu'à acquittement).
    - sinon (aucune branche confirmée ni dans un sens ni dans l'autre,
      échec de la vérification réseau elle-même) -> "indetermine"."""
    if tue_par_timeout:
        return "interrompu"
    valeurs = [r.get("ok") for r in resultats.values()]
    if not valeurs:
        return "indetermine"
    if code_retour == 0 and all(v is True for v in valeurs):
        return "pousse"
    if any(v is False for v in valeurs):
        return "refuse"
    return "indetermine"


def _executer_push_arriere_plan(repertoire, nom_projet, branches, chemin_etat):
    """Tourne dans un thread démon lancé par `demarrer_push_arriere_plan` —
    jamais appelée directement. Un seul `git push` pour toutes les
    `branches` (issue #122, point 2 : le crochet ne tourne qu'une fois),
    le résultat réel étant de toute façon établi branche par branche après
    coup via `git_info.verifier_push_apres_timeout`, indépendamment du
    code de sortie global de la commande."""
    remote = git_info.get_remote_defaut(repertoire)
    commande = ["git", "-C", repertoire, "push", remote, *branches]
    try:
        processus = subprocess.Popen(
            commande, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, start_new_session=True,
        )
    except OSError as exc:
        ecrire_entree(
            nom_projet, chemin_etat=chemin_etat, etat="indetermine", fin=_maintenant_iso(),
            sortie=_tronquer_sortie(f"Impossible de lancer « {' '.join(commande)} » : {exc}"),
            pid=None, resultats={},
        )
        return

    # Mémorise le pid tout de suite (son groupe de processus, issue #122 —
    # `start_new_session=True` fait de ce pid le pgid du groupe) : seule
    # trace qui permette à `reconcilier_au_demarrage`, après un redémarrage
    # de relecture_web, de savoir si le process est toujours vivant.
    ecrire_entree(nom_projet, chemin_etat=chemin_etat, pid=processus.pid)

    tue_par_timeout = False
    try:
        sortie, _ = processus.communicate(timeout=TIMEOUT_PUSH_ARRIERE_PLAN)
    except subprocess.TimeoutExpired:
        tue_par_timeout = True
        try:
            os.killpg(processus.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            sortie, _ = processus.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            processus.kill()
            try:
                sortie, _ = processus.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                sortie = ""

    code_retour = processus.returncode
    resultats = {
        branche: git_info.verifier_push_apres_timeout(repertoire, branche) for branche in branches
    }
    etat_global = _etat_global(tue_par_timeout, code_retour, resultats)
    ecrire_entree(
        nom_projet, chemin_etat=chemin_etat, etat=etat_global, fin=_maintenant_iso(),
        sortie=_tronquer_sortie(sortie or ""), pid=None, resultats=resultats,
        vu=(etat_global == "pousse"),
    )

    # Nettoyage automatique des résumés déjà pushés (issue #128) — seulement
    # quand l'état final est réellement « pousse » (jamais pour un refus, une
    # interruption ou une indétermination), réutilise `nettoyer_resumes_pousses`
    # (même garde-fou que le bouton « Nettoyer ce projet »). Ce chemin de push
    # n'existe que pour un projet local équipé d'un crochet pre-push (voir
    # `git_info.projet_equipe_hook_pre_push`, jamais vrai pour un projet
    # distant) : pas de vérification `distant` nécessaire ici. Sans effet sur
    # l'état déjà écrit ci-dessus ni sur l'acquittement, et une erreur de
    # nettoyage est silencieusement ignorée pour ne jamais faire paraître ce
    # push en échec.
    if etat_global == "pousse":
        try:
            dossier_relecture = os.path.basename(os.path.normpath(repertoire))
            resumes_info.nettoyer_resumes_pousses(dossier_relecture, repertoire)
        except Exception:
            pass


def demarrer_push_arriere_plan(repertoire, nom_projet, branches, chemin_etat=None):
    """Démarre, si possible, le push en arrière-plan de `branches` pour
    `nom_projet` (déjà confirmé équipé d'un crochet pre-push par
    l'appelant, voir `git_info.projet_equipe_hook_pre_push`). Retourne
    `(demarre, avertissement)` :

    - `(False, message_refus)` si un push est déjà en cours sur ce projet
      (issue #122, point 3) — rien n'est démarré, aucune écriture.
    - `(True, None)` si le push démarre normalement.
    - `(True, message_avertissement)` si le push démarre malgré une
      écriture d'état impossible (garde-fou du point 4 : une écriture
      impossible ne doit jamais empêcher ni masquer le push lui-même)."""
    chemin = chemin_etat or CHEMIN_ETAT_PUSH
    with _VERROU_ECRITURE:
        etat = _lire_etat_brut(chemin)
        if (etat.get(nom_projet) or {}).get("etat") == "en_cours":
            return False, "❌ Un push est déjà en cours sur ce projet — attendez qu'il se termine avant d'en relancer un."
        # Report de la durée du dernier push ABOUTI (issue #135, point 1),
        # calculée/reportée depuis l'entrée qui va être remplacée AVANT ce
        # remplacement — voir `_duree_dernier_push_abouti_reportee`.
        duree_dernier_push_abouti_s = _duree_dernier_push_abouti_reportee(etat.get(nom_projet))
        etat[nom_projet] = {
            "etat": "en_cours", "branches": list(branches), "repertoire": repertoire,
            "debut": _maintenant_iso(), "fin": None, "sortie": "", "vu": False,
            "pid": None, "resultats": {},
            "duree_dernier_push_abouti_s": duree_dernier_push_abouti_s,
        }
        ecrit = _ecrire_etat_brut(etat, chemin)

    thread = threading.Thread(
        target=_executer_push_arriere_plan,
        args=(repertoire, nom_projet, list(branches), chemin),
        daemon=True,
        # Nom stable (issue #130) : permet aux tests de retrouver ce thread
        # précis via `threading.enumerate()` et d'attendre sa fin RÉELLE
        # (y compris le nettoyage automatique qui la suit, issue #128),
        # plutôt que la seule apparition d'un état final dans le fichier.
        # Purement cosmétique : aucun effet sur l'ordre ni le comportement.
        name=f"push_arriere_plan-{nom_projet}",
    )
    thread.start()

    if not ecrit:
        return True, "⚠️ Le fichier d'état du push n'a pas pu être écrit — le push démarre malgré tout, son résultat ne sera pas affiché ici."
    return True, None


def reconcilier_au_demarrage(chemin_etat=None):
    """À appeler une seule fois, juste avant de démarrer le serveur (issue
    #122, point 4) : toute entrée restée « en_cours » ne peut provenir que
    d'un thread du process relecture_web PRÉCÉDENT (voir le docstring de ce
    module) — sauf si le process git lui-même, détaché dans son propre
    groupe, tourne encore en orphelin (pid toujours vivant) : dans ce seul
    cas, l'entrée est laissée telle quelle (toujours verrouillée), faute de
    pouvoir savoir quand il se terminera. Sinon, marquée « interrompu » puis
    revérifiée par branche (`git_info.verifier_push_apres_timeout`, résultat
    réel noté dans `resultats`). Fichier d'état absent/corrompu -> rien à
    faire, jamais d'erreur."""
    chemin = chemin_etat or CHEMIN_ETAT_PUSH
    with _VERROU_ECRITURE:
        etat = _lire_etat_brut(chemin)
        modifie = False
        for nom_projet, entree in etat.items():
            if not isinstance(entree, dict) or entree.get("etat") != "en_cours":
                continue
            pid = entree.get("pid")
            if pid is not None and git_info._pid_vivant(pid):
                continue

            repertoire = entree.get("repertoire")
            branches = entree.get("branches") or []
            resultats = {}
            if repertoire:
                resultats = {
                    branche: git_info.verifier_push_apres_timeout(repertoire, branche)
                    for branche in branches
                }
            note = "⚠️ relecture_web a redémarré pendant ce push — état réel revérifié ci-dessus."
            ancienne_sortie = entree.get("sortie") or ""
            entree["etat"] = "interrompu"
            entree["fin"] = _maintenant_iso()
            entree["pid"] = None
            entree["vu"] = False
            entree["resultats"] = resultats
            entree["sortie"] = _tronquer_sortie(f"{ancienne_sortie}\n{note}" if ancienne_sortie else note)
            modifie = True
        if modifie:
            _ecrire_etat_brut(etat, chemin)
