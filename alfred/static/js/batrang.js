// Batrang, le chasseur de bugs : une seconde IA écrit des variantes du cas choisi, le testeur coche, Alfred les joue.
// Rien ne part sans accord : la demande de variantes ne joue rien, et la page n'envoie ensuite que des numéros.

import { $, api, element, etat } from "./outils.js";
import { Adresses } from "./adresses.js";
import { annoncer } from "./voix.js";
import { changerEtat } from "./cadran.js";
import { peutLancer, raisonBlocage } from "./moteur.js";
import { suivre } from "./journal.js";
import { reglagesMission } from "./mission.js";

const pluriel = (n, mot) => `${n} ${mot}${n > 1 ? "s" : ""}`;

export const Batrang = {
  reponse: null,  // les dernières variantes proposées par le serveur
  cartes: [],
  occupe: false,
  fenetre() { return $("fenetre-batrang"); },

  // Demande les variantes (une requête au modèle, ou la démo sans IA), puis les montre. Rien n'est joué ici.
  async proposer() {
    if (this.occupe) return;
    if (!peutLancer()) return annoncer(etat.mission && !etat.mission.fini ? "Une mission est déjà en cours." : raisonBlocage(), { important: true });
    const corps = { provider: etat.moteur, nombre: Number($("batrang-nombre").value) };
    if (etat.selection.custom) corps.markdown = $("editeur-texte").value;
    else {
      corps.case = etat.selection.id;
      const adresse = $("url-mission").value.trim();
      if (adresse !== etat.selection.url) corps.url = adresse;  // même cas, autre site : c'est le testeur qui choisit le terrain
    }
    const avant = document.body.dataset.etat;
    this.occupe = true;
    $("bouton-batrang").disabled = true;
    changerEtat("think");
    annoncer(etat.moteur === "scripted" ? "Je prépare les variantes de la démo."
      : "Je demande des variantes à une seconde IA. Elle ne touche pas au navigateur.", { important: true, interrompre: true });
    try {
      const reponse = await api("/api/batrang/variantes", { method: "POST", corps });
      if (corps.url) Adresses.retenir(corps.url);
      changerEtat(avant);
      this.afficher(reponse);
      annoncer(reponse.say, { important: true });
    } catch (erreur) {
      changerEtat("erreur");
      annoncer(erreur.message, { important: true });
    } finally {
      this.occupe = false;
      $("bouton-batrang").disabled = false;
    }
  },

  afficher(reponse) {
    this.reponse = reponse;
    const code = reponse.cas.split(" ")[0];
    $("batrang-titre").textContent = `Batrang : variantes de ${/\d/.test(code) && code.includes("-") ? code : reponse.cas}`;
    $("batrang-origine").textContent = reponse.demo
      ? "Démo sans IA : ces variantes ont été écrites d'avance, pour montrer ce que fait Batrang. Avec Gemini ou Claude, une seconde IA les écrit à partir de votre cas : elle ne pilote pas le navigateur et ne voit aucun mot de passe."
      : "Écrites par une seconde IA, en un appel au modèle. Elle ne pilote pas le navigateur et ne voit aucun mot de passe. Chaque variante se joue sur le site du cas, nulle part ailleurs.";
    this.cartes = reponse.variantes.map((v) => this.carte(v));
    $("batrang-variantes").replaceChildren(...this.cartes);
    $("batrang-ecartees-liste").replaceChildren(...reponse.ecartees.map((raison) => element("li", "", raison)));
    $("batrang-ecartees").hidden = !reponse.ecartees.length;
    $("batrang-message").textContent = "";
    this.majCout();
    if (!this.fenetre().open) this.fenetre().showModal();
  },

  // Une variante : case à cocher, titre, ce qu'elle cherche, puis ses étapes et ses résultats attendus, dépliables
  carte(v) {
    const item = element("li", "proposition");
    const tete = element("label", "proposition-tete");
    const boite = element("input");
    boite.type = "checkbox";
    boite.checked = true;
    boite.addEventListener("change", () => this.majCout());
    tete.append(boite, element("span", "proposition-titre", `V${v.numero} ${v.titre}`));
    if (v.technique) tete.append(element("span", "priorite", v.technique));
    item.append(tete);
    if (v.idee) item.append(element("p", "proposition-phrase", v.idee));
    const details = element("details");
    const lignes = ["Étapes", ...v.etapes.map((e, i) => `${i + 1}. ${e}`), "", "Résultats attendus", ...v.resultats.map((r) => `- ${r}`)];
    details.append(element("summary", "", `${pluriel(v.etapes.length, "étape")}, ${pluriel(v.resultats.length, "résultat")} attendu${v.resultats.length > 1 ? "s" : ""}`),
                   element("pre", "gherkin", lignes.join("\n")));
    item.append(details);
    item.coche = boite;
    item.numero = v.numero;
    return item;
  },

  choix() { return this.cartes.filter((carte) => carte.coche.checked).map((carte) => carte.numero); },

  // Le coût annoncé avant de lancer : le plafond d'appels au modèle pour les variantes cochées
  majCout() {
    const n = this.choix().length;
    const cout = this.reponse.cout;
    const oracle = $("option-oracle").checked;
    let texte = "Cochez au moins une variante.";
    if (n && this.reponse.demo) texte = `${pluriel(n, "variante")} cochée${n > 1 ? "s" : ""}. Démo sans IA : aucun appel au modèle.`;
    else if (n) {
      const parVariante = cout.actions + (oracle ? cout.oracle : 0) + cout.diagnostic;
      const detail = `${pluriel(cout.actions, "action")}${oracle ? `, ${cout.oracle} regards d'Oracle` : ""}, ${cout.diagnostic} diagnostic`;
      texte = `${pluriel(n, "variante")} cochée${n > 1 ? "s" : ""} : ${n * parVariante} appels au modèle au plus (${n > 1 ? "par variante : " : ""}${detail}).`;
    }
    $("batrang-cout").textContent = texte;
    $("batrang-lancer").disabled = !n;
  },

  // Joue les variantes cochées : une mission par variante, suivie en direct comme les autres
  async lancer() {
    const choix = this.choix();
    if (!choix.length || !this.reponse) return;
    $("batrang-lancer").disabled = true;
    try {
      const reponse = await api("/api/batrang", { method: "POST", corps: { ...reglagesMission(), proposition: this.reponse.proposition, choix } });
      this.fenetre().close();
      annoncer(reponse.say, { important: true, interrompre: true });
      suivre(reponse.id);
    } catch (erreur) {
      $("batrang-message").dataset.ton = "alerte";
      $("batrang-message").textContent = erreur.message;
      $("batrang-lancer").disabled = false;
    }
  },
};
