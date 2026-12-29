// Le point d'entrée : branche les boutons, charge l'état du serveur, démarre Alfred.

import { $, api, etat, memoire } from "./outils.js";
import { annoncer, Ecoute, enregistrerMaitre, Parole, saluerAuPremierGeste, salutation } from "./voix.js";
import { Cadran, changerEtat } from "./cadran.js";
import { chargerCas, ouvrirEditeur } from "./cas.js";
import { ajusterMoteur, Modele } from "./moteur.js";
import { appliquerSolution, arreter, choisirAppareil, lancer, testerStabilite } from "./mission.js";
import { accueil, suivre } from "./journal.js";
import { comprendre, executer } from "./commandes.js";
import { converser, executerAction } from "./conversation.js";
import { copier, texteDuFichier, viderPage } from "./fichiers.js";
import { Smoke } from "./smoke.js";
import { Audit } from "./audit.js";
import { Tension } from "./tension.js";
import { Synthese } from "./synthese.js";
import { Batrang } from "./batrang.js";
import { Bugs } from "./bugs.js";
import { Propositions } from "./propositions.js";
import { majBoutonVoix, majRole, Reglages } from "./reglages.js";
import { Adresses } from "./adresses.js";
import { Redemarrage } from "./redemarrage.js";

// --- Démarrage ----------------------------------------------------------------------
function brancher() {
  $("bouton-lancer").addEventListener("click", lancer);
  document.addEventListener("alfred:solution", (e) => appliquerSolution(e.detail));  // bouton « Appliquer » d'une solution
  $("bouton-arret").addEventListener("click", arreter);
  $("bouton-ecrire").addEventListener("click", () => ouvrirEditeur());
  $("dialogue").addEventListener("submit", (e) => {
    e.preventDefault();
    const texte = $("dialogue-texte").value.trim();
    if (!texte) return;
    $("dialogue-texte").value = "";
    $("vous").hidden = false;
    $("vous").textContent = `Vous : « ${texte} »`;
    executer(comprendre(texte), texte);
  });
  $("bouton-proposer").addEventListener("click", () => Propositions.ouvrir());
  $("bouton-nouveau-site").addEventListener("click", () => Propositions.ouvrir({ nouveau: true }));
  $("bouton-smoke").addEventListener("click", () => Smoke.ouvrir());
  $("smoke-fermer").addEventListener("click", () => Smoke.fenetre().close());
  $("smoke-lancer").addEventListener("click", () => Smoke.lancer());
  $("smoke-arreter").addEventListener("click", () => Smoke.arreter());
  $("bouton-stabilite").addEventListener("click", testerStabilite);
  $("bouton-batrang").addEventListener("click", () => Batrang.proposer());
  $("batrang-fermer").addEventListener("click", () => Batrang.fenetre().close());
  $("batrang-lancer").addEventListener("click", () => Batrang.lancer());
  // Après une chasse : la fenêtre des bugs à confirmer. Elle s'ouvre par son bouton, ou depuis le résultat d'une chasse
  $("bouton-bugs").addEventListener("click", () => Bugs.ouvrir());
  $("bugs-fermer").addEventListener("click", () => Bugs.fenetre().close());
  $("bugs-moteur").addEventListener("change", () => Bugs.afficher());
  document.addEventListener("alfred:bugs", (e) => Bugs.ouvrir(e.detail && e.detail.chasse));
  document.addEventListener("alfred:chasse-finie", () => Bugs.recompter());
  $("bouton-audit").addEventListener("click", () => Audit.ouvrir());
  $("audit-fermer").addEventListener("click", () => Audit.fenetre().close());
  $("audit-lancer").addEventListener("click", () => Audit.lancer());
  $("audit-arreter").addEventListener("click", () => Audit.arreter());
  $("bouton-tension").addEventListener("click", () => Tension.ouvrir());
  $("tension-fermer").addEventListener("click", () => Tension.fenetre().close());
  $("tension-url").addEventListener("input", () => Tension.majAutorisation());
  $("tension-lancer").addEventListener("click", () => Tension.lancer());
  $("tension-demo").addEventListener("click", () => Tension.lancer(true));
  $("tension-arreter").addEventListener("click", () => Tension.arreter());
  $("bouton-synthese").addEventListener("click", () => Synthese.ouvrir());
  $("synthese-fermer").addEventListener("click", () => Synthese.fenetre().close());
  $("synthese-lancer").addEventListener("click", () => Synthese.lancer());
  $("option-modele").addEventListener("change", () => Modele.choisir());
  $("option-oracle-modele").addEventListener("change", () => Modele.choisirOracle());
  $("propositions-fermer").addEventListener("click", () => Propositions.fenetre().close());
  $("onglet-site").addEventListener("click", () => Propositions.choisirOnglet("site"));
  $("onglet-story").addEventListener("click", () => Propositions.choisirOnglet("story"));
  $("prop-lancer").addEventListener("click", () => Propositions.lancer());
  $("prop-dicter").addEventListener("click", () => Propositions.dicter());
  $("prop-url").addEventListener("input", () => Propositions.majMoteur());
  $("prop-oracle").addEventListener("change", () => Propositions.choisirOracle());
  $("prop-modele").addEventListener("change", () => Propositions.choisirModele());
  for (const radio of document.querySelectorAll('input[name="prop-moteur"]')) radio.addEventListener("change", () => Propositions.majMoteur(radio.value));
  $("bouton-micro").addEventListener("click", () => Ecoute.basculer());
  $("bouton-voix").addEventListener("click", () => {
    Parole.active = !Parole.active;
    memoire.ecrire("voix-active", Parole.active ? "oui" : "non");
    majBoutonVoix();
    if (Parole.active) Parole.dire("Voix activée. À votre service.", { important: true });
    else Parole.taire();
  });
  $("bouton-accueil").addEventListener("click", () => {
    accueil();
    for (const zone of document.querySelectorAll("main > section")) zone.scrollTop = 0;
    window.scrollTo(0, 0);
  });
  $("bouton-reglages").addEventListener("click", () => { Redemarrage.reglages(); Reglages.ouvrir(); });
  // Redémarrer pour charger une mise à jour : depuis le bandeau qui l'annonce, ou depuis les réglages
  $("bandeau-maj-redemarrer").addEventListener("click", () => Redemarrage.demander((raison) => annoncer(raison, { important: true })));
  $("reglage-redemarrer").addEventListener("click", () => Redemarrage.demander((raison) => { $("reglage-version-message").textContent = raison; }));
  $("bouton-quitter").addEventListener("click", quitter);
  $("reglages-fermer").addEventListener("click", () => $("fenetre-reglages").close());
  const surEntree = (champ, action) => champ.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); action(); } });
  const depuisReglages = () => enregistrerMaitre($("reglage-prenom").value, $("reglage-message"));
  const depuisAccueil = () => enregistrerMaitre($("presentation-nom").value, $("presentation-message"));
  $("reglage-enregistrer").addEventListener("click", depuisReglages);
  $("presentation-enregistrer").addEventListener("click", depuisAccueil);
  surEntree($("reglage-prenom"), depuisReglages);
  surEntree($("presentation-nom"), depuisAccueil);
  $("reglage-voix").addEventListener("change", (e) => {
    memoire.ecrire("voix-nom", e.target.value);
    Parole.enPanne = false;  // une voix choisie à la main est essayée, même après une panne de la voix en ligne
    Parole.choisir(e.target.value);
    Reglages.noteVoix();
  });
  $("reglage-essai").addEventListener("click", () => Parole.dire(salutation(), { important: true, interrompre: true }));
  $("reglage-oublier-adresses").addEventListener("click", () => {
    Adresses.oublier();
    $("reglage-adresses-message").textContent = "Adresses oubliées.";
  });
  $("fichier-fermer").addEventListener("click", () => $("fenetre-fichier").close());
  // Bouton Fermer comme touche Échap. L'événement arrive un instant après : si la fenêtre a déjà rouvert, on ne vide rien
  $("fenetre-fichier").addEventListener("close", () => { if (!$("fenetre-fichier").open) viderPage(); });
  $("fichier-copier").addEventListener("click", () => copier($("fichier-copier"), texteDuFichier()));
  $("fichier-commande-copier").addEventListener("click", () => copier($("fichier-commande-copier"), $("fichier-commande-texte").textContent));
  for (const radio of document.querySelectorAll('input[name="moteur"]')) radio.addEventListener("change", () => ajusterMoteur(radio.value));
  $("option-pause").addEventListener("input", () => { etat.pauseTouchee = true; });
  // Navigateur et appareil : gardés d'une visite à l'autre, sur cet ordinateur
  $("option-navigateur").value = memoire.lire("navigateur", "chromium");
  if (!$("option-navigateur").value) $("option-navigateur").value = "chromium";
  choisirAppareil(memoire.lire("appareil", ""));
  $("option-navigateur").addEventListener("change", (e) => memoire.ecrire("navigateur", e.target.value));
  // Oracle interdit (application confidentielle) : le choix reste, même après un rechargement de la page
  $("option-oracle").checked = memoire.lire("oracle", "oui") !== "non";
  $("option-oracle").addEventListener("change", (e) => memoire.ecrire("oracle", e.target.checked ? "oui" : "non"));
  $("option-appareil").addEventListener("change", (e) => memoire.ecrire("appareil", e.target.value));
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !(e.metaKey || e.ctrlKey)) return;
    e.preventDefault();
    if (Propositions.fenetre().open) Propositions.lancer();
    else lancer();
  });
}

// --- Présence et arrêt ----------------------------------------------------------------
// Lancé par Alfred.app, Alfred s'arrête seul quelques minutes après la fermeture de sa dernière fenêtre :
// la page lui signale qu'elle est ouverte, toutes les 30 secondes.
let presence = null;
function signalerPresence() {
  fetch("/api/presence", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
    .then((reponse) => reponse.json()).then(verifierDepart).catch(() => {});
}
// Alfred a redémarré depuis le chargement de cette page (mise à jour, relance) : ses scripts datent d'avant. La page se
// recharge seule ; si une fenêtre est ouverte (un cas en cours de rédaction), elle prévient au lieu de tout fermer.
function verifierDepart(signal) {
  if (etat.statut && signal.depart === etat.statut.depart) Redemarrage.signaler(signal.mise_a_jour);  // installée depuis le chargement
  if (Redemarrage.enCours) return;  // la page attend déjà le nouvel Alfred, et se rechargera elle-même
  if (!signal.depart || !etat.statut || !etat.statut.depart || signal.depart === etat.statut.depart) return;
  if (document.querySelector("dialog[open]")) {
    return annoncer("Alfred a redémarré : rechargez cette page (touche F5) pour retrouver sa dernière version.", { parler: false });
  }
  location.reload();
}
function suivrePresence() {
  signalerPresence();
  presence = setInterval(signalerPresence, 30_000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && presence) signalerPresence(); });
}

let confirmation = null;
async function quitter() {
  const bouton = $("bouton-quitter");
  if (bouton.dataset.confirmer !== "1") {  // premier clic : demander confirmation, sans fenêtre du navigateur
    bouton.dataset.confirmer = "1";
    const mission = etat.mission && !etat.mission.fini;
    $("bouton-quitter-texte").textContent = mission ? "Arrêter la mission et quitter ?" : "Confirmer";
    bouton.setAttribute("aria-label", "Confirmer : quitter Alfred");
    confirmation = setTimeout(() => {
      bouton.dataset.confirmer = "";
      $("bouton-quitter-texte").textContent = "Quitter";
      bouton.setAttribute("aria-label", "Quitter Alfred");
    }, 4000);
    return;
  }
  clearTimeout(confirmation);
  bouton.disabled = true;
  try {
    await api("/api/quitter", { method: "POST", corps: {} });
  } catch (erreur) {
    bouton.disabled = false;
    bouton.dataset.confirmer = "";
    $("bouton-quitter-texte").textContent = "Quitter";
    annoncer(erreur.message, { parler: false });
    return;
  }
  clearInterval(presence);
  presence = null;
  Parole.taire();
  if (Ecoute.session) Ecoute.session.abort();
  $("arret").hidden = false;
  document.title = "Alfred · arrêté";
  setTimeout(() => window.close(), 1200);  // fenêtre d'application ouverte par Alfred.app : elle se ferme
}

async function demarrer() {
  brancher();
  suivrePresence();
  Parole.init();
  majBoutonVoix();
  majRole();
  $("bouton-micro").hidden = !Ecoute.disponible;
  try {
    etat.statut = await api("/api/status");
    Redemarrage.signaler(etat.statut.mise_a_jour);  // une mise à jour installée depuis le démarrage d'Alfred : à charger
    Bugs.compter(etat.statut.batrang ? etat.statut.batrang.a_decider : 0);  // des bugs de Batrang attendent une décision
    etat.maxEtapes = etat.statut.max_steps;
    Cadran.construire(etat.maxEtapes);
    Cadran.allumer();
    await chargerCas();
    changerEtat("pret");
    majRole();
    annoncer(salutation(), { parler: false });
    if (etat.statut.saluer) saluerAuPremierGeste();  // Windows, Linux : pas de voix système, la page salue elle-même
    // Premier lancement sur cet ordinateur : Alfred demande le prénom de son maître.
    const maitre = etat.statut.maitre;
    $("presentation").hidden = Boolean(maitre.nom);
    $("presentation-nom").value = maitre.suggestion || "";
    const enCours = etat.statut.mission;
    if (enCours && enCours.running) suivre(enCours.id);  // page rechargée pendant une mission
    if (etat.statut.smoke && etat.statut.smoke.statut === "en_cours") Smoke.suivre(etat.statut.smoke);
    if (etat.statut.audit && etat.statut.audit.statut === "en_cours") Audit.suivre(etat.statut.audit);
    if (etat.statut.tension && etat.statut.tension.statut === "en_cours") Tension.suivre(etat.statut.tension);
  } catch (erreur) {
    Cadran.construire(etat.maxEtapes);
    changerEtat("erreur");
    annoncer(erreur.message, { parler: false });
  }
}

// Utilisé par les tests de l'interface
window.Alfred = { comprendre, executer, etat, Propositions, Smoke, Audit, Tension, Synthese, Batrang, Bugs, Modele, Adresses, Redemarrage, converser,
                  executerAction };
demarrer();
