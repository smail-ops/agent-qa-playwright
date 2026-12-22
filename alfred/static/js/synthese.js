// La fenêtre du point pour le chef de projet.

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
    const liens = $("synthese-liens");
    liens.replaceChildren();
    for (const [texte, adresse] of [["Ouvrir la page", point.fichiers.page], ["Version texte", point.fichiers.texte]]) {
      const lien = element("a", "bouton-fichier", texte);
      lien.href = adresse;
      lien.target = "_blank";
      lien.rel = "noopener";
      liens.append(lien);
    }
    Parole.dire(`${point.libelle}. ${point.phrase}`, { important: true });
    annoncer(`Point de recette : ${point.libelle.toLowerCase()}. ${point.phrase}`, { parler: false });
  },
};
