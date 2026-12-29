// La liste des cas de test, le détail du cas choisi, l'éditeur et le champ « Site à tester ».

import { $, api, element, etat, memoire } from "./outils.js";
import { ajusterMoteur, majBoutons } from "./moteur.js";
import { accueil } from "./journal.js";
import { annoncer } from "./voix.js";
import { Adresses } from "./adresses.js";

// --- Cas de test --------------------------------------------------------------------
function rendreListe() {
  const liste = $("liste-cas");
  liste.replaceChildren();
  for (const cas of etat.cas) {
    const bouton = element("button", "carte-cas");
    bouton.type = "button";
    bouton.dataset.id = cas.id;
    bouton.setAttribute("aria-pressed", String(etat.selection && etat.selection.id === cas.id));
    const ligne = element("span", "carte-cas-ligne");
    ligne.append(element("span", "carte-cas-code", cas.code || "Cas"), element("span", "carte-cas-hote", cas.host));
    const titre = cas.code ? cas.title.slice(cas.code.length).trim() : cas.title;
    bouton.append(ligne, element("span", "carte-cas-titre", titre));
    if (cas.demo) bouton.append(element("span", "carte-cas-demo", "Démo sans IA disponible"));
    if (cas.gherkin) bouton.append(element("span", "carte-cas-demo", "Scénario Gherkin"));
    // L'écran suit le cas choisi : il ne garde pas le résultat de la mission d'avant
    bouton.addEventListener("click", () => { choisirCas(cas); accueil(`${cas.title}. Je suis prêt.`); });
    const item = element("li");
    item.append(bouton);
    liste.append(item);
  }
  $("compte-cas").textContent = `${etat.cas.length} cas`;
  $("liste-vide").hidden = etat.cas.length > 0;  // dossier vide : la page dit par où commencer
}

const ETAPE_GHERKIN = /^(Étant donn|Etant donn|Soit\b|Sachant\b|Quand\b|Lorsque?\b|Lorsqu|Alors\b|Donc\b|Et\b|Mais\b)/i;

// Rendu simple du Markdown d'un cas de test, construit élément par élément (jamais d'innerHTML).
function rendreTexteCas(texte, conteneur) {
  let liste = null;
  for (const brute of texte.split("\n")) {
    const ligne = brute.trim();
    if (!ligne || /^#\s/.test(ligne) || /^url\s*:/i.test(ligne)) { if (!ligne) liste = null; continue; }
    const titre = ligne.match(/^#{2,}\s+(.*)/);
    const numero = ligne.match(/^\d+[.)]\s+(.*)/);
    const puce = ligne.match(/^[-*]\s+(.*)/);
    if (titre) { conteneur.append(element("h4", "", titre[1])); liste = null; }
    else if (ETAPE_GHERKIN.test(ligne)) { conteneur.append(element("p", "gherkin-ligne", ligne)); liste = null; }
    else if (numero || puce) {
      const tag = numero ? "ol" : "ul";
      if (!liste || liste.tagName.toLowerCase() !== tag) { liste = element(tag); conteneur.append(liste); }
      liste.append(element("li", "", (numero || puce)[1]));
    } else { conteneur.append(element("p", "", ligne)); liste = null; }
  }
}

export function choisirCas(cas) {
  etat.selection = cas;
  const detail = $("detail");
  detail.replaceChildren();
  detail.hidden = false;
  detail.append(element("h3", "", cas.title), champSite(cas));
  if (cas.memory) detail.append(element("p", "detail-memoire", texteMemoire(cas.memory)));
  // Avant de lancer : une étape qui tape un mot de passe en clair, un secret déclaré ({secret:NOM}) sans valeur
  for (const alerte of cas.alertes || []) detail.append(element("p", "detail-alerte", alerte));
  if ((cas.blancs || []).length) detail.append(element("p", "detail-alerte", texteBlancs(cas.blancs)));
  if ((cas.secrets_manquants || []).length) detail.append(element("p", "detail-alerte", texteSecrets(cas.secrets_manquants)));
  // Chaque accès du cas : un champ avec son libellé s'il manque, une ligne et « Changer » s'il a déjà sa valeur
  for (const secret of cas.secrets || []) detail.append(secret.manque ? champSecret(cas, secret) : secretGarde(cas, secret));
  rendreTexteCas(cas.text, detail);
  for (const b of $("liste-cas").querySelectorAll(".carte-cas")) b.setAttribute("aria-pressed", String(b.dataset.id === cas.id));
  ajusterMoteur();
  majSite();
}

// Un cas proposé par l'IA peut garder des blancs entre chevrons : il ne se lancera pas avant d'être complété
export function texteBlancs(blancs) {
  const liste = blancs.length === 1 ? blancs[0] : `${blancs.slice(0, -1).join(", ")} et ${blancs[blancs.length - 1]}`;
  return blancs.length === 1
    ? `Ce cas a un blanc à compléter avant de le lancer : ${liste}. Remplacez-le par sa vraie valeur dans le fichier du cas.`
    : `Ce cas a ${blancs.length} blancs à compléter avant de le lancer : ${liste}. Remplacez chacun par sa vraie valeur dans le fichier du cas.`;
}

// Le cas ne se lancera pas avant : la valeur se donne juste en dessous, sans ouvrir le fichier .env
function texteSecrets(variables) {
  const liste = variables.length === 1 ? variables[0] : `${variables.slice(0, -1).join(", ")} et ${variables[variables.length - 1]}`;
  return variables.length === 1
    ? `Ce cas attend la valeur d'un secret, ${liste}. Donnez-la ici : elle ira dans le fichier .env de cet ordinateur, et ne sera plus affichée.`
    : `Ce cas attend la valeur de ${variables.length} secrets, ${liste}. Donnez-les ici : elles iront dans le fichier .env de cet ordinateur, et ne seront plus affichées.`;
}

function nomSecret(secret) { return `${secret.libelle} (${secret.variable})`; }

// Le testeur donne ici la valeur d'un secret déclaré : elle part dans le fichier .env, et ne revient jamais dans la page.
// Chaque champ porte son nom. Un identifiant se tape en clair (masqué, une faute de frappe ne se voit pas) ; un mot
// de passe reste masqué.
function champSecret(cas, secret) {
  const variable = secret.variable;
  const bloc = element("form", "secret");
  const etiquette = element("label", "secret-nom", nomSecret(secret));
  const saisie = element("input", "secret-valeur");
  Object.assign(saisie, { id: `secret-${variable}`, type: secret.masque ? "password" : "text",
                          autocomplete: secret.masque ? "new-password" : "off", spellcheck: false });
  etiquette.htmlFor = saisie.id;
  const bouton = element("button", "bouton-trait secret-enregistrer", "Enregistrer");
  bouton.type = "submit";
  const note = element("p", "champ-url-note");
  bloc.append(etiquette, saisie, bouton, note);
  bloc.addEventListener("submit", async (event) => {
    event.preventDefault();
    bouton.disabled = true;
    try {
      await api("/api/secrets", { method: "POST", corps: { nom: variable.replace(/^ALFRED_SECRET_/, ""), valeur: saisie.value } });
      saisie.value = "";
      annoncer(`Le secret ${variable} est enregistré dans le fichier .env.`);
      await chargerCas(cas.id);  // le cas est relu : son alerte disparaît, il peut se lancer
    } catch (erreur) {
      note.dataset.ton = "alerte";
      note.textContent = erreur.message;
      bouton.disabled = false;
    }
  });
  return bloc;
}

// Un accès qui a déjà sa valeur : la page le dit sans la montrer, et « Changer » rouvre le champ (une faute de
// frappe se corrige ici, sans ouvrir le fichier .env).
function secretGarde(cas, secret) {
  const bloc = element("div", "secret-garde");
  const bouton = element("button", "bouton-fichier", "Changer");
  bouton.type = "button";
  bouton.addEventListener("click", () => {
    const champ = champSecret(cas, secret);
    bloc.replaceWith(champ);
    champ.querySelector("input").focus();
  });
  bloc.append(element("span", "secret-etat", `${nomSecret(secret)} : valeur enregistrée.`), bouton);
  return bloc;
}

// Champ « Site à tester » : le même cas sur une autre adresse (recette, autre version, adresse IP).
function champSite(cas) {
  const bloc = element("div", "champ-url");
  const etiquette = element("label", "champ-url-nom", "Site à tester");
  etiquette.htmlFor = "url-mission";
  const saisie = element("input");
  Object.assign(saisie, { type: "url", id: "url-mission", value: cas.url, spellcheck: false, autocomplete: "off" });
  saisie.setAttribute("list", "adresses-connues");
  saisie.setAttribute("aria-describedby", "url-note");
  saisie.addEventListener("input", majSite);
  const note = element("p", "champ-url-note");
  note.id = "url-note";
  const retablir = element("button", "lien", "Rétablir l'adresse du cas");
  retablir.type = "button";
  retablir.id = "url-retablir";
  retablir.addEventListener("click", () => { saisie.value = cas.url; majSite(); saisie.focus(); });
  bloc.append(etiquette, saisie, note, retablir);
  return bloc;
}

// « Parcours en mémoire depuis le 17/10 à 17 h 30 » : la prochaine mission avec Gemini ou Claude se fera sans IA.
function texteMemoire(m) {
  const date = new Date(m.saved_at);
  const quand = isNaN(date) ? "" : ` depuis le ${date.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" })} à ${date.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}`;
  return `Parcours en mémoire${quand} (${m.steps} étape${m.steps > 1 ? "s" : ""}) : avec Gemini ou Claude, il sera rejoué sans appel au modèle.`;
}

export function urlValide() {
  const saisie = $("url-mission");
  return !saisie || /^https?:\/\/[^\s/?#]+\S*$/i.test(saisie.value.trim());
}

export function majSite() {
  const saisie = $("url-mission");
  if (!saisie || !etat.selection) return;
  const modifiee = saisie.value.trim() !== etat.selection.url;
  const valide = urlValide();
  const note = $("url-note");
  saisie.setAttribute("aria-invalid", String(!valide));
  note.dataset.ton = !valide ? "alerte" : modifiee ? "modifie" : "";
  note.textContent = !valide ? "L'adresse doit commencer par http:// ou https://."
    : modifiee ? "Adresse modifiée pour cette mission. Le fichier du cas ne change pas."
    : "Pour lancer ce cas sur un autre site, une autre version ou une adresse IP, changez l'adresse ici.";
  $("url-retablir").hidden = !modifiee;
  majBoutons();
}

const MODELE = `# CT-10 Mon nouveau cas de test
URL : https://www.saucedemo.com/

## Étapes
1. Saisir « standard_user » dans le champ Username
2. Saisir « secret_sauce » dans le champ Password
3. Cliquer sur le bouton Login

## Résultats attendus
- La page « Products » s'affiche
`;

export function ouvrirEditeur(texte = "") {
  etat.selection = { id: null, custom: true, demo: false };
  for (const b of $("liste-cas").querySelectorAll(".carte-cas")) b.setAttribute("aria-pressed", "false");
  const detail = $("detail");
  detail.replaceChildren();
  detail.hidden = false;
  const bloc = element("div", "editeur");
  const etiquette = element("label", "", "Écrivez le cas comme dans Squash TM : un titre, une URL, des étapes et des résultats attendus.");
  etiquette.htmlFor = "editeur-texte";
  const zone = element("textarea");
  zone.id = "editeur-texte";
  zone.spellcheck = false;
  zone.value = texte || memoire.lire("brouillon") || MODELE;
  if (texte) memoire.ecrire("brouillon", texte);
  zone.addEventListener("input", () => memoire.ecrire("brouillon", zone.value));
  const actions = element("div", "editeur-actions");
  const enregistrer = element("button", "bouton-fichier", "Enregistrer dans cas_de_test");
  enregistrer.type = "button";
  const message = element("p", "message");
  message.setAttribute("role", "status");
  enregistrer.addEventListener("click", async () => {
    try {
      const r = await api("/api/cases", { method: "POST", corps: { markdown: zone.value } });
      message.dataset.ton = "ok";
      message.textContent = `Enregistré : cas_de_test/${r.id}`;
      await chargerCas(r.id);
    } catch (erreur) { message.dataset.ton = "alerte"; message.textContent = erreur.message; }
  });
  actions.append(enregistrer);
  bloc.append(etiquette, zone, actions, message);
  detail.append(bloc);
  zone.focus();
  ajusterMoteur();
}

// La liste seule : un cas vient d'être créé ailleurs (un bug de Batrang confirmé). Le cas choisi, son adresse modifiée
// et le cas en cours d'écriture ne bougent pas.
export async function actualiserListe() {
  const { cases } = await api("/api/cases");
  etat.cas = cases;
  rendreListe();
  majBoutons();  // les cartes viennent d'être recréées : pendant une mission, elles restent grisées
}

export async function chargerCas(idAChoisir) {
  const { cases } = await api("/api/cases");
  etat.cas = cases;
  rendreListe();
  Adresses.afficher();
  const cible = cases.find((c) => c.id === idAChoisir) || (etat.selection && !etat.selection.custom && cases.find((c) => c.id === etat.selection.id))
    || cases.find((c) => c.demo) || cases[0];
  if (cible) choisirCas(cible);
}
