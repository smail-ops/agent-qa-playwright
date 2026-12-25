// Outils communs à toutes les fenêtres : l'état de la page, les appels au serveur, les petits réglages gardés par le navigateur.

export const $ = (id) => document.getElementById(id);
export const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
export const WINDOWS = /Win/.test(navigator.platform || navigator.userAgent);
export const EDGE = /Edg\//.test(navigator.userAgent);
export const PAUSES = { scripted: 1.5, gemini: 4, claude: 0 };  // la pause de 4 s ménage le quota gratuit de Gemini
export const MOTS = { pret: "Prêt", observe: "Observe", think: "Réfléchit", act: "Agit", ecoute: "Écoute",
               attente: "Patiente", pass: "Réussi", fail: "Échec", bloque: "Bloqué", erreur: "Erreur" };
export const VERDICTS = { PASS: ["pass", "Réussi"], FAIL: ["fail", "Échec"], BLOQUE: ["bloque", "Bloqué"] };
export const NOMS_MOTEURS = { gemini: "Gemini", claude: "Claude", scripted: "Démo sans IA" };

export const etat = {
  statut: null, cas: [], selection: null, moteur: "scripted", pauseTouchee: false,
  mission: null, source: null, fichiers: {}, dossier: "", debut: 0, chrono: null, maxEtapes: 20,
  etatAvantEcoute: "pret", reflexion: null,
  historique: [], conversant: false,  // conversation libre : les derniers échanges, envoyés avec chaque phrase
};

// --- Petits outils ------------------------------------------------------------------
export const memoire = {
  lire(cle, defaut = "") { try { const v = localStorage.getItem("alfred." + cle); return v === null ? defaut : v; } catch { return defaut; } },
  ecrire(cle, valeur) { try { localStorage.setItem("alfred." + cle, valeur); } catch { /* stockage indisponible */ } },
};

export async function api(chemin, options = {}) {
  const init = { method: options.method || "GET", headers: {} };
  if (options.corps !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.corps);
  }
  let reponse;
  try { reponse = await fetch(chemin, init); }
  catch { throw new Error("Alfred ne répond plus. Relancez python -m alfred dans le terminal."); }
  const donnees = await reponse.json().catch(() => ({}));
  if (!reponse.ok) throw new Error(donnees.error || `Erreur ${reponse.status}`);
  return donnees;
}

export function element(tag, classe, texte) {
  const el = document.createElement(tag);
  if (classe) el.className = classe;
  if (texte !== undefined) el.textContent = texte;
  return el;
}
