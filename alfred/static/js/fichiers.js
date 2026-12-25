// Les fichiers générés : tests, rapport, fiche d'anomalie, collection Postman. Chacun s'ouvre dans la même fenêtre, qui
// dit à quoi il sert, donne la commande qui le lance, et le montre en couleurs sans jamais changer son texte.

import { $, element, etat } from "./outils.js";
import { annoncer } from "./voix.js";
import { colorer } from "./couleurs.js";

const LANCER = "À lancer depuis le dossier du projet :";
const FICHIERS = {
  rapport: { titre: "Rapport de la mission" },
  pytest: {
    titre: "Test pytest généré", langage: "python",
    usage: "Ce test rejoue le parcours sans IA, avec Playwright.", lancer: LANCER,
    // Un test joué avec Firefox ou WebKit le dit dans son en-tête : la commande garde ce navigateur, et rien d'autre du fichier
    commande: (chemin, texte) => `pytest "${chemin}"${(/Lancement : pytest \S+( --browser (?:chromium|firefox|webkit))[ \t]*$/m.exec(texte) || ["", ""])[1]}`,
  },
  robot: {
    titre: "Test Robot Framework généré", langage: "robot",
    usage: "Ce test rejoue le parcours sans IA, avec Robot Framework et SeleniumLibrary.", lancer: LANCER,
    commande: (chemin) => `robot "${chemin}"`,
  },
  gherkin: {
    titre: "Scénario Gherkin généré", langage: "gherkin",
    usage: "Le parcours en langage métier : à relire avec le PO, ou à joindre au ticket. Pour le lancer, ouvrez « Gherkin pour Robot ».",
  },
  robot_bdd: {
    titre: "Scénario Gherkin, exécutable avec Robot Framework", langage: "robot",
    usage: "Le scénario Gherkin, exécutable tel quel avec Robot Framework.", lancer: LANCER,
    commande: (chemin) => `robot "${chemin}"`,
  },
  anomalie: { titre: "Fiche d'anomalie", usage: "La fiche en texte : à coller dans un ticket." },
  postman: {
    titre: "Collection Postman des appels d'API", langage: "json",
    usage: "Les appels d'API faits par la page pendant le test, avec leurs vérifications.",
    lancer: "À rejouer avec Newman (il faut Node.js), depuis le dossier du projet :",
    commande: (chemin) => `npx newman run "${chemin}" -e "${environnement(chemin)}"`,
  },
};

let aCopier = "";  // ce que donne le bouton « Copier » : le texte du fichier affiché, ou celui de la page (son Markdown)
export function texteDuFichier() { return aCopier; }

export async function copier(bouton, texte) {
  try { await navigator.clipboard.writeText(texte); bouton.textContent = "Copié"; }
  catch { bouton.textContent = "Copie impossible"; }
}

async function lire(url) {
  try {
    const reponse = await fetch(url);
    return reponse.ok ? await reponse.text() : null;
  } catch { return null; }
}

// url : un fichier d'une exécution passée, trouvé par Alfred (« ouvre la fiche d'anomalie de CT-14 »)
export async function ouvrirFichier(nom, url = etat.fichiers[nom], titreCas = "") {
  if (!url) return annoncer("Il n'y a pas encore de fichier : lancez d'abord une mission.", { important: true });
  const titre = titreCas ? `${FICHIERS[nom].titre} : ${titreCas}` : FICHIERS[nom].titre;
  // Le rapport et la fiche d'anomalie ont leur page, mise en forme : elle s'affiche ici, dans la fenêtre, que la demande
  // vienne d'un clic, d'une phrase ou de la voix (un navigateur refuse d'ouvrir un onglet sans clic). Le lien « Ouvrir
  // en grand » mène à l'onglet. Une exécution d'avant cette page n'a que son texte.
  if (nom === "rapport" || nom === "anomalie") {
    const page = url === etat.fichiers[nom] ? etat.fichiers[`${nom}_html`] : /\.html$/.test(url) ? url : null;
    // Le texte de la page est son fichier Markdown : celui de la mission, ou celui d'à côté pour une exécution passée
    if (page) return montrerPage(titre, page, page === url ? url.replace(/\.html$/, ".md") : url);
  }
  const texte = await lire(url);
  if (texte === null) return annoncer("Je n'arrive pas à ouvrir ce fichier.", { important: true });
  montrerTexte(nom, titre, url, texte);
}

// Une page écrite par Alfred (la chasse de Batrang, le point pour le PO) : dans la fenêtre, comme le rapport d'une mission.
// texte : l'adresse de sa version en texte, s'il y en a une, pour le bouton « Copier le texte ».
export function ouvrirPage(titre, page, texte = "") { montrerPage(titre, page, texte); }

// Avant chaque affichage : la fenêtre ne garde rien du fichier précédent.
function vider() {
  for (const id of ["fichier-page", "fichier-onglet", "fichier-telecharger", "fichier-copier", "fichier-usage", "fichier-commande",
                    "fichier-chemin", "fichier-plus", "fichier-appels", "fichier-contenu"]) $(id).hidden = true;
  $("fichier-contenu").replaceChildren();
  $("fichier-contenu").removeAttribute("data-langage");
  $("fichier-appels-liste").replaceChildren();
  $("fichier-copier").textContent = "Copier";
  $("fichier-commande-copier").textContent = "Copier la commande";
}

function afficher(titre, enPage) {
  const fenetre = $("fenetre-fichier");
  $("fichier-titre").textContent = titre;
  $("fichier-page").title = titre;
  fenetre.classList.toggle("page", enPage);
  if (!fenetre.open) fenetre.showModal();
}

// La page d'un rapport, d'une fiche ou d'une chasse, dans son cadre. texte : l'adresse de son Markdown, s'il y en a un.
function montrerPage(titre, page, texte = "") {
  vider();
  $("fichier-page").hidden = $("fichier-onglet").hidden = false;
  $("fichier-page").src = page;
  $("fichier-onglet").href = page;
  if (texte) proposerLeTexte(texte, page);
  afficher(titre, true);
}

// Le texte d'une page, pour un ticket ou un mail. Il est lu d'avance : au clic, « Copier le texte » n'a plus qu'à le donner
// (un navigateur refuse de copier longtemps après le clic). Sans texte lisible, pas de bouton.
async function proposerLeTexte(url, page) {
  const texte = await lire(url);
  if (texte === null || $("fichier-page").getAttribute("src") !== page) return;  // la fenêtre montre déjà autre chose
  aCopier = texte;
  $("fichier-copier").textContent = "Copier le texte";
  $("fichier-copier").hidden = false;
}

// Un fichier en texte : un test, un scénario, une collection, un message.
function montrerTexte(nom, titre, url, texte) {
  const infos = FICHIERS[nom];
  vider();
  viderPage();
  const contenu = $("fichier-contenu");
  contenu.hidden = false;
  if (infos.langage) afficherCode(contenu, texte, infos.langage);
  else contenu.textContent = texte;
  aCopier = texte;
  $("fichier-copier").hidden = false;
  const fichier = nomDuFichier(url);
  $("fichier-telecharger").href = url;  // téléchargé sous le nom du fichier : l'attribut download est dans la page
  $("fichier-telecharger").hidden = false;
  if (infos.usage) modeDEmploi(nom, url, fichier, texte);
  if (nom === "postman") listerLesAppels(texte);
  afficher(titre, false);
}

// Le code, ligne par ligne. Le numéro de chaque ligne est dessiné par la feuille de style : il ne fait pas partie du texte,
// ni pour « Copier », ni pour une sélection à la souris.
function afficherCode(contenu, texte, langage) {
  const lignes = colorer(texte, langage);
  if (!lignes[lignes.length - 1].length) lignes.pop();  // le fichier finit par un saut de ligne : pas de ligne vide en plus
  const fin = texte.endsWith("\n") ? lignes.length : lignes.length - 1;  // les lignes qui finissent par un saut de ligne
  const code = document.createDocumentFragment();  // une collection Postman peut compter des milliers de lignes
  lignes.forEach((morceaux, k) => {
    const ligne = element("span", "ligne");
    ligne.append(...morceaux.map(([classe, mot]) => (classe ? element("span", classe, mot) : mot)), k < fin ? "\n" : "");
    code.append(ligne);
  });
  contenu.replaceChildren(code);
  contenu.dataset.langage = langage;
  contenu.style.setProperty("--chiffres", String(lignes.length).length);
}

function nomDuFichier(url) { return url.split("/").pop(); }

// Où est le fichier sur le disque : dans le dossier de la mission, ou dans celui d'une exécution passée.
function dossierDe(nom, url) {
  if (url === etat.fichiers[nom]) return etat.dossier;
  const passee = /^\/rapports\/([^/]+)\/[^/]+$/.exec(url);
  const racine = etat.statut ? etat.statut.dossier_rapports : "";
  return passee && racine ? `${racine}/${passee[1]}` : "";
}

function environnement(collection) { return collection.replace(/\.postman_collection\.json$/, ".postman_environment.json"); }

// À quoi sert le fichier, puis la commande qui le lance, avec son vrai chemin. Sans dossier connu, pas de commande.
function modeDEmploi(nom, url, fichier, texte) {
  const infos = FICHIERS[nom];
  const dossier = dossierDe(nom, url);
  const chemin = dossier ? `${dossier}/${fichier}` : "";
  const commande = chemin && infos.commande ? infos.commande(chemin, texte) : "";
  $("fichier-usage").hidden = false;
  $("fichier-usage-phrase").textContent = commande ? `${infos.usage} ${infos.lancer}` : infos.usage;
  $("fichier-commande").hidden = !commande;
  $("fichier-commande-texte").textContent = commande;
  $("fichier-chemin").hidden = Boolean(commande) || !chemin;
  $("fichier-chemin").textContent = `Fichier : ${chemin}`;
  if (nom === "postman") {  // Postman importe deux fichiers : la collection et son environnement
    $("fichier-plus").hidden = false;
    $("fichier-plus-texte").textContent = "Dans Postman : Import, puis la collection et son environnement (l'adresse du site, les variables à remplir).";
    $("fichier-environnement").href = environnement(url);
  }
}

// Les appels d'une collection Postman, dans l'ordre : la méthode, l'adresse, la note de l'agent et ce que chaque appel vérifie.
// Une collection rangée en dossiers est parcourue ; un fichier illisible ne donne aucun appel.
export function appelsPostman(texte) {
  let collection;
  try { collection = JSON.parse(texte); } catch { return []; }
  const appels = [];
  const visiter = (elements) => {
    for (const appel of Array.isArray(elements) ? elements : []) {
      if (!appel || typeof appel !== "object") continue;
      if (Array.isArray(appel.item)) { visiter(appel.item); continue; }
      if (!appel.request || typeof appel.request !== "object") continue;
      const methode = String(appel.request.method || "GET");
      const nom = String(appel.name || "");
      const tests = (Array.isArray(appel.event) ? appel.event : []).filter((e) => e && e.listen === "test" && e.script && Array.isArray(e.script.exec));
      appels.push({
        methode,
        nom: nom.startsWith(`${methode} `) ? nom.slice(methode.length + 1) : nom,
        note: typeof appel.request.description === "string" ? appel.request.description : "",
        verifications: tests.flatMap((e) => e.script.exec).map(nomDuTest).filter((titre) => titre !== null),
      });
    }
  };
  visiter(collection && collection.item);
  return appels;
}

// pm.test("Statut 200", ...) : le nom de la vérification, tel que Postman l'affichera
function nomDuTest(ligne) {
  const trouve = /pm\.test\(\s*("(?:[^"\\]|\\.)*")/.exec(String(ligne));
  if (!trouve) return null;
  try { return String(JSON.parse(trouve[1])); } catch { return trouve[1].slice(1, -1); }
}

function listerLesAppels(texte) {
  const appels = appelsPostman(texte);
  if (!appels.length) return;
  const pluriel = (nombre, mot) => `${nombre} ${mot}${nombre > 1 ? "s" : ""}`;
  const verifications = appels.reduce((total, appel) => total + appel.verifications.length, 0);
  $("fichier-appels-resume").textContent = `${pluriel(appels.length, "appel")} d'API, ${pluriel(verifications, "vérification")}`;
  $("fichier-appels-liste").replaceChildren(...appels.map((appel) => {
    const ligne = element("li");
    ligne.append(element("span", "appel-methode", appel.methode), element("span", "appel-nom", appel.nom));
    if (appel.note) ligne.append(element("span", "appel-note", appel.note));
    if (appel.verifications.length) ligne.append(element("span", "appel-verifications", `Vérifie : ${appel.verifications.join(" · ")}`));
    return ligne;
  }));
  $("fichier-appels").hidden = false;
}

// À la fermeture, le cadre est vidé : rien du rapport ne reste chargé derrière la fenêtre.
export function viderPage() {
  $("fichier-page").removeAttribute("src");
  $("fichier-onglet").removeAttribute("href");
}
