// Les adresses déjà lancées, proposées sous chaque champ d'adresse. Gardées par le navigateur de cet ordinateur :
// elles ne partent ni au serveur, ni au modèle.

import { $, etat, memoire } from "./outils.js";

const MAX = 30;

// Sans identifiants, ni paramètres, ni ancre : on ne garde pas un jeton ou un mot de passe écrit dans une adresse.
export function nettoyer(adresse) {
  try {
    const lue = new URL(String(adresse).trim());
    return /^https?:$/.test(lue.protocol) ? lue.origin + lue.pathname : "";
  } catch { return ""; }
}

export const Adresses = {
  lire() {
    try {
      const liste = JSON.parse(memoire.lire("adresses", "[]"));
      return Array.isArray(liste) ? liste.filter((a) => typeof a === "string") : [];
    } catch { return []; }
  },
  // La plus récente d'abord, sans doublon
  retenir(adresse) {
    const propre = nettoyer(adresse);
    if (!propre) return;
    memoire.ecrire("adresses", JSON.stringify([propre, ...this.lire().filter((a) => a !== propre)].slice(0, MAX)));
    this.afficher();
  },
  oublier() {
    memoire.ecrire("adresses", "[]");
    this.afficher();
  },
  // La liste commune à tous les champs d'adresse : les adresses retenues, puis les sites des cas de test
  afficher() {
    const liste = $("adresses-connues");
    const vues = new Set();
    liste.replaceChildren();
    for (const adresse of [...this.lire(), ...etat.cas.map((c) => nettoyer(c.url))]) {
      if (!adresse || vues.has(adresse)) continue;
      vues.add(adresse);
      const option = document.createElement("option");
      option.value = adresse;
      liste.append(option);
    }
  },
};
