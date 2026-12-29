// La fenêtre des propositions : user stories et cas de test proposés par l'IA.

import { $, api, element, etat, memoire, NOMS_MOTEURS } from "./outils.js";
import { Adresses } from "./adresses.js";
import { annoncer, Ecoute } from "./voix.js";
import { changerEtat } from "./cadran.js";
import { chargerCas } from "./cas.js";
import { ajusterMoteur, moteurPret, raisonBlocage } from "./moteur.js";

// Un cas proposé n'a jamais le mot de passe : il porte un secret du site, que la page demande une fois enregistré
const SECRET_DEMANDE = "Alfred vous demandera ce mot de passe une fois, sous le cas : il n'ira ni dans le cas, ni vers l'IA, ni dans le rapport.";
// Oracle, l'agent de vision, regarde chaque page pendant l'analyse : ce que la case veut dire, et ce qu'elle coûte.
const ORACLE_REGARDE = "Une capture par page part à l'IA, données personnelles cachées : une requête de plus par page (5 au plus), "
  + "environ 1 300 tokens d'image chacune. Oracle dit ce qui se voit ; le modèle qui rédige ne reçoit que du texte.";
const ORACLE_INTERDIT = "Aucune capture d'écran ne part à l'IA : l'analyse se fait sur le texte des pages.";
const ORACLE_SANS_IA = "La démo sans IA ne regarde pas les pages : il faut Gemini ou Claude.";

// --- Propositions : user stories (Gherkin) et cas de test proposés par l'IA ----------------
export const Propositions = {
  onglet: "site", moteur: "gemini", occupe: false, url: "", analyse: null, stories: [], cas: [],
  // Les critères d'acceptation de la user story, ceux qui n'ont aucun cas (null : l'IA ne l'a pas dit), et la demande
  // d'origine : un bouton redemande seulement ce qui manque
  criteres: [], sansCas: [], source: null,
  acces: "",  // ce qu'est devenu le mot de passe donné pour l'analyse, quand le testeur a demandé à le garder
  fenetre() { return $("fenetre-propositions"); },
  local(url) {
    try { return ["localhost", "127.0.0.1"].includes(new URL(url).hostname); } catch { return false; }
  },
  // nouveau : « Tester un nouveau site ». La fenêtre repart de zéro et attend l'adresse, au lieu de reprendre celle
  // du cas choisi et les propositions du site d'avant.
  ouvrir({ nouveau = false } = {}) {
    const adresse = (etat.selection && etat.selection.url) || memoire.lire("prop-url") || "https://www.saucedemo.com/";
    if (nouveau) {
      Object.assign(this, { url: "", analyse: null, stories: [], cas: [] });
      $("prop-url").value = "";
      $("prop-resultats").replaceChildren();
      this.message("");
      this.choisirOnglet("site");
    } else if (!this.url) $("prop-url").value = adresse;
    if (etat.moteur !== "scripted") this.moteur = etat.moteur;
    else this.moteur = moteurPret("gemini") ? "gemini" : moteurPret("claude") ? "claude" : "scripted";
    $("prop-dicter").hidden = !Ecoute.disponible;
    $("prop-oracle").checked = memoire.lire("prop-oracle") !== "non";  // le dernier choix du testeur, comme l'adresse
    this.majMoteur();
    this.fenetre().showModal();
    $("prop-url").focus();
  },
  choisirOnglet(nom) {
    this.onglet = nom;
    for (const [cle, onglet, volet] of [["site", "onglet-site", "volet-site"], ["story", "onglet-story", "volet-story"]]) {
      $(onglet).setAttribute("aria-selected", String(cle === nom));
      $(volet).hidden = cle !== nom;
    }
    $("prop-lancer").textContent = nom === "site" ? "Analyser le site" : "Proposer des cas de test";
    if (nom === "story") $("prop-story").focus();
  },
  // La démo sans IA rejoue des réponses enregistrées pour le site de démo local : ailleurs, elle n'a pas de sens.
  majMoteur(nouveau) {
    if (nouveau) this.moteur = nouveau;
    const local = this.local($("prop-url").value.trim());
    if (this.moteur === "scripted" && !local) this.moteur = moteurPret("claude") && !moteurPret("gemini") ? "claude" : "gemini";
    for (const radio of document.querySelectorAll('input[name="prop-moteur"]')) {
      radio.checked = radio.value === this.moteur;
      radio.disabled = this.occupe || (radio.value === "scripted" && !local);
    }
    const aide = $("prop-aide");
    const infos = etat.statut ? etat.statut.providers[this.moteur] : null;
    aide.dataset.ton = "";
    if (this.moteur === "scripted") aide.textContent = "Réponses enregistrées pour le site de démo : aucune clé d'API nécessaire.";
    else if (infos && !infos.ready) { aide.dataset.ton = "alerte"; aide.textContent = infos.hint; }
    else aide.textContent = "";  // le modèle se lit, et se change, dans la liste juste au-dessus
    this.majModele();
    this.majOracle();
  },
  // Le modèle du moteur choisi : le même réglage que sur l'écran principal, changé ici sans quitter la fenêtre
  majModele() {
    const ligne = $("prop-ligne-modele"), liste = $("prop-modele");
    const infos = etat.statut ? etat.statut.providers[this.moteur] : null;
    ligne.hidden = this.moteur === "scripted" || !infos;
    if (ligne.hidden) return;
    const suggestions = (etat.statut.modeles && etat.statut.modeles[this.moteur]) || [];
    const options = suggestions.map((m) => [m.id, m.libelle]);
    if (!options.some(([id]) => id === infos.model)) options.unshift([infos.model, infos.model]);
    liste.replaceChildren();
    for (const [id, libelle] of options) {
      const option = element("option", "", libelle);
      option.value = id;
      liste.append(option);
    }
    liste.value = infos.model;
    liste.disabled = this.occupe;
  },
  async choisirModele() {
    const moteur = this.moteur, liste = $("prop-modele");
    try {
      const reponse = await api("/api/modele", { method: "POST", corps: { moteur, modele: liste.value } });
      etat.statut.providers = reponse.providers;
      ajusterMoteur();  // l'écran principal suit : c'est le même réglage
      this.majMoteur();
      $("prop-aide").textContent = `Modèle de ${NOMS_MOTEURS[moteur]} : ${reponse.modele}, dès la prochaine demande.`;
    } catch (erreur) {
      this.majMoteur();
      $("prop-aide").dataset.ton = "alerte";
      $("prop-aide").textContent = erreur.message;
    }
  },
  // La case « Oracle regarde les pages » : sans modèle pour regarder (démo sans IA), elle ne sert pas
  majOracle() {
    const boite = $("prop-oracle");
    boite.disabled = this.occupe || this.moteur === "scripted";
    $("prop-oracle-note").textContent = this.moteur === "scripted" ? ORACLE_SANS_IA : boite.checked ? ORACLE_REGARDE : ORACLE_INTERDIT;
  },
  choisirOracle() {
    memoire.ecrire("prop-oracle", $("prop-oracle").checked ? "oui" : "non");
    this.majOracle();
  },
  oracleRegarde() { return $("prop-oracle").checked && this.moteur !== "scripted"; },
  message(texte, ton = "") { $("prop-message").dataset.ton = ton; $("prop-message").textContent = texte; },
  occuper(oui, texte = "") {
    this.occupe = oui;
    for (const champ of this.fenetre().querySelectorAll("input, textarea, select, button")) {
      if (champ.id !== "propositions-fermer") champ.disabled = oui;
    }
    this.majMoteur();
    if (oui) { this.message(texte); changerEtat("think"); } else if (document.body.dataset.etat === "think") changerEtat("pret");
  },
  adresse() {
    const url = $("prop-url").value.trim();
    if (!/^https?:\/\/[^\s/?#]+\S*$/i.test(url)) throw new Error("L'adresse du site doit commencer par http:// ou https://.");
    memoire.ecrire("prop-url", url);
    return url;
  },
  lancer() { return this.onglet === "site" ? this.analyser() : this.proposerCas({ texte: $("prop-story").value }); },
  async analyser() {
    if (this.occupe) return;
    let url;
    try { url = this.adresse(); } catch (erreur) { return this.message(erreur.message, "alerte"); }
    this.occuper(true, "J'analyse le site : quelques pages, sans rien y modifier. Cela prend quelques secondes.");
    annoncer("J'analyse le site.", { important: true, interrompre: true });
    const corps = { url, provider: this.moteur, oracle: this.oracleRegarde(), garder: $("prop-garder").checked,
                    identifiant: $("prop-identifiant").value.trim(), mot_de_passe: $("prop-mot-de-passe").value };
    try {
      const r = await api("/api/propositions/stories", { method: "POST", corps });
      Adresses.retenir(url);
      Object.assign(this, { url, analyse: r.analyse, acces: r.acces, stories: r.stories, cas: [] });
      this.message("");
      this.afficherStories();
      annoncer(r.say, { important: true });
    } catch (erreur) {
      this.message(erreur.message, "alerte");
      annoncer(erreur.message, { important: true });
    } finally {
      $("prop-mot-de-passe").value = "";  // le mot de passe ne reste pas dans la page
      $("prop-garder").checked = false;  // le garder se redemande à chaque site
      this.occuper(false);
    }
  },
  // manquants : les numéros des critères sans cas. Les cas déjà proposés restent, avec leurs cases cochées ou non.
  async proposerCas(source, titre = "", manquants = null) {
    if (this.occupe) return;
    let url;
    try { url = this.adresse(); } catch (erreur) { return this.message(erreur.message, "alerte"); }
    this.occuper(true, titre ? `Je rédige les cas de test de « ${titre} ».` : "Je rédige les cas de test de cette user story.");
    annoncer("Je rédige les cas de test.", { important: true, interrompre: true });
    try {
      const corps = { url, provider: this.moteur, ...source, ...(manquants ? { criteres: manquants } : {}) };
      const r = await api("/api/propositions/cas", { method: "POST", corps });
      const cas = manquants ? [...this.cas, ...r.cas] : r.cas;
      Object.assign(this, { url, cas, criteres: r.criteres || [], sansCas: r.sans_cas, source });
      this.message("");
      this.afficherCas(titre);
      annoncer(r.say, { important: true });
    } catch (erreur) {
      this.message(erreur.message, "alerte");
      annoncer(erreur.message, { important: true });
    } finally { this.occuper(false); }
  },
  gherkin(story) {
    return story.criteres.map((c) => [`Scénario: ${c.scenario}`, ...c.etapes.map((e) => `  ${e}`)].join("\n")).join("\n\n");
  },
  apercuCas(c) {
    const lignes = [];
    if (c.preconditions) lignes.push("Préconditions", c.preconditions, "");
    lignes.push("Étapes", ...c.etapes.map((e, i) => `${i + 1}. ${e}`), "", "Résultats attendus", ...c.resultats.map((r) => `- ${r}`));
    return lignes.join("\n");
  },
  // Où en sont les critères d'acceptation : tous couverts, certains sans cas (et de quoi les demander), ou on ne sait pas
  couverture(titre) {
    const total = this.criteres.length;
    if (!total) return null;  // aucun critère écrit : rien à couvrir
    const bloc = element("div", "prop-couverture");
    if (this.sansCas === null) {
      bloc.append(element("p", "", "L'IA n'a pas dit quels critères d'acceptation ses cas vérifient : comparez-les avec la user story."));
      return bloc;
    }
    if (!this.sansCas.length) {
      bloc.append(element("p", "", total === 1 ? "Le critère d'acceptation a au moins un cas, d'après l'IA : à relire."
        : `Chacun des ${total} critères d'acceptation a au moins un cas, d'après l'IA : à relire.`));
      return bloc;
    }
    const manquants = this.sansCas, un = manquants.length === 1;
    bloc.dataset.ton = "alerte";
    bloc.append(element("p", "", this.phraseSansCas()));
    const bouton = element("button", "bouton-fichier", un ? "Proposer le cas manquant (une requête)" : "Proposer les cas manquants (une requête)");
    bouton.type = "button";
    bouton.addEventListener("click", () => this.proposerCas(this.source, titre, manquants));
    bloc.append(bouton);
    return bloc;
  },
  phraseSansCas() {
    const manquants = this.sansCas || [], un = manquants.length === 1;
    if (!manquants.length) return "";
    const noms = manquants.map((n) => `« ${this.criteres[n - 1]} »`).join(" ; ");
    return `${manquants.length} critère${un ? "" : "s"} d'acceptation sur ${this.criteres.length} n'${un ? "a" : "ont"} aucun cas : ${noms}.`;
  },
  // Ce qu'un cas vérifie, d'après l'IA. Rien si aucun critère n'est écrit, ou si l'IA n'en a parlé pour aucun cas.
  critereVerifie(c) {
    if (!this.criteres.length || !this.cas.some((autre) => (autre.criteres || []).length)) return "";
    const noms = (c.criteres || []).map((n) => `« ${this.criteres[n - 1]} »`);
    return noms.length ? `Vérifie : ${noms.join(" ; ")}` : "Va plus loin que les critères d'acceptation.";
  },
  // Une proposition : case à cocher, titre, puis le détail dépliable
  carte(titre, contenu) {
    const item = element("li", "proposition");
    const tete = element("label", "proposition-tete");
    const boite = element("input");
    boite.type = "checkbox";
    boite.checked = true;
    tete.append(boite, element("span", "proposition-titre", titre));
    item.append(tete, ...contenu);
    item.coche = boite;
    return item;
  },
  afficherStories() {
    const zone = $("prop-resultats");
    zone.replaceChildren();
    const a = this.analyse;
    const pages = a.pages.map((p) => p.title || p.url).join(", ");
    const oracle = a.oracle && a.oracle.regards ? ` Oracle a regardé ${a.oracle.regards} page${a.oracle.regards > 1 ? "s" : ""} (${a.oracle.modele}).` : "";
    zone.append(element("p", "prop-bilan", `${a.pages.length} page${a.pages.length > 1 ? "s" : ""} analysée${a.pages.length > 1 ? "s" : ""} : ${pages}.${a.login ? " " + a.login : ""}${oracle}`));
    if (this.acces) zone.append(element("p", "prop-acces", this.acces));
    if (a.oracle && a.oracle.note) zone.append(element("p", "prop-oracle-alerte", a.oracle.note));
    if (oracle) zone.append(this.vuParOracle(a.pages));
    zone.append(this.entreeDirecte());
    const liste = element("ul", "prop-liste");
    const cartes = this.stories.map((s) => {
      const priorite = element("span", "priorite", `Priorité ${s.priorite}`);
      priorite.dataset.niveau = s.priorite;
      const details = element("details");
      details.append(element("summary", "", `${s.criteres.length} critère${s.criteres.length > 1 ? "s" : ""} d'acceptation en Gherkin`),
                     element("pre", "gherkin", this.gherkin(s)));
      const bouton = element("button", "bouton-fichier", "Proposer des cas de test (une requête)");
      bouton.type = "button";
      bouton.addEventListener("click", () => this.proposerCas({ story: s }, s.titre));
      const carte = this.carte(s.titre, [element("p", "proposition-phrase", s.phrase), details, bouton]);
      carte.querySelector(".proposition-tete").append(priorite);
      liste.append(carte);
      return carte;
    });
    zone.append(liste, this.barreEnregistrer("Enregistrer la sélection en Gherkin",
      "Chaque user story devient un fichier .feature dans cas_de_test : ses scénarios se lancent comme des cas de test.",
      () => ({ stories: this.stories.filter((_, i) => cartes[i].coche.checked) })));
    this.montrer(zone);
  },
  // --- Du site analysé au premier test, en un clic ---
  // La user story par laquelle commencer : la première de priorité haute, sinon la première
  storyPrioritaire() { return this.stories.find((s) => s.priorite === "haute") || this.stories[0]; },
  cout() { return `environ une requête par action, ${etat.maxEtapes} au plus`; },
  entreeDirecte() {
    const bloc = element("div", "prop-direct");
    const bouton = element("button", "bouton-principal", "Préparer le premier test");
    bouton.type = "button";
    bouton.addEventListener("click", () => this.preparerPremierTest());
    bloc.append(bouton, element("p", "reglage-note",
      `Le plus court : Alfred rédige les cas de « ${this.storyPrioritaire().titre} » (une requête), les enregistre et ouvre le premier. `
      + `Rien ne se lance sans vous. Le jouer coûtera ensuite ${this.cout()}.`));
    return bloc;
  },
  // Rédige les cas, les enregistre et ouvre le premier. Aucune mission ne part : le testeur relit, puis lance.
  async preparerPremierTest() {
    if (this.occupe) return;
    const story = this.storyPrioritaire(), titre = story.titre;
    this.occuper(true, `Je rédige les cas de test de « ${titre} », puis j'ouvre le premier.`);
    annoncer("Je prépare le premier test.", { important: true, interrompre: true });
    let r, enregistre;
    try {
      r = await api("/api/propositions/cas", { method: "POST", corps: { url: this.url, provider: this.moteur, story } });
      Object.assign(this, { cas: r.cas, criteres: r.criteres || [], sansCas: r.sans_cas, source: { story } });
      enregistre = await api("/api/propositions/enregistrer", { method: "POST", corps: { url: this.url, cas: r.cas } });
    } catch (erreur) {
      this.occuper(false);
      if (r) this.afficherCas(titre);  // rédigés mais pas enregistrés : ils sont là, à enregistrer à la main
      this.message(erreur.message, "alerte");
      return annoncer(erreur.message, { important: true });
    }
    this.occuper(false);
    this.message("");
    this.fenetre().close();
    if (this.moteur !== "scripted") ajusterMoteur(this.moteur);  // le moteur choisi pour ce site jouera aussi le test
    await chargerCas(enregistre.first);
    this.direPret();
  },
  // Ce qu'il reste à faire avant de lancer, avec le curseur au bon endroit
  direPret() {
    const cas = etat.selection, acces = document.querySelector("#detail form.secret input");
    const trous = (cas.blancs || []).length;
    if (trous) {
      annoncer(`Le premier test est enregistré : ${cas.title}. Il a ${trous === 1 ? "un blanc" : `${trous} blancs`} à compléter `
        + `avant de le lancer, écrit${trous === 1 ? "" : "s"} sous le cas.`, { important: true, interrompre: true });
    } else {
      const blocage = raisonBlocage();
      const suite = acces ? "Donnez-lui l'accès demandé sous le cas, puis lancez-le." : blocage ? `Avant de le lancer : ${blocage}`
        : "Relisez ses étapes, puis lancez-le.";
      annoncer(`Le premier test est prêt : ${cas.title}. ${suite} Il coûtera ${this.cout()}.`, { important: true, interrompre: true });
    }
    (acces || $("bouton-lancer")).focus();
    const manque = this.phraseSansCas();  // la fenêtre est fermée : ce qu'elle aurait montré se lit sous le bouton
    if (manque) { $("indice").dataset.ton = "alerte"; $("indice").textContent = manque; }
  },
  // Ce qu'Oracle a constaté, page par page, et la capture exacte qu'il a reçue : ce qui part à l'IA reste vérifiable
  vuParOracle(pages) {
    const bloc = element("details", "prop-oracle");
    bloc.append(element("summary", "", "Ce qu'Oracle a vu"));
    pages.forEach((p, i) => {
      if (!p.capture && !p.vu.length && !p.regard) return;
      const page = element("div", "prop-vu-page");
      page.append(element("span", "prop-vu-titre", p.title || p.url));
      if (p.vu.length) {
        const liste = element("ul", "prop-vu-liste");
        for (const constat of p.vu) liste.append(element("li", "", constat));
        page.append(liste);
      }
      if (p.regard) page.append(element("p", "prop-vu-regard", p.regard));
      if (p.capture) {
        const lien = element("a", "prop-capture", "Voir la capture envoyée");
        lien.href = `/api/propositions/captures/${i + 1}`;
        lien.target = "_blank";
        lien.rel = "noopener";
        page.append(lien);
      }
      bloc.append(page);
    });
    return bloc;
  },
  // Fait défiler la fenêtre jusqu'aux propositions (et non la page derrière elle)
  montrer(zone) {
    const corps = zone.closest(".fenetre-corps");
    corps.scrollTo({ top: Math.max(0, zone.offsetTop - corps.offsetTop - 12), behavior: "smooth" });
  },
  afficherCas(titre) {
    const zone = $("prop-resultats");
    zone.replaceChildren();
    if (this.stories.length) {
      const retour = element("button", "lien", "Revenir aux user stories");
      retour.type = "button";
      retour.addEventListener("click", () => this.afficherStories());
      zone.append(retour);
    }
    zone.append(element("p", "prop-bilan", titre ? `Cas de test proposés pour « ${titre} » :` : "Cas de test proposés :"));
    const couverture = this.couverture(titre);
    if (couverture) zone.append(couverture);
    const liste = element("ul", "prop-liste");
    const cartes = this.cas.map((c) => {
      const details = element("details");
      details.append(element("summary", "", `${c.etapes.length} étape${c.etapes.length > 1 ? "s" : ""}, ${c.resultats.length} résultat${c.resultats.length > 1 ? "s" : ""} attendu${c.resultats.length > 1 ? "s" : ""}`),
                     element("pre", "gherkin", this.apercuCas(c)));
      const verifie = this.critereVerifie(c);
      const contenu = verifie ? [element("p", "prop-critere", verifie), details] : [details];
      // Ce que l'IA ne savait pas reste visible avant l'enregistrement : un blanc à compléter, un mot de passe à donner
      if ((c.blancs || []).length) contenu.push(element("p", "detail-alerte", `À compléter avant de le lancer : ${c.blancs.join(", ")}.`));
      if (/\{secret:[A-Za-z]\w*\}/.test(this.apercuCas(c))) contenu.push(element("p", "reglage-note", SECRET_DEMANDE));
      const carte = this.carte(c.titre, contenu);
      // La case décochée le reste quand la liste est redessinée avec les cas qui manquaient
      carte.coche.checked = !c.ecarte;
      carte.coche.addEventListener("change", () => { c.ecarte = !carte.coche.checked; });
      liste.append(carte);
      return carte;
    });
    zone.append(liste, this.barreEnregistrer("Enregistrer la sélection dans cas_de_test",
      "Chaque cas reçoit le prochain numéro libre (CT-xx), comme dans Squash TM.",
      () => ({ cas: this.cas.filter((_, i) => cartes[i].coche.checked) })));
    this.montrer(zone);
  },
  barreEnregistrer(libelle, note, choix) {
    const barre = element("div", "prop-actions");
    const bouton = element("button", "bouton-principal", libelle);
    bouton.type = "button";
    bouton.addEventListener("click", () => this.enregistrer(choix()));
    barre.append(bouton, element("p", "reglage-note", note));
    return barre;
  },
  async enregistrer(selection) {
    if (this.occupe) return;
    const nombre = (selection.stories || selection.cas || []).length;
    if (!nombre) return this.message("Cochez au moins une proposition.", "alerte");
    // Un second clic pendant l'envoi ne part pas : le bouton est grisé tant que la réponse n'est pas revenue
    this.occuper(true, "J'enregistre la sélection.");
    try {
      const r = await api("/api/propositions/enregistrer", { method: "POST", corps: { url: this.url, ...selection } });
      this.occuper(false);
      this.message("");
      this.fenetre().close();
      annoncer(r.say, { important: true, interrompre: true });
      await chargerCas(r.first);
    } catch (erreur) {
      this.occuper(false);
      this.message(erreur.message, "alerte");
    }
  },
  dicter() {
    const zone = $("prop-story");
    Ecoute.basculer((texte) => { zone.value = (zone.value.trim() ? zone.value.trim() + " " : "") + texte; zone.focus(); }, $("prop-dicter"));
  },
};
