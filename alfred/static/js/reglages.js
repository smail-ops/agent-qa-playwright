// La fenêtre des réglages.

import { $, EDGE, etat, WINDOWS } from "./outils.js";
import { Parole } from "./voix.js";

// --- Réglages -----------------------------------------------------------------------
export const Reglages = {
  remplirVoix() {
    const choix = $("reglage-voix");
    choix.replaceChildren();
    this.noteVoix();
    if (!Parole.liste.length) {
      choix.append(new Option("Aucune voix française trouvée sur cet ordinateur", ""));
      choix.disabled = true;
      return;
    }
    choix.disabled = false;
    for (const v of Parole.liste) choix.append(new Option(`${v.name} (${v.lang})`, v.name, false, Parole.voix === v));
  },
  // Sous la liste des voix : pourquoi Alfred a changé de voix, ou comment en avoir une plus naturelle.
  noteVoix() {
    const note = $("reglage-voix-note");
    const naturelle = Parole.liste.some((v) => /natural/i.test(v.name));
    note.replaceChildren();
    if (Parole.enPanne) note.append("La voix en ligne ne répond pas : Alfred parle avec une voix de l'ordinateur.");
    else if (WINDOWS && !EDGE && Parole.liste.length && !naturelle) {
      const lien = document.createElement("a");
      lien.href = `microsoft-edge:${location.origin}/`;  // Windows ouvre Edge sur cette adresse, quel que soit le navigateur par défaut
      lien.textContent = "ouvrir Alfred dans Edge";
      note.append("Ces voix sont celles de Windows. Microsoft Edge en a de plus naturelles : ", lien, ".");
    }
    note.hidden = !note.childNodes.length;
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
