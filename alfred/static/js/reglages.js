// La fenêtre des réglages.

import { $, etat } from "./outils.js";
import { Parole } from "./voix.js";

// --- Réglages -----------------------------------------------------------------------
export const Reglages = {
  remplirVoix() {
    const choix = $("reglage-voix");
    choix.replaceChildren();
    if (!Parole.liste.length) {
      choix.append(new Option("Aucune voix française trouvée sur cet ordinateur", ""));
      choix.disabled = true;
      return;
    }
    choix.disabled = false;
    for (const v of Parole.liste) choix.append(new Option(`${v.name} (${v.lang})`, v.name, false, Parole.voix === v));
  },
  ouvrir() {
    const maitre = etat.statut ? etat.statut.maitre : null;
    $("reglage-prenom").value = maitre ? maitre.nom || maitre.suggestion || "" : "";
    $("reglage-ordinateur").textContent = maitre ? `Ordinateur : ${maitre.ordinateur}. Le prénom est enregistré dans le fichier .env de cet ordinateur : chaque installation d'Alfred connaît son maître.` : "";
    $("reglage-message").textContent = "";
    this.remplirVoix();
    $("fenetre-reglages").showModal();
  },
};

export function majBoutonVoix() {
  $("bouton-voix").setAttribute("aria-pressed", String(Parole.active));
  $("bouton-voix-texte").textContent = Parole.active ? "Voix activée" : "Voix coupée";
  $("bouton-voix").querySelector(".ondes").style.opacity = Parole.active ? "1" : "0";
}

export function majRole() {
  const nom = etat.statut && etat.statut.maitre ? etat.statut.maitre.nom : null;
  $("marque-role").textContent = nom ? `au service de ${nom}` : "assistant de test";
}
