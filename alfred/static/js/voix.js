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
  init() {
    if (!this.disponible) return;
    const charger = () => {
      this.liste = speechSynthesis.getVoices().filter((v) => (v.lang || "").toLowerCase().startsWith("fr"));
      this.choisir(memoire.lire("voix-nom"));
      Reglages.remplirVoix();
    };
    charger();
    speechSynthesis.addEventListener("voiceschanged", charger);
  },
  choisir(nom) {
    this.voix = this.liste.find((v) => v.name === nom)
      || this.liste.find((v) => /thomas|daniel|nicolas|henri|paul/i.test(v.name) && v.lang === "fr-FR")
      || this.liste.find((v) => v.lang === "fr-FR") || this.liste[0] || null;
  },
  // Une phrase secondaire est abandonnée si Alfred parle déjà : sa voix ne prend jamais de retard.
  dire(texte, { important = false, interrompre = false } = {}) {
    if (!this.disponible || !this.active || !texte) return;
    if (interrompre) speechSynthesis.cancel();
    else if (!important && (speechSynthesis.speaking || speechSynthesis.pending)) return;
    const phrase = new SpeechSynthesisUtterance(texte.replace(/[«»]/g, ""));
    phrase.lang = this.voix ? this.voix.lang : "fr-FR";
    if (this.voix) phrase.voice = this.voix;
    phrase.rate = 1.05;
    phrase.pitch = 0.95;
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
    session.onresult = (e) => {
      const texte = e.results[0][0].transcript;
      if (!enMission) changerEtat(etat.etatAvantEcoute);
      if (surTexte) return surTexte(texte);
      $("vous").hidden = false;
      $("vous").textContent = `Vous : « ${texte} »`;
      executer(comprendre(texte), texte);
    };
    session.onerror = (e) => {
      const messages = {
        "not-allowed": "Le micro est refusé. Autorisez-le pour cette page dans les réglages du navigateur.",
        "no-speech": "Je n'ai rien entendu. Appuyez sur le micro, puis parlez.",
        network: "La reconnaissance vocale de ce navigateur a besoin d'Internet.",
      };
      if (e.error !== "aborted") annoncer(messages[e.error] || "La reconnaissance vocale s'est interrompue.", { important: true });
    };
    session.onend = () => {
      this.session = null;
      bouton.setAttribute("aria-pressed", "false");
      if (!enMission && document.body.dataset.etat === "ecoute") changerEtat(etat.etatAvantEcoute);
    };
    session.start();
  },
};
