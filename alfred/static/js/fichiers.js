// Les fichiers générés : tests, rapport, fiche d'anomalie.

import { $, etat } from "./outils.js";
import { annoncer } from "./voix.js";

// --- Fichiers générés ---------------------------------------------------------------
const TITRES_FICHIERS = {
  rapport: "Rapport de la mission", pytest: "Test pytest généré", robot: "Test Robot Framework généré",
  gherkin: "Scénario Gherkin généré", robot_bdd: "Scénario Gherkin, exécutable avec Robot Framework",
  anomalie: "Fiche d'anomalie", postman: "Collection Postman des appels d'API",
  message: "Message pour le PO",  // le point de recette en texte, à coller dans un mail
};

// url : un fichier d'une exécution passée, trouvé par Alfred (« ouvre la fiche d'anomalie de CT-14 »)
export async function ouvrirFichier(nom, url = etat.fichiers[nom], titreCas = "") {
  if (!url) return annoncer("Il n'y a pas encore de fichier : lancez d'abord une mission.", { important: true });
  const titre = titreCas ? `${TITRES_FICHIERS[nom]} : ${titreCas}` : TITRES_FICHIERS[nom];
  // Le rapport a sa page, mise en forme : elle s'affiche ici, dans la fenêtre, que la demande vienne d'un clic, d'une
  // phrase ou de la voix (un navigateur refuse d'ouvrir un onglet sans clic). Le lien « Ouvrir en grand » mène à l'onglet.
  // Une exécution d'avant cette page n'a que son texte.
  if (nom === "rapport") {
    const page = url === etat.fichiers.rapport ? etat.fichiers.rapport_html : /\.html$/.test(url) ? url : null;
    if (page) return montrer(titre, { page });
  }
  let texte;
  try {
    const reponse = await fetch(url);
    if (!reponse.ok) throw new Error();
    texte = await reponse.text();
  } catch { return annoncer("Je n'arrive pas à ouvrir ce fichier.", { important: true }); }
  montrer(titre, { texte });
}

// Une page écrite par Alfred (la chasse de Batrang) : dans la fenêtre, comme le rapport d'une mission
export function ouvrirPage(titre, page) { montrer(titre, { page }); }

// La fenêtre montre soit un texte (test généré, fiche), soit la page d'un rapport dans son cadre.
function montrer(titre, { texte = "", page = "" }) {
  const fenetre = $("fenetre-fichier");
  $("fichier-titre").textContent = titre;
  $("fichier-page").title = titre;
  $("fichier-contenu").textContent = texte;
  $("fichier-contenu").hidden = $("fichier-copier").hidden = Boolean(page);
  $("fichier-copier").textContent = "Copier";
  $("fichier-page").hidden = $("fichier-onglet").hidden = !page;
  fenetre.classList.toggle("page", Boolean(page));
  if (page) { $("fichier-page").src = page; $("fichier-onglet").href = page; }
  else viderPage();
  if (!fenetre.open) fenetre.showModal();
}

// À la fermeture, le cadre est vidé : rien du rapport ne reste chargé derrière la fenêtre.
export function viderPage() {
  $("fichier-page").removeAttribute("src");
  $("fichier-onglet").removeAttribute("href");
}
