// Batrang, après la chasse : le testeur décide de chaque bug à confirmer. Trois boutons sous chaque bug : « Rejouer »
// (la variante seule, fenêtre visible), « Confirmer » (le bug devient un de ses cas de test) et « Fausse piste ».
// La page n'envoie que le nom d'une chasse et un numéro : le texte d'une variante reste au serveur, relu sur le disque.

import { $, api, element, etat, NOMS_MOTEURS } from "./outils.js";
import { annoncer } from "./voix.js";
import { actualiserListe } from "./cas.js";
import { ouvrirPage } from "./fichiers.js";
import { moteurPret } from "./moteur.js";
import { suivre } from "./journal.js";
import { reglagesMission } from "./mission.js";

const pluriel = (n, mot) => `${n} ${mot}${n > 1 ? "s" : ""}`;
const point = (texte) => (/[.!?…]$/.test(texte) ? texte : `${texte}.`);

export const Bugs = {
  chasses: [],  // ce que la fenêtre montre : les chasses qui ont un bug à décider, et celles que le testeur vient de traiter
  cout: null,  // ce que coûte un rejeu, au plus : les actions du pilote, les regards d'Oracle, le diagnostic
  fenetre() { return $("fenetre-bugs"); },

  // Le bouton de la colonne de gauche : là seulement quand un bug attend une décision, avec leur nombre
  compter(nombre) {
    $("bouton-bugs").hidden = !nombre;
    $("bouton-bugs").textContent = `Bugs à confirmer (${nombre})`;
  },
  // Après une chasse ou un rejeu : le nombre est relu au serveur
  async recompter() {
    try { this.compter((await api("/api/batrang/bugs")).a_decider); } catch { /* Alfred ne répond plus : le bouton reste tel quel */ }
  },
  message(texte, ton = "") { $("bugs-message").dataset.ton = ton; $("bugs-message").textContent = texte; },

  // cible : le dossier de la chasse dont on vient (son résultat, ou un rejeu), pour ouvrir la fenêtre dessus
  async ouvrir(cible = "") {
    try {
      const reponse = await api("/api/batrang/bugs");
      this.chasses = reponse.chasses;
      this.cout = reponse.cout;
      this.compter(reponse.a_decider);
    } catch (erreur) { return annoncer(erreur.message, { important: true }); }
    this.message("");
    this.majMoteurs();
    this.afficher();
    if (!this.fenetre().open) this.fenetre().showModal();
    const bloc = Array.from($("bugs-chasses").children).find((chasse) => cible && chasse.dataset.chasse === cible);
    if (bloc) bloc.scrollIntoView({ block: "start" });
  },

  // Le moteur d'un rejeu, pour une chasse jouée avec un modèle : celui de la page s'il est prêt, sinon le premier qui l'est
  majMoteurs() {
    const liste = $("bugs-moteur");
    const prets = ["gemini", "claude"].filter(moteurPret);
    const choix = prets.includes(liste.value) ? liste.value : prets.includes(etat.moteur) ? etat.moteur : prets[0] || "";
    liste.replaceChildren(...["gemini", "claude"].map((nom) => {
      const option = new Option(NOMS_MOTEURS[nom], nom);
      option.disabled = !prets.includes(nom);
      return option;
    }));
    liste.value = choix;
    $("bugs-moteur-ligne").hidden = !prets.length || !this.chasses.some((chasse) => !chasse.demo);
  },

  afficher() {
    $("bugs-chasses").replaceChildren(...this.chasses.map((chasse) => this.bloc(chasse)));
    $("bugs-vide").hidden = this.chasses.length > 0;
  },

  // Une chasse : son cas, sa date, sa page, puis ses bugs
  bloc(chasse) {
    const bloc = element("section", "bugs-chasse");
    bloc.dataset.chasse = chasse.chasse;
    const lire = element("button", "lien", "Lire la chasse");
    lire.type = "button";
    lire.addEventListener("click", () => ouvrirPage("Batrang : la chasse aux bugs", chasse.page));
    bloc.append(element("h3", "", chasse.cas), element("p", "bugs-origine", `Chasse du ${chasse.quand} · ${chasse.modele}`), lire);
    if (chasse.autre_site) bloc.append(element("p", "reglage-note bugs-autre-site",
      `Jouée sur une autre adresse que celle du cas : ${chasse.url}. Un rejeu ira à cette adresse.`));
    if (!chasse.source) bloc.append(element("p", "reglage-note bugs-sans-source",
      "Le cas d'origine n'est plus dans vos cas de test : sans lui, ni rejeu ni cas créé. Vous pouvez encore écarter une piste."));
    const liste = element("ul", "prop-liste");
    liste.append(...chasse.bugs.map((bug) => this.carte(chasse, bug)));
    bloc.append(liste);
    return bloc;
  },

  // Ce que coûte de rejouer ce bug, écrit avant le clic. Renvoie aussi si le rejeu est possible
  rejeu(chasse) {
    const libre = !(etat.mission && !etat.mission.fini);
    const attente = libre ? "" : " Une mission est en cours : attendez sa fin pour rejouer.";  // le bouton grisé dit pourquoi
    if (!chasse.source) return { possible: false, texte: "" };
    if (chasse.demo) return { possible: libre, texte: `Rejouer : la variante seule, fenêtre visible. Démo sans IA : aucun appel au modèle.${attente}` };
    const moteur = $("bugs-moteur").value;
    if (!moteur) return { possible: false, texte: "Rejouer : aucun moteur n'est prêt. Cette chasse a été jouée avec un modèle : il faut la clé de Gemini ou de Claude." };
    const oracle = $("option-oracle").checked;
    const appels = this.cout.actions + (oracle ? this.cout.oracle : 0) + this.cout.diagnostic;
    const detail = `${pluriel(this.cout.actions, "action")}${oracle ? `, ${this.cout.oracle} regards d'Oracle` : ""}, ${this.cout.diagnostic} diagnostic`;
    return { possible: libre, texte: `Rejouer : la variante seule, fenêtre visible, avec ${NOMS_MOTEURS[moteur]}. ${appels} appels au modèle au plus (${detail}).${attente}` };
  },

  // Un bug : ce qu'il cherche, ce qui a été constaté, ce qu'a donné le dernier rejeu, puis les trois boutons ou la décision prise
  carte(chasse, bug) {
    const item = element("li", "proposition bug");
    item.dataset.decision = bug.decision;
    const tete = element("div", "proposition-tete");
    tete.append(element("span", "proposition-titre", `V${bug.numero} ${bug.titre}`));
    if (bug.technique) tete.append(element("span", "priorite", bug.technique));
    item.append(tete);
    if (bug.idee) item.append(element("p", "proposition-phrase", bug.idee));
    item.append(element("p", "bug-constat", `Constat : ${point(bug.constat)}${bug.gravite ? ` Gravité ${bug.gravite}, selon l'IA.` : ""}`),
                element("p", "bug-rejeu", point(bug.rejeu)));
    const details = element("details");
    const lignes = ["Étapes", ...bug.etapes.map((e, i) => `${i + 1}. ${e}`), "", "Résultats attendus", ...bug.resultats.map((r) => `- ${r}`)];
    details.append(element("summary", "", `${pluriel(bug.etapes.length, "étape")}, ${pluriel(bug.resultats.length, "résultat")} attendu${bug.resultats.length > 1 ? "s" : ""}`),
                   element("pre", "gherkin", lignes.join("\n")));
    item.append(details);
    const liens = element("p", "bug-liens");
    for (const [libelle, titre, adresse] of [["Fiche d'anomalie", "Fiche d'anomalie", bug.anomalie], ["Rapport", "Rapport de la variante", bug.rapport]]) {
      if (!adresse) continue;
      const lien = element("button", "lien", libelle);
      lien.type = "button";
      lien.addEventListener("click", () => ouvrirPage(titre, adresse));
      liens.append(lien);
    }
    if (liens.children.length) item.append(liens);

    const actions = element("div", "bug-actions");
    const bouton = (classe, libelle, action) => {
      const b = element("button", `bouton-fichier ${classe}`, libelle);
      b.type = "button";
      b.addEventListener("click", action);
      return b;
    };
    const rejeu = this.rejeu(chasse);
    const rejouer = bouton("bug-rejouer", "Rejouer", () => this.rejouer(chasse, bug));
    const confirmer = bouton("bug-confirmer", "Confirmer", () => this.decider(chasse, bug, "confirme"));
    rejouer.disabled = !rejeu.possible;
    confirmer.disabled = !chasse.source;
    actions.append(rejouer, confirmer, bouton("bug-ecarter", "Fausse piste", () => this.decider(chasse, bug, "fausse_piste")));
    actions.hidden = Boolean(bug.decision);
    item.append(actions);
    if (!bug.decision && rejeu.texte) item.append(element("p", "bug-cout", rejeu.texte));
    if (bug.decision === "confirme") {
      const code = bug.cas_cree.split("_")[0];
      item.append(element("p", "bug-etat",
        `Confirmé : c'est maintenant votre cas de test ${code} (${bug.cas_cree}). Son exécution compte dans le point de recette, à la date de la chasse.`));
    } else if (bug.decision) {  // une fausse piste s'annule ; un cas créé, non : c'est un fichier du testeur
      const etatDuBug = element("p", "bug-etat", "Écartée : fausse piste.");
      const ligne = element("div", "bug-decision");
      ligne.append(etatDuBug, bouton("bug-annuler", "Annuler", () => this.decider(chasse, bug, "")));
      item.append(ligne);
    }
    return item;
  },

  // Confirmer, fausse piste, ou annuler : rien n'est joué. La réponse rend la chasse à jour, la fenêtre la remplace
  async decider(chasse, bug, decision) {
    this.message("");
    try {
      const reponse = await api("/api/batrang/decision", { method: "POST", corps: { chasse: chasse.chasse, numero: bug.numero, decision } });
      this.chasses = this.chasses.map((autre) => (autre.chasse === reponse.chasse.chasse ? reponse.chasse : autre));
      this.compter(reponse.a_decider);
      this.afficher();
      annoncer(reponse.say, { important: true, interrompre: true });
      if (reponse.cas) await actualiserListe();  // le cas créé rejoint la liste ; le cas choisi et son adresse ne bougent pas
    } catch (erreur) { this.message(erreur.message, "alerte"); }
  },

  // Rejouer : la variante seule, fenêtre visible. La mission se suit comme les autres ; son résultat est noté dans la chasse
  async rejouer(chasse, bug) {
    this.message("");
    const corps = { ...reglagesMission(), chasse: chasse.chasse, numero: bug.numero, headed: true };
    if (!chasse.demo) corps.provider = $("bugs-moteur").value;
    try {
      const reponse = await api("/api/batrang/rejouer", { method: "POST", corps });
      this.fenetre().close();
      annoncer(reponse.say, { important: true, interrompre: true });
      suivre(reponse.id);
    } catch (erreur) { this.message(erreur.message, "alerte"); }
  },
};
