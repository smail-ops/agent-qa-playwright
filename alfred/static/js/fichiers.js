// Les fichiers générés : tests, rapport, fiche d'anomalie.

import { $, etat } from "./outils.js";
import { annoncer } from "./voix.js";

// --- Fichiers générés ---------------------------------------------------------------
const TITRES_FICHIERS = {
  rapport: "Rapport de la mission", pytest: "Test pytest généré", robot: "Test Robot Framework généré",
  gherkin: "Scénario Gherkin généré", robot_bdd: "Scénario Gherkin, exécutable avec Robot Framework",
  anomalie: "Fiche d'anomalie", postman: "Collection Postman des appels d'API",
};

// url : un fichier d'une exécution passée, trouvé par Alfred (« ouvre la fiche d'anomalie de CT-14 »)
export async function ouvrirFichier(nom, url = etat.fichiers[nom], titreCas = "") {
  if (!url) return annoncer("Il n'y a pas encore de fichier : lancez d'abord une mission.", { important: true });
  // Le rapport a sa page, mise en forme : elle s'ouvre dans un onglet. Si le navigateur refuse l'onglet (commande
  // vocale, sans clic), ou pour une exécution d'avant cette page, le texte du rapport s'affiche ici.
  if (nom === "rapport") {
    const page = url === etat.fichiers.rapport ? etat.fichiers.rapport_html : /\.html$/.test(url) ? url : null;
    const onglet = page ? window.open(page, "_blank") : null;
    if (onglet) { onglet.opener = null; return; }
    if (page) url = page.replace(/\.html$/, ".md");
  }
  let texte;
  try {
    const reponse = await fetch(url);
    if (!reponse.ok) throw new Error();
    texte = await reponse.text();
  } catch { return annoncer("Je n'arrive pas à ouvrir ce fichier.", { important: true }); }
  $("fichier-titre").textContent = titreCas ? `${TITRES_FICHIERS[nom]} : ${titreCas}` : TITRES_FICHIERS[nom];
  $("fichier-contenu").textContent = texte;
  $("fichier-copier").textContent = "Copier";
  $("fenetre-fichier").showModal();
}
