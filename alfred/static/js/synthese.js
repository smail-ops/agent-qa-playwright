// La fenêtre du point pour le chef de projet.

import { ouvrirPage } from "./fichiers.js";
import { $, api, element, etat, memoire } from "./outils.js";
import { annoncer, Parole } from "./voix.js";

// Les couleurs des verdicts existent déjà pour le smoke test : le feu les reprend.
const TONS = { rouge: "KO", orange: "OK avec réserves", vert: "OK" };

// --- Point de recette : un feu vert, orange ou rouge, calculé sans IA à partir des derniers résultats ------
export const Synthese = {
  fenetre() { return $("fenetre-synthese"); },
  ouvrir() {
    this.majDossiers();
    if (!$("synthese-titre").value) $("synthese-titre").value = memoire.lire("synthese-titre");
    if (!this.fenetre().open) this.fenetre().showModal();
  },
  // Les dossiers des cas affichés dans Alfred, sous-dossiers compris : « terrain », puis « terrain/parabank »
  majDossiers() {
    const liste = $("synthese-dossier"), choix = liste.value || memoire.lire("synthese-dossier");
    const dossiers = new Set();
    for (const cas of etat.cas) {
      const morceaux = cas.id.split("#")[0].split("/").slice(0, -1);
      for (let i = 1; i <= morceaux.length; i++) dossiers.add(morceaux.slice(0, i).join("/"));
    }
    const options = [new Option("Tous les cas joués", ""), ...Array.from(dossiers).sort().map((d) => new Option(d, d))];
    liste.replaceChildren(...options);
    liste.value = options.some((o) => o.value === choix) ? choix : "";
  },
  message(texte, ton = "") { $("synthese-message").dataset.ton = ton; $("synthese-message").textContent = texte; },
  // « On peut livrer ? » : la fenêtre s'ouvre et le point se prépare avec les derniers choix
  preparer() { this.ouvrir(); return this.lancer(); },
  async lancer() {
    const corps = { dossier: $("synthese-dossier").value, depuis: $("synthese-depuis").value, titre: $("synthese-titre").value.trim() };
    memoire.ecrire("synthese-dossier", corps.dossier);
    memoire.ecrire("synthese-titre", corps.titre);
    $("synthese-lancer").disabled = true;
    try { this.afficher(await api("/api/synthese", { method: "POST", corps })); }
    catch (erreur) { $("synthese-resultat").hidden = true; this.message(erreur.message, "alerte"); }
    finally { $("synthese-lancer").disabled = false; }
  },
  afficher(point) {
    if (point.niveau === "aucun") {  // rien n'a tourné sur la période : pas de feu à proposer
      $("synthese-resultat").hidden = true;
      this.message(point.phrase, "alerte");
      return Parole.dire(point.phrase);
    }
    this.message("");
    $("synthese-resultat").hidden = false;
    $("synthese-verdict").dataset.verdict = TONS[point.niveau];
    $("synthese-verdict").textContent = `${point.libelle} : ${point.phrase}`;
    $("synthese-reserves").replaceChildren(...point.reserves.map((reserve) => element("li", "", reserve)));
    $("synthese-chiffres").textContent = `${point.periode}, ${point.cas} cas. `
      + point.chiffres.map((chiffre) => `${chiffre.libelle} : ${chiffre.nombre}`).join(" · ");
    // Ce que le PO doit trancher : la page constate, lui décide
    $("synthese-questions").replaceChildren(...point.questions.map((question) => element("li", "", question)));
    $("synthese-questions-titre").hidden = $("synthese-questions").hidden = !point.questions.length;
    // Le point pour le PO s'ouvre ici, en page : la décision, les chiffres, la tendance, les captures. Son bouton
    // « Copier le texte » donne le message à coller dans un mail.
    const po = element("button", "bouton-fichier", "Point pour le PO");
    po.type = "button";
    po.addEventListener("click", () => ouvrirPage("Point pour le PO", point.fichiers.po, point.fichiers.message));
    const pdf = element("button", "bouton-fichier", "PDF à joindre");
    pdf.type = "button";
    pdf.addEventListener("click", () => this.pdf(pdf));
    const complete = element("a", "bouton-fichier", "Page complète");  // tous les cas un par un, et le détail technique
    complete.href = point.fichiers.page;
    complete.target = "_blank";
    complete.rel = "noopener";
    $("synthese-liens").replaceChildren(po, pdf, complete);
    Parole.dire(`${point.libelle}. ${point.phrase}`, { important: true });
    annoncer(`Point de recette : ${point.libelle.toLowerCase()}. ${point.phrase}`, { parler: false });
  },
  // Le point pour le PO en PDF : Alfred l'écrit à la demande (un navigateur sans fenêtre l'imprime), puis il se télécharge
  async pdf(bouton) {
    bouton.disabled = true;
    this.message("Je prépare le PDF…");
    try {
      const fichier = await api("/api/synthese/pdf", { method: "POST", corps: {} });
      const lien = element("a");
      lien.href = fichier.pdf;
      lien.download = fichier.nom;
      document.body.append(lien);
      lien.click();
      lien.remove();
      this.message(`PDF prêt : ${fichier.nom}. Relisez-le avant de l'envoyer : il contient les captures.`);
    } catch (erreur) { this.message(erreur.message, "alerte"); }
    finally { bouton.disabled = false; }
  },
};
