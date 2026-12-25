// Le journal d'une mission, suivi en direct : chaque événement du serveur devient une ligne.

import { $, element, etat, VERDICTS } from "./outils.js";
import { annoncer, Parole, salutation } from "./voix.js";
import { Cadran, changerEtat } from "./cadran.js";
import { majBoutons } from "./moteur.js";
import { copier, ouvrirFichier, ouvrirPage } from "./fichiers.js";

function reinitialiserJournal() {
  $("etapes").replaceChildren();
  $("verdict").hidden = true;
  $("verdict").replaceChildren();
  $("journal-vide").hidden = true;
  $("vue").hidden = true;
  etat.fichiers = {};
  etat.dossier = "";
  Cadran.vider();
  Cadran.compteur(0);
}

// Retour à l'écran de départ : plus rien de la mission précédente. Une mission en cours ne s'efface pas.
// texte : ce qu'Alfred affiche alors, sans le dire à voix haute (la salutation, ou le cas qu'on vient de choisir).
export function accueil(texte = salutation()) {
  if (etat.mission && !etat.mission.fini) return;
  reinitialiserJournal();
  $("journal-vide").hidden = false;
  $("chrono").textContent = "";
  $("vous").hidden = true;
  $("sources").hidden = true;
  document.body.classList.remove("en-mission");
  changerEtat("pret");
  Parole.taire();
  annoncer(texte, { parler: false });
  majBoutons();
}

export function suivre(id) {
  if (etat.source) etat.source.close();
  etat.mission = { id, fini: false };
  reinitialiserJournal();
  document.body.classList.add("en-mission");
  majBoutons();
  let echecs = 0;
  const source = new EventSource(`/api/missions/${id}/events`);
  etat.source = source;
  const recu = (type, traitement) => source.addEventListener(type, (e) => { echecs = 0; traitement(JSON.parse(e.data)); });
  recu("start", surDebut);
  recu("phase", surPhase);
  recu("step", surEtape);
  recu("wait", surAttente);
  recu("memory", surMemoire);
  recu("heal", surReparation);
  recu("analysis", surAnalyse);
  recu("oracle", surOracle);
  recu("done", (d) => { surFin(d); source.close(); suivant(d); });
  recu("fault", (d) => { surPanne(d); source.close(); suivant(d); });
  source.onerror = () => {
    if (source.readyState === EventSource.CLOSED) return;
    if (++echecs === 3) annoncer("Je ne reçois plus rien d'Alfred. Vérifiez que python -m alfred tourne toujours.", { important: true });
  };
}

// Un événement ancien (page rechargée pendant une mission) est affiché sans être lu à voix haute.
const recent = (d) => Date.now() / 1000 - d.t < 3;

function surDebut(d) {
  etat.maxEtapes = d.max_steps;
  if ($("cases").children.length !== d.max_steps) Cadran.construire(d.max_steps);
  etat.debut = d.t * 1000;
  clearInterval(etat.chrono);
  etat.chrono = setInterval(majChrono, 500);
  majChrono();
  changerEtat("observe");
  if (d.serie && d.serie.mode === "stabilite") ajouterNote(`Test de stabilité : passage ${d.serie.position} sur ${d.serie.total}.`);
  else if (d.serie && d.serie.note) ajouterNote(d.serie.note);  // solution appliquée : le cas qui enregistre la session, d'abord
  else if (d.serie) ajouterNote(`Relance des tests en échec : test ${d.serie.position} sur ${d.serie.total}, ${d.title}.`);
  else if (d.note) ajouterNote(d.note);  // le testeur a appliqué une solution : « Solution appliquée : relancer avec 40 actions. »
  if (d.navigateur && (d.navigateur !== "chromium" || d.appareil)) ajouterNote(`Navigateur : ${d.navigateur_libelle}.`);
  annoncer(d.say, { important: true, parler: recent(d) });
}

// Relance en série : le test suivant démarre quand Alfred a fini d'annoncer le verdict
function suivant(d) {
  if (d.serie && d.serie.stabilite) {
    const bilan = element("p", "verdict-stabilite", d.serie.stabilite.phrase);
    bilan.dataset.verdict = d.serie.stabilite.verdict;
    $("verdict").prepend(bilan);
  }
  if (d.serie && d.serie.batrang) {
    $("verdict").prepend(resultatChasse(d.serie.batrang));
    if (d.type === "done") cadranDeChasse(d.serie.batrang);  // après une panne, le cadran reste sur « Erreur »
    if (recent(d)) document.dispatchEvent(new CustomEvent("alfred:chasse-finie"));  // le bouton « Bugs à confirmer » se met à jour
  }
  if (!d.serie || !d.serie.suivante) return;
  clearTimeout(etat.suivante);
  etat.suivante = setTimeout(() => suivre(d.serie.suivante), recent(d) ? 3000 : 0);
}

// Batrang : après la dernière variante, le résultat de la chasse et sa page, au-dessus du verdict de cette variante.
// Un rejeu (chasse.rejeu) dit si le défaut est revenu. Dans les deux cas, c'est le testeur qui décide : un bouton
// ouvre la fenêtre des bugs à confirmer (bugs.js, branché dans alfred.js).
function resultatChasse(chasse) {
  const rejeu = Boolean(chasse.rejeu);
  const bloc = element("div", "verdict-batrang");
  bloc.dataset.classe = chasse.classe;
  bloc.dataset.rejeu = rejeu ? "oui" : "non";
  const decider = element("button", "bouton-fichier", rejeu ? "Décider de ce bug" : "Décider des bugs");
  decider.type = "button";
  decider.hidden = !rejeu && chasse.classe !== "KO";  // une chasse sans bug n'a rien à décider
  // La fenêtre s'ouvre sur la chasse où la décision se prend : celle-ci, ou celle d'origine pour un rejeu
  const cible = rejeu ? chasse.rejeu.chasse : String(chasse.dossier || "").split("/").pop();
  decider.addEventListener("click", () => document.dispatchEvent(new CustomEvent("alfred:bugs", { detail: { chasse: cible } })));
  const lire = element("button", "bouton-fichier", rejeu ? "Lire le rejeu" : "Lire la chasse");
  lire.type = "button";
  lire.hidden = !chasse.page;  // disque plein, dossier verrouillé : la page n'a pas pu être écrite
  lire.addEventListener("click", () => ouvrirPage(rejeu ? "Batrang : le rejeu de la variante" : "Batrang : la chasse aux bugs", chasse.page));
  bloc.append(element("p", "verdict-batrang-mot", rejeu ? "Batrang : rejeu de la variante" : "Batrang : résultat de la chasse"),
              element("p", "verdict-batrang-phrase", chasse.phrase));
  if (!rejeu && chasse.classe === "KO") bloc.append(element("p", "verdict-batrang-pistes", "Ce sont des pistes, à confirmer par un testeur."));
  const boutons = element("div", "verdict-fichiers");
  boutons.append(decider, lire);
  bloc.append(boutons, element("p", "verdict-dossier", chasse.dossier));  // pour retrouver la page plus tard, dans le dossier des rapports
  return bloc;
}

// Le cadran dit le résultat de la chasse : sans cela, il afficherait « Réussi » quand la dernière variante n'a rien trouvé
function cadranDeChasse(chasse) {
  changerEtat({ KO: "fail", OK: "pass" }[chasse.classe] || "bloque");
  $("cadran-mot").textContent = chasse.rejeu ? "REJEU" : "CHASSE";
  $("cadran-compteur").textContent = chasse.mot;
  $("cadran").setAttribute("aria-label", `Alfred : ${chasse.rejeu ? "rejeu terminé" : "chasse terminée"}, ${chasse.mot.charAt(0).toLowerCase()}${chasse.mot.slice(1)}`);
}

// Quota par minute atteint : l'agent patiente le temps indiqué par l'API, avec un compte à rebours.
function surAttente(d) {
  clearTimeout(etat.reflexion);
  changerEtat("attente");
  annoncer(d.say, { important: true, parler: recent(d) });
  let reste = Math.round(d.seconds - (Date.now() / 1000 - d.t));
  const indice = $("indice");
  clearInterval(etat.compteARebours);
  const maj = () => {
    indice.dataset.ton = "alerte";
    indice.textContent = reste > 0 ? `Reprise dans ${reste} s (essai ${d.attempt} sur ${d.max_attempts}).` : "Reprise…";
    reste -= 1;
  };
  maj();
  etat.compteARebours = setInterval(maj, 1000);
}

// Parcours déjà réussi : Alfred le rejoue sans le modèle.
function surMemoire(d) {
  ajouterNote(`Parcours connu (${d.steps} étape${d.steps > 1 ? "s" : ""}) : rejoué depuis la mémoire, sans IA.`);
  annoncer(d.say, { important: true, parler: recent(d) });
}

// Le site a changé : le modèle reprend la main à cette étape (auto-réparation).
function surReparation(d) {
  // incomplet : le site n'a pas changé, il manquait des preuves au parcours gardé en mémoire
  const suite = d.incomplet ? "Le modèle vérifie ce qui manque." : "Le modèle prend le relais pour réparer le parcours.";
  ajouterNote(`Étape ${d.number} : ${d.reason}. ${suite}`, "alerte");
  annoncer(d.say, { important: true, parler: recent(d) });
}

// Un résultat se vérifie à l'œil : Oracle, l'agent de vision, regarde l'écran. Le journal dit qu'une capture part à l'IA.
function surOracle(d) {
  const modele = String(d.model || "").replace(" (", ", ").replace(/\)$/, "");
  ajouterNote(`Étape ${d.number} : Oracle regarde l'écran (${modele}). Une capture part à l'IA, données personnelles cachées.`);
  annoncer(d.say, { important: true, parler: recent(d) });
}

// Test en échec : le modèle rédige son diagnostic, Alfred le dit.
function surAnalyse(d) {
  changerEtat("think");
  ajouterNote("Analyse de l'échec et rédaction de la fiche d'anomalie.");
  annoncer(d.say, { important: true, parler: recent(d) });
}

function ajouterNote(texte, ton = "") {
  const note = element("li", "note-journal", texte);
  note.dataset.ton = ton;
  $("etapes").append(note);
}

function finAttente() {
  if (!etat.compteARebours) return;
  clearInterval(etat.compteARebours);
  etat.compteARebours = null;
  majBoutons();
}

function surPhase(d) {
  finAttente();
  clearTimeout(etat.reflexion);
  changerEtat(d.phase);
  Cadran.courant(d.number);
  if (d.phase === "act") annoncer(d.say, { parler: recent(d) });
  if (d.phase === "think") {
    // Avec une vraie IA, la réflexion dure quelques secondes : Alfred le dit.
    etat.reflexion = setTimeout(() => annoncer("Je réfléchis à la prochaine action.", { parler: false }), 900);
  }
}

function typeEtape(d) {
  if (d.check === true) return "verifie";
  if (d.check === false) return "echec";
  if (!d.ok) return "erreur";
  return "fait";
}

function surEtape(d) {
  const type = typeEtape(d);
  Cadran.marquer(d.number, type);
  Cadran.compteur(d.number);
  ajouterEtape(d, type);
  if (d.screenshot) montrerCapture(d.screenshot, d.number, d.label);
  if (d.say) annoncer(d.say, { important: type !== "fait", parler: recent(d) });
}

function ajouterEtape(d, type) {
  const item = element("li", "etape nouvelle");
  item.dataset.type = type;
  const bouton = element("button", "etape-bouton");
  bouton.type = "button";
  const corps = element("span", "etape-corps");
  corps.append(element("span", "etape-libelle", d.label));
  if (d.memory) corps.prepend(element("span", "etape-memoire", "Mémoire"));
  if (d.programme) corps.prepend(element("span", "etape-memoire", "Sans IA"));  // bandeau de cookies accepté par le programme
  if (d.reason) {
    const raison = element("span", "etape-raison", d.reason);
    raison.title = d.reason;
    corps.append(raison);
  }
  if (type === "erreur" || type === "echec") {
    const detail = element("span", "etape-raison", d.detail);
    detail.title = d.detail;
    corps.append(detail);
  }
  const issue = { verifie: "Vérifié", echec: "Échec", erreur: "Erreur", fait: "" }[type];
  bouton.append(element("span", "etape-num", String(d.number)), corps, element("span", "etape-issue", issue));
  if (d.screenshot) bouton.addEventListener("click", () => montrerCapture(d.screenshot, d.number, d.label));
  else bouton.disabled = true;
  bouton.dataset.numero = d.number;
  item.append(bouton);
  if (d.vu) {  // ce qu'Oracle a reçu, données personnelles cachées : le testeur peut le voir
    const lien = element("a", "etape-vu", d.action === "check_visual" ? "Capture vue par Oracle" : "Capture vue par l'IA");
    lien.href = d.vu;
    lien.target = "_blank";
    lien.rel = "noopener";
    item.append(lien);
  }
  $("etapes").append(item);
  setTimeout(() => item.classList.remove("nouvelle"), 1000);
  // Sur grand écran, le journal défile seul. Sur un écran étroit, la page ne bouge pas : on garde le cadran sous les yeux.
  const panneau = item.closest(".panneau");
  if (panneau.scrollHeight > panneau.clientHeight) panneau.scrollTop = panneau.scrollHeight;
}

function montrerCapture(url, numero, libelle) {
  $("vue").hidden = false;
  $("vue-image").src = url;
  $("vue-image").alt = `Page du navigateur à l'étape ${numero}`;
  $("vue-legende").textContent = `Vue du navigateur, étape ${numero} : ${libelle}`;
  for (const b of $("etapes").querySelectorAll(".etape-bouton")) b.setAttribute("aria-current", String(b.dataset.numero === String(numero)));
}

function majChrono() {
  const secondes = Math.max(0, Math.round((Date.now() - etat.debut) / 1000));
  $("chrono").textContent = secondes < 60 ? `${secondes} s` : `${Math.floor(secondes / 60)} min ${String(secondes % 60).padStart(2, "0")}`;
}

function terminer() {
  finAttente();
  clearInterval(etat.chrono);
  clearTimeout(etat.reflexion);
  for (const c of $("cases").querySelectorAll(".courant")) c.classList.remove("courant");
  if (etat.mission) etat.mission.fini = true;
  majBoutons();
}

// Ce qu'Alfred propose après un blocage, un échec ou une panne (agent/solutions.py) : ce qui a coincé, puis quoi faire.
// « Appliquer » relance le même cas avec le réglage changé. La page ne renvoie que deux repères, la mission et le code
// de la solution : les réglages de la relance restent au serveur.
function blocSolutions(solutions) {
  const bloc = element("div", "solutions");
  bloc.append(element("p", "solutions-titre", "Ce que je propose"));
  const mission = etat.mission.id;
  let constat = "";
  for (const solution of solutions) {
    const carte = element("div", "solution");
    carte.dataset.code = solution.code;
    const avis = solution.source === "ia";  // le conseil du diagnostic : son titre est déjà écrit au-dessus, dans le verdict
    if (avis) carte.append(element("span", "solution-source", "Avis de l'IA"));
    // Deux façons de sortir du même pépin : le constat n'est écrit qu'une fois
    if (!avis && solution.constat && solution.constat !== constat) carte.append(element("p", "solution-constat", solution.constat));
    constat = solution.constat;
    carte.append(element("p", "solution-proposition", solution.proposition));
    if (solution.a_copier) {
      const bouton = element("button", "bouton-solution", "Copier");
      bouton.type = "button";
      bouton.addEventListener("click", () => copier(bouton, solution.a_copier));
      carte.append(element("code", "solution-copie", solution.a_copier), bouton);
    }
    if (solution.applicable) {
      const bouton = element("button", "bouton-solution appliquer", "Appliquer");
      bouton.type = "button";
      bouton.addEventListener("click", () => document.dispatchEvent(
        new CustomEvent("alfred:solution", { detail: { mission, code: solution.code } })));
      carte.append(bouton);
    }
    bloc.append(carte);
  }
  return bloc;
}

function surFin(d) {
  terminer();
  const [cle, mot] = VERDICTS[d.status] || ["bloque", d.status];
  changerEtat(cle);
  etat.fichiers = d.files;
  etat.dossier = d.folder || "";  // où sont les fichiers sur le disque : la fenêtre d'un fichier en tire sa commande
  $("chrono").textContent = `${String(d.duration_s).replace(".", ",")} s`;
  const verdict = $("verdict");
  verdict.replaceChildren();
  verdict.hidden = false;
  verdict.dataset.etat = cle;  // le verdict garde sa couleur, même quand le cadran prend celle d'une chasse de Batrang
  const chiffres = [`${d.steps} actions`, `${d.checks_ok} vérification${d.checks_ok > 1 ? "s" : ""} réussie${d.checks_ok > 1 ? "s" : ""}`];
  if (d.checks_failed) chiffres.push(`${d.checks_failed} en échec`);
  if (typeof d.model_calls === "number") chiffres.push(`${d.model_calls} appel${d.model_calls > 1 ? "s" : ""} au modèle`);
  verdict.append(element("p", "verdict-mot", mot), element("p", "verdict-resume", d.summary || "Aucune conclusion."),
                 element("p", "verdict-chiffres", chiffres.join(", ")));
  if (d.memory) verdict.append(element("p", "detail-memoire", d.memory));
  if (d.batrang) {  // une variante de Batrang : ce qu'elle vaut pour la chasse, à côté du verdict du programme
    const gravite = d.batrang.gravite ? ` (gravité ${d.batrang.gravite}, selon l'IA)` : "";
    verdict.append(element("p", "verdict-variante", `Pour la chasse : ${d.batrang.mot.charAt(0).toLowerCase()}${d.batrang.mot.slice(1)}${gravite}.`));
  }
  if (d.diagnosis) verdict.append(element("p", "verdict-diagnostic",
    `Avis de l'IA : ${d.diagnosis.nature.toLowerCase()}, gravité ${d.diagnosis.gravite.toLowerCase()}. ${d.diagnosis.titre}`));
  if (d.solutions && d.solutions.length) verdict.append(blocSolutions(d.solutions));
  const fichiers = element("div", "verdict-fichiers");
  for (const [nom, libelle] of [["anomalie", "Fiche d'anomalie"], ["rapport", "Lire le rapport"], ["pytest", "Test pytest"],
                                ["robot", "Test Robot"], ["gherkin", "Scénario Gherkin"], ["robot_bdd", "Gherkin pour Robot"],
                                ["postman", "Collection Postman"]]) {
    if (!d.files[nom]) continue;
    const bouton = element("button", "bouton-fichier", libelle);
    bouton.type = "button";
    bouton.addEventListener("click", () => ouvrirFichier(nom));
    fichiers.append(bouton);
  }
  verdict.append(fichiers, element("p", "verdict-dossier", d.folder));
  annoncer(d.say, { important: true, interrompre: true, parler: recent(d) });
}

function surPanne(d) {
  terminer();
  changerEtat("erreur");
  const verdict = $("verdict");
  verdict.replaceChildren();
  verdict.hidden = false;
  verdict.dataset.etat = "erreur";
  let conseil = "Le détail ci-dessus vient de Python. Si besoin, relancez la mission depuis la ligne de commande pour voir l'erreur complète.";
  const installation = d.message.match(/python -m playwright install \w+/);
  if (installation) conseil = `Le navigateur manque : lancez ${installation[0]} dans le terminal, puis relancez la mission.`;
  else if (/Executable doesn't exist|playwright install/i.test(d.message)) conseil = "Le navigateur de Playwright manque : lancez playwright install chromium dans le terminal, puis relancez la mission.";
  verdict.append(element("p", "verdict-mot", "Erreur"), element("p", "verdict-resume", d.message));
  // Une mission seule : Alfred dit quoi faire (navigateur à installer, relance). Dans une série, le conseil habituel
  if (d.solutions && d.solutions.length) verdict.append(blocSolutions(d.solutions));
  else verdict.append(element("p", "verdict-chiffres", conseil));
  annoncer(d.say, { important: true, interrompre: true, parler: recent(d) });
}
