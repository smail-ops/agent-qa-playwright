// Les couleurs du code affiché dans la fenêtre des fichiers : un découpage simple, ligne par ligne, sans bibliothèque.
//
// colorer(texte, langage) rend la liste des lignes ; une ligne est une liste de morceaux [classe, texte]. Recollés, les
// morceaux redonnent le texte exact : la fenêtre ne change jamais un fichier, elle le colore.
//
// Les classes : c-cle (mot du langage), c-txt (texte entre guillemets), c-com (commentaire), c-var (variable, nombre),
// c-sec (section d'un fichier Robot), c-nom (ce qui est défini : fonction, test, mot-clé), c-dec (décorateur, étiquette),
// c-dim (suite de ligne).

// Un morceau de plus sur la ligne. Deux morceaux sans couleur qui se suivent n'en font qu'un.
function ajouter(ligne, classe, texte) {
  if (!texte) return;
  const dernier = ligne[ligne.length - 1];
  if (!classe && dernier && !dernier[0]) dernier[1] += texte;
  else ligne.push([classe, texte]);
}

// Découpe un texte selon un motif : decider(trouvaille) donne la classe de ce que le motif a trouvé, le reste prend la classe « fond ».
function decouper(ligne, texte, motif, decider, fond = "") {
  let fin = 0;
  for (const trouvaille of texte.matchAll(motif)) {
    ajouter(ligne, fond, texte.slice(fin, trouvaille.index));
    ajouter(ligne, decider(trouvaille), trouvaille[0]);
    fin = trouvaille.index + trouvaille[0].length;
  }
  ajouter(ligne, fond, texte.slice(fin));
}

// --- Python ---------------------------------------------------------------------------
const MOTS_PYTHON = new Set(("False None True and as assert async await break class continue def del elif else except finally for from "
  + "global if import in is lambda nonlocal not or pass raise return try while with yield").split(" "));
const TRIPLE = /^[rbfuRBFU]{0,2}("""|''')/;
const CHAINE = /^[rbfuRBFU]{0,2}(?:"(?:[^"\\]|\\.)*"?|'(?:[^'\\]|\\.)*'?)/;
const NOM = /^[\p{L}_][\p{L}\p{N}_]*/u;
const NOMBRE = /^\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?/;

function python(lignes) {
  let ouverte = "";  // le délimiteur d'une chaîne commencée sur une ligne d'avant : """ ou '''
  return lignes.map((texte) => {
    const ligne = [];
    let i = 0, definit = false;  // definit : le mot d'avant est def ou class, le nom qui suit est ce qui est défini
    if (ouverte) {
      const fin = texte.indexOf(ouverte);
      if (fin < 0) { ajouter(ligne, "c-txt", texte); return ligne; }
      ajouter(ligne, "c-txt", texte.slice(0, fin + 3));
      i = fin + 3;
      ouverte = "";
    }
    while (i < texte.length) {
      const reste = texte.slice(i);
      let trouve;
      if (reste[0] === "#") { ajouter(ligne, "c-com", reste); break; }
      if ((trouve = TRIPLE.exec(reste))) {
        const fin = reste.indexOf(trouve[1], trouve[0].length);
        if (fin < 0) { ajouter(ligne, "c-txt", reste); ouverte = trouve[1]; break; }
        ajouter(ligne, "c-txt", reste.slice(0, fin + 3));
        i += fin + 3;
      } else if ((trouve = CHAINE.exec(reste))) {
        ajouter(ligne, "c-txt", trouve[0]);
        i += trouve[0].length;
      } else if (reste[0] === "@" && !texte.slice(0, i).trim() && (trouve = /^@[\w.]+/.exec(reste))) {
        ajouter(ligne, "c-dec", trouve[0]);
        i += trouve[0].length;
      } else if ((trouve = NOM.exec(reste))) {
        const mot = trouve[0];
        ajouter(ligne, definit ? "c-nom" : MOTS_PYTHON.has(mot) ? "c-cle" : "", mot);
        definit = mot === "def" || mot === "class";
        i += mot.length;
      } else if ((trouve = NOMBRE.exec(reste))) {
        ajouter(ligne, "c-var", trouve[0]);
        i += trouve[0].length;
      } else {
        ajouter(ligne, "", reste[0]);
        i += 1;
      }
    }
    return ligne;
  });
}

// --- Gherkin, et ses mots repris par Robot Framework -----------------------------------
// Les mots qui ouvrent une étape, en français et en anglais. Le plus long d'abord : « Et que » avant « Et ».
const ETAPE = new RegExp("^(?:(?:[ÉE]tant donnée?s? qu|Sachant qu|Lorsqu|Et qu|Mais qu)['’]"
  + "|(?:[ÉE]tant donnée?s? que|Sachant que|Lorsque|Et que|Mais que|[ÉE]tant donnée?s?|Soit|Sachant|Quand|Alors|Donc|Et|Mais"
  + "|Given|When|Then|And|But)(?=\\s|$))");
const TITRE_GHERKIN = new RegExp("^(?:Fonctionnalité|Plan du [Ss]c[ée]nario|Scénario|Exemples|Exemple|Contexte|Règle|Feature"
  + "|Scenario Outline|Scenario Template|Scenario|Background|Examples|Example|Rule):");
const GUILLEMETS_OU_PARAMETRE = /"[^"]*"|<[^<>\s][^<>]*>/g;

function gherkin(lignes) {
  return lignes.map((texte) => {
    const ligne = [];
    const marge = /^\s*/.exec(texte)[0];
    const corps = texte.slice(marge.length);
    ajouter(ligne, "", marge);
    if (corps.startsWith("#")) { ajouter(ligne, "c-com", corps); return ligne; }
    if (corps.startsWith("@")) {  // les étiquettes : @CT-90 @panier
      for (const part of corps.split(/(\s+)/)) ajouter(ligne, part.startsWith("@") ? "c-dec" : "", part);
      return ligne;
    }
    const mot = TITRE_GHERKIN.exec(corps) || ETAPE.exec(corps);
    if (mot) ajouter(ligne, "c-cle", mot[0]);
    decouper(ligne, corps.slice(mot ? mot[0].length : 0), GUILLEMETS_OU_PARAMETRE, (t) => (t[0][0] === '"' ? "c-txt" : "c-var"));
    return ligne;
  });
}

// --- Robot Framework --------------------------------------------------------------------
const CONTROLE = new Set(["IF", "ELSE", "ELSE IF", "END", "FOR", "WHILE", "TRY", "EXCEPT", "FINALLY", "RETURN", "BREAK", "CONTINUE", "VAR", "GROUP"]);
// Les mots qui suivent, plus loin sur la même ligne : FOR ... IN RANGE ..., IF ... ELSE ...
const DANS_LA_LIGNE = new Map([["FOR", new Set(["IN", "IN RANGE", "IN ENUMERATE", "IN ZIP"])], ["IF", new Set(["ELSE", "ELSE IF"])]]);
const VARIABLE = "[$@&%]\\{(?:[^{}]|\\{[^{}]*\\})*\\}";  // ${nom}, @{liste}, &{dictionnaire}, %{ENVIRONNEMENT}, %{${imbriquée}}
const VARIABLES = new RegExp(VARIABLE, "g");
const VARIABLES_ET_GUILLEMETS = new RegExp(`${VARIABLE}|"[^"]*"`, "g");
const SECTIONS = [[/^(setting|param)/, "reglages"], [/^variable/, "variables"], [/^(test case|task|cas de test|tâche)/, "tests"],
                  [/^(keyword|mots?[- ]cl)/, "mots"]];

function robot(lignes) {
  let section = "";
  return lignes.map((texte) => {
    const ligne = [];
    const titre = /^(\*+\s*([^*]+?)\s*\**)(\s*)$/.exec(texte);  // *** Settings ***
    if (titre) {
      const nom = titre[2].toLowerCase();
      section = (SECTIONS.find(([motif]) => motif.test(nom)) || [null, "autre"])[1];
      ajouter(ligne, "c-sec", titre[1]);
      ajouter(ligne, "", titre[3]);
      return ligne;
    }
    // Les cellules d'une ligne sont séparées par deux espaces au moins, ou une tabulation
    const cellules = texte.split(/( {2,}|\t+)/);
    const premiere = cellules.findIndex((cellule, k) => k % 2 === 0 && cellule);
    const enMarge = premiere === 0;  // la ligne commence sans retrait : un nom de test ou de mot-clé, un réglage
    for (let k = 0; k < cellules.length; k += 1) {
      const cellule = cellules[k];
      if (k % 2) ajouter(ligne, "", cellule);
      else if (cellule.startsWith("#")) { ajouter(ligne, "c-com", cellules.slice(k).join("")); break; }  // # n'ouvre un commentaire qu'en début de cellule
      else if (cellule === "...") ajouter(ligne, "c-dim", cellule);
      else if (k === premiere && enMarge && section === "reglages") ajouter(ligne, "c-cle", cellule);
      else if (k === premiere && enMarge && (section === "tests" || section === "mots")) decouper(ligne, cellule, VARIABLES, () => "c-var", "c-nom");
      else if (k === premiere && !enMarge && (CONTROLE.has(cellule) || /^\[[\p{L} ]+\]$/u.test(cellule))) ajouter(ligne, "c-cle", cellule);
      else if (k > premiere && DANS_LA_LIGNE.has(cellules[premiere]) && DANS_LA_LIGNE.get(cellules[premiere]).has(cellule)) ajouter(ligne, "c-cle", cellule);
      else {
        const etape = k === premiere && !enMarge ? ETAPE.exec(cellule) : null;  // « Étant donné que », compris par Robot Framework
        if (etape) ajouter(ligne, "c-cle", etape[0]);
        decouper(ligne, cellule.slice(etape ? etape[0].length : 0), VARIABLES_ET_GUILLEMETS, (t) => (t[0][0] === '"' ? "c-txt" : "c-var"));
      }
    }
    return ligne;
  });
}

// --- JSON -------------------------------------------------------------------------------
const JSON_MOTIF = /("(?:[^"\\]|\\.)*")(\s*:)?|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\b(?:true|false|null)\b/g;

function json(lignes) {
  return lignes.map((texte) => {
    const ligne = [];
    let fin = 0;
    for (const trouvaille of texte.matchAll(JSON_MOTIF)) {
      ajouter(ligne, "", texte.slice(fin, trouvaille.index));
      if (trouvaille[1]) {  // une clé si deux-points suivent, une valeur sinon
        ajouter(ligne, trouvaille[2] ? "c-cle" : "c-txt", trouvaille[1]);
        ajouter(ligne, "", trouvaille[2] || "");
      } else ajouter(ligne, "c-var", trouvaille[0]);
      fin = trouvaille.index + trouvaille[0].length;
    }
    ajouter(ligne, "", texte.slice(fin));
    return ligne;
  });
}

const LANGAGES = new Map([["python", python], ["robot", robot], ["gherkin", gherkin], ["json", json]]);

export function colorer(texte, langage) {
  // Sous Windows, les fichiers écrits par l'agent finissent leurs lignes par « retour chariot, saut de ligne » : le retour
  // chariot est mis de côté le temps du découpage, puis rendu à sa ligne.
  const lignes = texte.split("\n");
  const retours = lignes.map((ligne) => (ligne.endsWith("\r") ? "\r" : ""));
  const corps = lignes.map((ligne, k) => (retours[k] ? ligne.slice(0, -1) : ligne));
  const decoupe = LANGAGES.get(langage) || ((toutes) => toutes.map((ligne) => (ligne ? [["", ligne]] : [])));
  return decoupe(corps).map((ligne, k) => { ajouter(ligne, "", retours[k]); return ligne; });
}
