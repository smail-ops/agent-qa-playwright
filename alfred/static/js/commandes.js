// Les commandes simples, dites ou écrites, comprises sans IA.

import { etat } from "./outils.js";
import { annoncer, identite, salutation } from "./voix.js";
import { choisirCas } from "./cas.js";
import { ajusterMoteur } from "./moteur.js";
import { arreter, lancer, relancerEchecs, testerStabilite } from "./mission.js";
import { ouvrirFichier } from "./fichiers.js";
import { converser } from "./conversation.js";
import { Synthese } from "./synthese.js";
import { Batrang } from "./batrang.js";

// --- Commandes vocales ----------------------------------------------------------------
const NOMBRES = { zero: 0, un: 1, une: 1, deux: 2, trois: 3, quatre: 4, cinq: 5, six: 6, sept: 7, huit: 8, neuf: 9, dix: 10 };

// Les commandes simples sont comprises ici, sans IA. Une question ou une phrase libre part au modèle (converser).
export function comprendre(texte) {
  const t = texte.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[-'’,.!?;:]/g, " ").replace(/\s+/g, " ").trim()
    .replace(/^alfred /, "");
  // « Qui es-tu ? », « présente-toi », « qui t'a créé ? » : Alfred se présente lui-même, sans IA.
  // Le micro entend souvent « qui est tu », et le prénom arrive parfois à la fin : « qui es-tu Alfred ».
  const sansNom = t.replace(/ alfred$/, "");
  if (/^(qui (es|est|et) tu( toi)?|qui etes vous|(tu es|t es|vous etes) qui( toi)?|qui tu es|presente toi|presentez vous|comment tu t appelles|comment vous appelez vous|c est quoi ton nom|quel est ton nom|quel est votre nom|qui t a (cree|concu|fait|programme)|qui vous a (cree|concu|fait|programme)|qui est ton (createur|auteur))$/.test(sansNom)
      || /^(qui est|c est qui) alfred$/.test(t)) {
    return { type: "presenter" };
  }
  // « On peut livrer ? », « fais le point », « la synthèse pour le chef de projet » : le point de recette, calculé sans IA
  if (/\b(synthese|point de recette|(fais|faites|faire) le point|(on peut|peut on|pouvons nous) livrer)\b/.test(t)) return { type: "synthese" };
  const question = /\?\s*$/.test(texte.trim()) || /\b(pourquoi|comment|combien|quand|quel|quelle|quels|quelles|est ce que|qu est ce|lequel|laquelle)\b/.test(t);
  if (question) return { type: "inconnu" };
  if (/\b(arrete|arreter|stop|annule|annuler|interromps)\b/.test(t)) return { type: "arreter" };
  // « Relance les tests en échec », « rejoue les tests qui ont échoué » : une série de missions
  if (/\b(relance|relancer|relances|rejoue|rejouer|refais|refaire|reexecute|reexecuter|repasse|repasser)\b.*\b(echec|echecs|echoue|echoues|echouee|echouees|rate|rates|ratees|ko|fail|failed)\b/.test(t)) {
    return { type: "relancer_echecs" };
  }
  // « Lance Batrang », « chasse aux bugs » : une seconde IA propose des variantes du cas choisi. Le micro entend « batarang »
  if (/\b(bat ?a?rang|chasseur de bugs?|(chasse|cherche|trouve) (aux|les|des) (bugs?|defauts?|anomalies?))\b/.test(t)) return { type: "batrang" };
  // « Teste la stabilité », « ce test est-il instable » : le cas choisi, joué plusieurs fois
  if (/\b(stabilite|instable|flaky)\b/.test(t)) return { type: "stabilite" };
  if (/^(vas y|go|c est parti|on y va|allez y|lance|lance le|lance la mission|lance le test|demarre)$/.test(t)) return { type: "lancer_courant" };
  if (/\b(ouvre|ouvrir|montre|affiche|lis)\b/.test(t)) {  // « ouvre le rapport du test 3 » : un fichier, pas un lancement
    const fichier = fichierDemande(t);
    if (fichier) return { type: "ouvrir", fichier };
  }
  // Une phrase longue (« lance le cas 3 sur le site de recette ») dit plus qu'une commande : elle part au modèle
  const court = t.split(" ").length <= 6;
  if (!court) return { type: "inconnu" };
  if (/\bdemo(nstration)?\b/.test(t)) return { type: "lancer", code: "CT-00", demo: true };
  const cas = t.match(/\b(?:c ?t|cas|test)\s*(?:numero\s*|n\s*)?(\d{1,3}|zero|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)\b/);
  if (cas) {
    const n = /^\d+$/.test(cas[1]) ? parseInt(cas[1], 10) : NOMBRES[cas[1]];
    return { type: "lancer", code: "CT-" + String(n).padStart(2, "0") };
  }
  const fichier = fichierDemande(t);
  if (fichier) return { type: "ouvrir", fichier };
  if (/^(bonjour|bonsoir|salut|hello|coucou)( alfred)?$/.test(t)) return { type: "saluer" };
  if (/^(aide|aide moi|les commandes|que sais tu faire|que peux tu faire)$/.test(t)) return { type: "aide" };
  return { type: "inconnu" };
}

function fichierDemande(t) {
  if (/\b(postman|newman|collection)\b/.test(t)) return "postman";
  if (/\b(anomalie|bug|fiche)\b/.test(t)) return "anomalie";
  if (/\brapport\b/.test(t)) return "rapport";
  if (/\b(gherkin|guerkin|gherkine|scenario|bdd)\b/.test(t)) return "gherkin";
  if (/\brobot\b/.test(t)) return "robot";
  if (/\b(pytest|script)\b/.test(t)) return "pytest";
  return null;
}

export function executer(commande, texte = "") {
  if (commande.type === "arreter") return arreter();
  if (commande.type === "relancer_echecs") return relancerEchecs();
  if (commande.type === "stabilite") return testerStabilite();
  if (commande.type === "batrang") return Batrang.proposer();
  if (commande.type === "synthese") return Synthese.preparer();
  if (commande.type === "lancer_courant") return lancer();
  if (commande.type === "lancer") {
    const cas = etat.cas.find((c) => c.code === commande.code);
    if (!cas) return annoncer(`Je ne trouve pas le cas ${commande.code}.`, { important: true });
    if (etat.mission && !etat.mission.fini) return annoncer("Une mission est déjà en cours.", { important: true });
    choisirCas(cas);
    if (commande.demo) ajusterMoteur("scripted");
    return lancer();
  }
  if (commande.type === "ouvrir") return ouvrirFichier(commande.fichier);
  if (commande.type === "saluer") return annoncer(salutation(), { important: true });
  if (commande.type === "presenter") return annoncer(identite(), { important: true });
  if (commande.type === "aide") return annoncer("Dites par exemple : lance la démo, lance le cas 1, relance les tests en échec, teste la stabilité, fais le point, arrête, ou ouvre le rapport. Vous pouvez aussi me parler librement : pourquoi le dernier test a échoué ? Ou dictez-moi un cas de test.", { important: true });
  if (texte) return converser(texte);
  return annoncer("Je n'ai pas compris. Dites par exemple : lance la démo, ou lance le cas 1.", { important: true });
}
