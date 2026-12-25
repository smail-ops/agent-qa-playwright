// Lancer, arrêter et relancer des missions, seules ou en série.

import { $, api, etat } from "./outils.js";
import { Adresses } from "./adresses.js";
import { annoncer } from "./voix.js";
import { changerEtat } from "./cadran.js";
import { moteurPret, peutLancer, raisonBlocage } from "./moteur.js";
import { suivre } from "./journal.js";

// --- Missions -----------------------------------------------------------------------
// Réglages communs à une mission et à la relance des tests en échec
export function reglagesMission() {
  return { provider: etat.moteur, headed: $("option-fenetre").checked, pause: parseFloat($("option-pause").value) || 0,
           memoire: !$("option-sans-memoire").checked, oracle: $("option-oracle").checked,
           navigateur: $("option-navigateur").value, appareil: $("option-appareil").value };
}

export async function lancer() { return partir({}); }

// « Appliquer » sous le verdict : le même cas repart, avec le réglage que la solution change.
// choix : { mission, code }, les deux repères de la solution ; le serveur retrouve le reste.
export async function appliquerSolution(choix) { return partir({ solution: choix }); }

async function partir(plus) {
  if (!peutLancer()) {
    if (etat.mission && !etat.mission.fini) annoncer("Une mission est déjà en cours.");
    else annoncer(raisonBlocage(), { important: true });
    return;
  }
  const corps = { ...reglagesMission(), ...plus };
  if (etat.selection.custom) corps.markdown = $("editeur-texte").value;
  else {
    corps.case = etat.selection.id;
    const adresse = $("url-mission").value.trim();
    if (adresse !== etat.selection.url) corps.url = adresse;  // même cas, autre site
  }
  try {
    const reponse = await api("/api/missions", { method: "POST", corps });
    if (corps.url) Adresses.retenir(corps.url);
    suivre(reponse.id);
    // Alfred applique une solution avant le cas demandé (session manquante) : il le dit d'abord
    if (reponse.say) annoncer(reponse.say, { important: true, interrompre: true });
  } catch (erreur) {
    changerEtat("erreur");
    annoncer(erreur.message, { important: true });
  }
}

// Test de stabilité : le même cas joué plusieurs fois, pour savoir si son résultat est fiable
export async function testerStabilite() {
  if (!peutLancer()) return annoncer(etat.mission && !etat.mission.fini ? "Une mission est déjà en cours." : raisonBlocage(), { important: true });
  const corps = { ...reglagesMission(), fois: Number($("stabilite-fois").value) };
  if (etat.selection.custom) corps.markdown = $("editeur-texte").value;
  else {
    corps.case = etat.selection.id;
    const adresse = $("url-mission").value.trim();
    if (adresse !== etat.selection.url) corps.url = adresse;
  }
  try {
    const r = await api("/api/stabilite", { method: "POST", corps });
    annoncer(`Je joue ce test ${r.fois} fois de suite pour voir s'il est fiable.`, { important: true, interrompre: true });
    suivre(r.id);
  } catch (erreur) {
    changerEtat("erreur");
    annoncer(erreur.message, { important: true });
  }
}

export async function arreter() {
  clearTimeout(etat.suivante);  // une relance en série s'arrête aussi
  if (!etat.mission || etat.mission.fini) return annoncer("Aucune mission en cours.");
  annoncer("J'arrête la mission.", { important: true, interrompre: true });
  try { await api(`/api/missions/${etat.mission.id}/stop`, { method: "POST", corps: {} }); }
  catch (erreur) { annoncer(erreur.message, { important: true }); }
}

// Un appareil absent de la liste (« iPhone 13 », demandé à la voix) y est ajouté
export function choisirAppareil(nom) {
  const liste = $("option-appareil");
  if (nom && !Array.from(liste.options).some((option) => option.value === nom)) liste.append(new Option(nom, nom));
  liste.value = nom || "";
}

// « Relance les tests en échec » : Alfred retrouve les cas dont la dernière exécution n'a pas réussi,
// et les relance l'un après l'autre (une mission par cas, suivie en direct comme les autres).
export async function relancerEchecs() {
  if (etat.mission && !etat.mission.fini) return annoncer("Une mission est déjà en cours.", { important: true });
  if (etat.moteur !== "scripted" && !moteurPret(etat.moteur)) return annoncer($("aide-moteur").textContent, { important: true });
  try {
    const r = await api("/api/relance", { method: "POST", corps: reglagesMission() });
    annoncer(r.say, { important: true, interrompre: true });
    if (r.id) suivre(r.id);
  } catch (erreur) {
    changerEtat("erreur");
    annoncer(erreur.message, { important: true });
  }
}
