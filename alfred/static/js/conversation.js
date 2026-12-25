// La conversation libre : la phrase part au modèle, la réponse revient avec une action contrôlée.

import { $, api, etat } from "./outils.js";
import { annoncer } from "./voix.js";
import { changerEtat } from "./cadran.js";
import { choisirCas, majSite, ouvrirEditeur } from "./cas.js";
import { arreter, choisirAppareil, lancer, relancerEchecs } from "./mission.js";
import { ouvrirFichier } from "./fichiers.js";
import { Propositions } from "./propositions.js";
import { Batrang } from "./batrang.js";

// Les liens de la documentation officielle cités par Alfred : ils viennent du programme, jamais du modèle.
function afficherSources(sources) {
  const liste = $("sources");
  liste.replaceChildren(...(sources || []).filter((source) => /^https:\/\//.test(source.url || "")).map((source) => {
    const lien = document.createElement("a");
    lien.href = source.url;
    lien.target = "_blank";
    lien.rel = "noopener";
    lien.textContent = source.titre;
    const ligne = document.createElement("li");
    ligne.append(lien);
    return ligne;
  }));
  liste.hidden = !liste.children.length;
}

// --- Conversation libre : la phrase part au modèle avec le contexte, la réponse revient avec une action contrôlée --
export async function converser(texte) {
  if (etat.conversant) return annoncer("Un instant, je vous réponds.", { important: true });
  afficherSources([]);
  const enMission = Boolean(etat.mission && !etat.mission.fini);
  const avant = document.body.dataset.etat;
  etat.conversant = true;
  $("dialogue-texte").disabled = $("dialogue-envoyer").disabled = true;
  if (!enMission) changerEtat("think");
  annoncer("Je réfléchis…", { parler: false });
  try {
    const r = await api("/api/conversation", { method: "POST", corps: {
      texte, historique: etat.historique.slice(-6), provider: etat.moteur,
      selection: etat.selection && etat.selection.id ? etat.selection.id : null, fichiers: Object.keys(etat.fichiers || {}) } });
    etat.historique.push({ role: "testeur", texte }, { role: "alfred", texte: r.reponse });
    if (!enMission && document.body.dataset.etat === "think") changerEtat(avant);
    // Pour un lancement, Alfred annonce déjà le départ de la mission : la réponse s'affiche sans être lue deux fois
    annoncer(r.reponse, { important: true, interrompre: true, parler: !["lancer", "relancer_echecs", "batrang"].includes(r.action.type) });
    afficherSources(r.sources);
    executerAction(r.action);
  } catch (erreur) {
    if (!enMission && document.body.dataset.etat === "think") changerEtat(avant);
    annoncer(erreur.message, { important: true });
  } finally {
    etat.conversant = false;
    $("dialogue-texte").disabled = $("dialogue-envoyer").disabled = false;
  }
}

export function executerAction(action) {
  if (!action || action.type === "aucune") return;
  if (action.type === "arreter") return arreter();
  if (action.type === "relancer_echecs") return relancerEchecs();
  if (action.type === "ouvrir") return ouvrirFichier(action.fichier, action.url, action.titre);
  if (action.type === "lancer" || action.type === "selectionner") {
    const cas = etat.cas.find((c) => c.id === action.cas);
    if (!cas) return;
    if (action.type === "lancer" && etat.mission && !etat.mission.fini) return annoncer("Une mission est déjà en cours.", { important: true });
    choisirCas(cas);
    // Un cas affiché avec une adresse : celle que le modèle proposait sans que le testeur l'ait donnée. Rien ne part sans lui.
    if (action.url) { $("url-mission").value = action.url; majSite(); }
    if (action.navigateur) $("option-navigateur").value = action.navigateur;  // « lance le cas 3 sur Firefox »
    if (action.appareil !== undefined) choisirAppareil(action.appareil);  // « ... sur un iPhone »
    return action.type === "lancer" ? lancer() : undefined;
  }
  if (action.type === "batrang") {  // « tu peux chercher des bugs sur CT-11 ? » : les variantes sont demandées, rien n'est joué
    if (action.cas) {
      const cas = etat.cas.find((c) => c.id === action.cas);
      if (!cas) return;
      if (etat.mission && !etat.mission.fini) return annoncer("Une mission est déjà en cours.", { important: true });
      choisirCas(cas);
    }
    return Batrang.proposer();
  }
  if (action.type === "rediger") {  // le cas dicté s'affiche ; « vas-y » le lance
    ouvrirEditeur(action.markdown);
    return;
  }
  if (action.type === "proposer") {
    Propositions.ouvrir();
    $("prop-url").value = action.url;
    Propositions.choisirOnglet("site");
    Propositions.majMoteur();
    // Une adresse que le testeur n'a pas donnée (le serveur le dit) : elle s'affiche, et c'est lui qui lance l'analyse
    if (action.attente) return Propositions.message("Cette adresse, c'est Alfred qui la propose : vérifiez-la, puis cliquez sur « Analyser le site ».", "alerte");
    return Propositions.analyser();
  }
}
