// Mise à jour installée, et redémarrage d'Alfred depuis la page.
//
// Alfred charge son code au démarrage : une mise à jour installée ensuite ne sert qu'après un redémarrage. Il le
// signale dans un bandeau, et le bouton « Redémarrer » le relance sans passer par le terminal (son veilleur le
// relance, voir alfred/relance.py). La page attend qu'il réponde à nouveau, puis se recharge seule.

import { $, api, etat } from "./outils.js";
import { Parole } from "./voix.js";

export const Redemarrage = {
  delaiMax: 45_000,  // au-delà, Alfred n'est pas revenu : la page le dit
  pas: 700,
  enCours: false,
  // Au chargement de la page, puis à chaque signal de présence : le code sur le disque a-t-il changé ?
  signaler(miseAJour) {
    const bandeau = $("bandeau-maj");
    if (!miseAJour || this.enCours) { bandeau.hidden = true; return; }
    const version = miseAJour.version ? ` (version ${miseAJour.version})` : "";
    const possible = Boolean(etat.statut && etat.statut.redemarrage);
    $("bandeau-maj-texte").textContent = `Une mise à jour d'Alfred est installée${version}. `
      + (possible ? "Redémarrez-le pour la charger." : "Fermez Alfred, puis relancez-le pour la charger.");
    $("bandeau-maj-redemarrer").hidden = !possible;
    bandeau.hidden = false;
  },
  // Dans la fenêtre des réglages : la version chargée, et le bouton s'il peut servir
  reglages() {
    const statut = etat.statut;
    $("reglage-version").textContent = statut && statut.version ? `Alfred, version ${statut.version}.` : "";
    $("reglage-redemarrer").hidden = $("reglage-redemarrer-note").hidden = !(statut && statut.redemarrage);
    $("reglage-version-message").textContent = "";
  },
  // refus : où écrire la raison si Alfred refuse (une mission est en cours)
  async demander(refus) {
    if (this.enCours) return;
    let depart;
    try { depart = (await api("/api/redemarrer", { method: "POST", corps: {} })).depart; }
    catch (erreur) { return refus(erreur.message); }
    this.enCours = true;
    for (const fenetre of document.querySelectorAll("dialog[open]")) fenetre.close();  // l'annonce passe devant tout
    $("bandeau-maj").hidden = true;
    Parole.taire();
    this.annoncer("Alfred redémarre.", "La page revient toute seule dans quelques secondes.");
    this.attendre(depart);
  },
  annoncer(titre, texte) {
    const annonce = $("arret");
    annonce.querySelector(".arret-titre").textContent = titre;
    annonce.querySelector(".arret-texte").textContent = texte;
    annonce.hidden = false;
  },
  // Le nouvel Alfred a un autre repère de départ : dès qu'il répond, la page se recharge avec ses nouveaux scripts
  async attendre(depart) {
    const fin = Date.now() + this.delaiMax;
    while (Date.now() < fin) {
      await new Promise((suite) => setTimeout(suite, this.pas));
      // Une demande qui reste sans réponse ne doit pas bloquer l'attente : elle est abandonnée au bout de deux secondes
      const abandon = new AbortController();
      const delai = setTimeout(() => abandon.abort(), 2000);
      try {
        const reponse = await fetch("/api/status", { cache: "no-store", signal: abandon.signal });
        if (reponse.ok && (await reponse.json()).depart !== depart) return location.reload();
      } catch { /* Alfred est entre deux lancements */ }
      finally { clearTimeout(delai); }
    }
    this.annoncer("Alfred n'est pas revenu.", "Relancez-le à la main : Alfred.bat, Alfred.app, ou python -m alfred.");
    document.title = "Alfred · arrêté";
  },
};
