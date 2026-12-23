// La voix d'Alfred : ce qu'il dit (synthèse vocale du navigateur) et ce qu'il entend (micro).

import { $, api, etat, memoire } from "./outils.js";
import { changerEtat } from "./cadran.js";
import { comprendre, executer } from "./commandes.js";
import { majRole, Reglages } from "./reglages.js";

// --- La voix d'Alfred ---------------------------------------------------------------
export const Parole = {
  disponible: "speechSynthesis" in window,
  active: memoire.lire("voix-active", "oui") === "oui",
  voix: null,
  liste: [],
  enPanne: false,  // la voix en ligne n'a pas répondu : Alfred parle avec une voix de l'ordinateur
  init() {
    if (!this.disponible) return;
    const charger = () => {
      // Dans Chrome, une voix « Google » s'arrête après la première phrase ou au bout de 15 secondes, sans erreur,
      // et plus rien ne sort ensuite : Alfred ne la garde que s'il n'a aucune autre voix française.
      const francaises = speechSynthesis.getVoices().filter((v) => (v.lang || "").toLowerCase().startsWith("fr"));
      const fiables = francaises.filter((v) => !/^google/i.test(v.name));
      this.liste = fiables.length ? fiables : francaises;
      this.choisir(memoire.lire("voix-nom"));
      Reglages.remplirVoix();
    };
    charger();
    speechSynthesis.addEventListener("voiceschanged", charger);
    window.addEventListener("online", () => { this.enPanne = false; Reglages.noteVoix(); });  // Internet revient
  },
  // La meilleure voix d'une liste. Dans l'ordre : une voix « Natural » d'Edge, les seules qui ne font pas robot sous
  // Windows ; une voix du Mac ; une voix de l'ordinateur.
  preferee(voix) {
    const france = voix.filter((v) => v.lang === "fr-FR");
    const naturelles = france.filter((v) => /natural/i.test(v.name));
    return naturelles.find((v) => /henri/i.test(v.name)) || naturelles[0]
      || france.find((v) => /thomas|daniel|nicolas/i.test(v.name))
      || france.find((v) => /paul/i.test(v.name))
      || france[0] || voix[0] || null;
  },
  // La voix choisie dans les réglages passe avant.
  choisir(nom) {
    this.voix = this.liste.find((v) => v.name === nom) || this.preferee(this.liste);
  },
  // Une voix en ligne ne parle pas sans Internet : Alfred prend alors une voix installée sur l'ordinateur.
  secours() {
    return this.preferee(this.liste.filter((v) => v.localService !== false));
  },
  // Une phrase secondaire est abandonnée si Alfred parle déjà : sa voix ne prend jamais de retard.
  dire(texte, { important = false, interrompre = false } = {}) {
    if (!this.disponible || !this.active || !texte) return;
    if (interrompre) speechSynthesis.cancel();
    else if (!important && (speechSynthesis.speaking || speechSynthesis.pending)) return;
    const enLigne = this.voix && this.voix.localService === false;
    const coupee = enLigne && (this.enPanne || navigator.onLine === false);
    this.prononcer(texte.replace(/[«»]/g, ""), (coupee && this.secours()) || this.voix);
  },
  prononcer(texte, voix) {
    const phrase = new SpeechSynthesisUtterance(texte);
    phrase.lang = voix ? voix.lang : "fr-FR";
    if (voix) phrase.voice = voix;
    phrase.rate = 1.05;
    phrase.pitch = 0.95;
    phrase.onerror = (e) => {
      // Une phrase coupée par la suivante, ou refusée avant le premier clic, n'est pas une panne de la voix.
      const panne = !["canceled", "interrupted", "not-allowed"].includes(e.error);
      const secours = this.secours();
      if (!panne || !voix || voix.localService !== false || !secours) return;
      this.enPanne = true;  // jusqu'au retour d'Internet, ou jusqu'à ce qu'on choisisse une voix dans les réglages
      Reglages.noteVoix();
      this.prononcer(texte, secours);  // la phrase n'est pas perdue
    };
    speechSynthesis.speak(phrase);
  },
  taire() { if (this.disponible) speechSynthesis.cancel(); },
};

export function annoncer(texte, options = {}) {
  if (!texte) return;
  const voix = $("voix");
  voix.classList.add("change");
  setTimeout(() => { voix.textContent = texte; voix.classList.remove("change"); }, 160);
  if (options.parler !== false) Parole.dire(texte, options);
}

// La salutation vient du serveur : il connaît le maître de cet ordinateur (fichier .env).
export function salutation() {
  return (etat.statut && etat.statut.salutation) || "Bonjour. Je suis Alfred, votre assistant de test.";
}

// Sans voix système (Windows, Linux), la page salue elle-même, au premier clic ou à la première touche :
// un navigateur n'a pas le droit de parler avant. Certains gestes ne comptent pas pour lui (la touche Échap,
// le doigt qui se pose sur un écran tactile) : Alfred attend alors le suivant.
export function saluerAuPremierGeste() {
  const gestes = ["pointerdown", "pointerup", "keydown"];
  const saluer = () => {
    if (navigator.userActivation && !navigator.userActivation.hasBeenActive) return;
    for (const geste of gestes) document.removeEventListener(geste, saluer, true);
    Parole.dire(salutation());
  };
  for (const geste of gestes) document.addEventListener(geste, saluer, true);
}

// « Qui es-tu ? » : la réponse vient aussi du serveur, sans IA, avec ou sans clé d'API.
export function identite() {
  return (etat.statut && etat.statut.identite) || "Je suis Alfred, le majordome de votre agent de test.";
}

export async function enregistrerMaitre(nom, message) {
  try {
    const r = await api("/api/maitre", { method: "POST", corps: { nom } });
    etat.statut.maitre.nom = r.nom;
    etat.statut.salutation = r.salutation;
    etat.statut.identite = r.identite;
    message.dataset.ton = "ok";
    message.textContent = "Enregistré sur cet ordinateur.";
    $("presentation").hidden = true;
    majRole();
    annoncer(`Très bien, ${r.nom}. Je m'en souviendrai sur cet ordinateur.`, { important: true, interrompre: true });
  } catch (erreur) {
    message.dataset.ton = "alerte";
    message.textContent = erreur.message;
  }
}

export const Ecoute = {
  Reconnaissance: window.SpeechRecognition || window.webkitSpeechRecognition,
  get disponible() { return Boolean(this.Reconnaissance); },
  session: null,
  // Par défaut, la phrase entendue est une commande. Pour une dictée, surTexte reçoit le texte et bouton s'allume.
  basculer(surTexte = null, bouton = $("bouton-micro")) {
    if (this.session) { this.session.abort(); return; }
    const session = new this.Reconnaissance();
    session.lang = "fr-FR";
    session.interimResults = false;
    session.maxAlternatives = 1;
    this.session = session;
    Parole.taire();
    bouton.setAttribute("aria-pressed", "true");
    const enMission = etat.mission && !etat.mission.fini;
    if (!enMission) { etat.etatAvantEcoute = document.body.dataset.etat; changerEtat("ecoute"); }
    let suite = false;  // une phrase ou une erreur est arrivée : sinon la reconnaissance s'est arrêtée sans rien dire
    session.onresult = (e) => {
      suite = true;
      const texte = e.results[0][0].transcript;
      if (!enMission) changerEtat(etat.etatAvantEcoute);
      if (surTexte) return surTexte(texte);
      $("vous").hidden = false;
      $("vous").textContent = `Vous : « ${texte} »`;
      executer(comprendre(texte), texte);
    };
    const messages = {
      "not-allowed": "Le micro est refusé. Autorisez-le pour cette page dans les réglages du navigateur.",
      "no-speech": "Je n'ai rien entendu. Appuyez sur le micro, puis parlez.",
      "audio-capture": "Aucun micro trouvé sur cet ordinateur. Écrivez votre phrase à la place.",
      "service-not-allowed": "Ce navigateur n'autorise pas la reconnaissance vocale. Écrivez votre phrase à la place.",
      // Le navigateur fait reconnaître la voix par un service en ligne : sans Internet, ou si ce service est bloqué, il n'entend rien.
      network: navigator.onLine === false ? "La reconnaissance vocale de ce navigateur a besoin d'Internet."
        : "La reconnaissance vocale de ce navigateur ne répond pas. Écrivez votre phrase à la place.",
    };
    session.onerror = (e) => {
      suite = true;
      if (e.error !== "aborted") annoncer(messages[e.error] || "La reconnaissance vocale s'est interrompue.", { important: true });
    };
    session.onend = () => {
      this.session = null;
      bouton.setAttribute("aria-pressed", "false");
      if (!enMission && document.body.dataset.etat === "ecoute") changerEtat(etat.etatAvantEcoute);
      if (!suite) annoncer(messages["no-speech"], { important: true });  // Alfred ne reste pas muet
    };
    session.start();
  },
};
