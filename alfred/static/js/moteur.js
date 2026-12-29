// Le choix du moteur (Gemini, Claude, démo), de son modèle, et ce qui empêche de lancer une mission.

import { $, api, element, etat, MAC, NOMS_MOTEURS, PAUSES } from "./outils.js";
import { annoncer, Ecoute } from "./voix.js";
import { urlValide } from "./cas.js";

// --- Moteur et options ----------------------------------------------------------------
export function moteurPret(nom) { return Boolean(etat.statut && etat.statut.providers[nom] && etat.statut.providers[nom].ready); }

export function ajusterMoteur(nouveau) {
  const sel = etat.selection;
  const demoPossible = Boolean(sel && sel.demo);
  if (nouveau) etat.moteur = nouveau;
  else if (etat.moteur === "scripted" && !demoPossible) etat.moteur = moteurPret("gemini") ? "gemini" : moteurPret("claude") ? "claude" : "gemini";
  else if (etat.moteur !== "scripted" && demoPossible && !moteurPret(etat.moteur)) etat.moteur = "scripted";
  for (const radio of document.querySelectorAll('input[name="moteur"]')) {
    radio.checked = radio.value === etat.moteur;
    radio.disabled = radio.value === "scripted" ? !demoPossible : false;
  }
  if (!etat.pauseTouchee) $("option-pause").value = PAUSES[etat.moteur];
  const aide = $("aide-moteur");
  const infos = etat.statut ? etat.statut.providers[etat.moteur] : null;
  if (etat.moteur === "scripted") { aide.dataset.ton = ""; aide.textContent = "Rejoue un scénario enregistré : aucune clé d'API nécessaire."; }
  else if (infos && !infos.ready) { aide.dataset.ton = "alerte"; aide.textContent = infos.hint; }
  else { aide.dataset.ton = ""; aide.textContent = ""; }
  Modele.remplir(etat.moteur);
  const pret = etat.moteur === "scripted" || moteurPret(etat.moteur);
  const pastille = $("moteur-etat");
  pastille.dataset.pret = pret ? "oui" : "non";
  $("moteur-etat-texte").textContent = etat.moteur === "scripted" ? "Démo sans IA" : `${NOMS_MOTEURS[etat.moteur]} ${pret ? "prêt" : ": clé absente"}`;
  majBoutons();
}

// Ce qui empêche de lancer la mission, en une phrase ; vide si rien ne bloque.
export function raisonBlocage() {
  if (!etat.selection) return "Choisissez d'abord un cas de test.";
  if (!etat.selection.custom && !urlValide()) return "L'adresse à tester doit commencer par http:// ou https://.";
  const pret = etat.moteur === "scripted" ? Boolean(etat.selection.demo) : moteurPret(etat.moteur);
  return pret ? "" : $("aide-moteur").textContent;
}

export function peutLancer() {
  return !(etat.mission && !etat.mission.fini) && raisonBlocage() === "";
}

export function majBoutons() {
  const enCours = Boolean(etat.mission && !etat.mission.fini);
  $("bouton-lancer").disabled = !peutLancer();
  $("bouton-lancer").hidden = enCours;
  $("bouton-arret").hidden = !enCours;
  $("ligne-stabilite").hidden = $("ligne-batrang").hidden = enCours || !peutLancer();
  for (const b of document.querySelectorAll(".carte-cas, #bouton-accueil, #bouton-nouveau-site, #bouton-ecrire, #bouton-proposer, #bouton-smoke, #bouton-audit, #bouton-tension, #option-modele, #option-oracle-modele, input[name='moteur'], #option-fenetre, #option-pause, #option-sans-memoire, #option-oracle, #option-navigateur, #option-appareil, #url-mission, #url-retablir")) {
    if (b.name === "moteur" && b.value === "scripted" && !(etat.selection && etat.selection.demo)) continue;
    b.disabled = enCours;
  }
  const raccourci = MAC ? "Cmd + Entrée" : "Ctrl + Entrée";
  const indice = $("indice");
  indice.dataset.ton = "";
  if (enCours) indice.textContent = "Vous pouvez arrêter la mission à tout moment.";
  else if (etat.selection && !peutLancer()) { indice.dataset.ton = "alerte"; indice.textContent = raisonBlocage(); }
  else indice.textContent = Ecoute.disponible ? `${raccourci} lance la mission. Parlez-moi librement, au micro ou par écrit.`
    : `${raccourci} lance la mission. Écrivez-moi librement, par exemple : quels tests ont échoué aujourd'hui ?`;
}

// --- Modèle de chaque moteur : choisi ici, enregistré dans le .env de l'ordinateur ----------
export const Modele = {
  remplir(moteur) {
    const ligne = $("ligne-modele"), liste = $("option-modele");
    const infos = etat.statut ? etat.statut.providers[moteur] : null;
    const suggestions = (etat.statut && etat.statut.modeles && etat.statut.modeles[moteur]) || [];
    ligne.hidden = moteur === "scripted" || !infos;
    if (ligne.hidden) { $("ligne-oracle").hidden = true; return; }
    liste.replaceChildren();
    const options = suggestions.map((m) => [m.id, m.libelle]);
    if (!options.some(([id]) => id === infos.model)) options.unshift([infos.model, infos.model]);
    for (const [id, libelle] of options) {
      const option = element("option", "", libelle);
      option.value = id;
      liste.append(option);
    }
    liste.value = infos.model;
    liste.dataset.moteur = moteur;
    // Oracle, l'agent de vision : le même modèle que le pilote, ou un modèle plus fort du même moteur
    const oracle = $("option-oracle-modele");
    $("ligne-oracle").hidden = false;
    oracle.replaceChildren();
    const choix = [["", "Le même que le pilote"], ...suggestions.map((m) => [m.id, m.libelle])];
    if (infos.oracle && !choix.some(([id]) => id === infos.oracle)) choix.push([infos.oracle, infos.oracle]);
    for (const [id, libelle] of choix) {
      const option = element("option", "", libelle);
      option.value = id;
      oracle.append(option);
    }
    oracle.value = infos.oracle || "";
    oracle.dataset.moteur = moteur;
  },
  async choisirOracle() {
    const liste = $("option-oracle-modele"), moteur = liste.dataset.moteur;
    try {
      const reponse = await api("/api/modele", { method: "POST", corps: { moteur, modele: liste.value, role: "oracle" } });
      etat.statut.providers = reponse.providers;
      const nom = reponse.modele ? liste.selectedOptions[0].textContent : "le modèle du pilote";
      annoncer(`Oracle regardera l'écran avec ${nom}, dès la prochaine mission.`, { parler: false });
    } catch (erreur) {
      annoncer(erreur.message, { important: true });
      this.remplir(moteur);
    }
  },
  async choisir() {
    const liste = $("option-modele"), moteur = liste.dataset.moteur;
    try {
      const reponse = await api("/api/modele", { method: "POST", corps: { moteur, modele: liste.value } });
      etat.statut.providers = reponse.providers;
      ajusterMoteur();
      annoncer(`Modèle de ${NOMS_MOTEURS[moteur]} : ${reponse.modele}. Il servira dès la prochaine mission.`, { parler: false });
    } catch (erreur) {
      annoncer(erreur.message, { important: true });
      this.remplir(moteur);
    }
  },
};
