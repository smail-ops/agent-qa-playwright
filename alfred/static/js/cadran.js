// Le cadran au centre de la page : les phases de l'agent, le compteur d'actions, la couleur d'état.

import { $, etat, MOTS } from "./outils.js";

// --- Le cadran ----------------------------------------------------------------------
export const Cadran = {
  point(r, angle) { const a = angle * Math.PI / 180; return [200 + r * Math.cos(a), 200 + r * Math.sin(a)]; },
  arc(r, de, a, horaire = true) {
    const [x0, y0] = this.point(r, horaire ? de : a);
    const [x1, y1] = this.point(r, horaire ? a : de);
    const grand = Math.abs(a - de) > 180 ? 1 : 0;
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${grand} ${horaire ? 1 : 0} ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  },
  construire(max) {
    const ns = "http://www.w3.org/2000/svg";
    const cases = $("cases");
    cases.replaceChildren();
    const pas = 360 / max;
    for (let i = 0; i < max; i++) {
      const chemin = document.createElementNS(ns, "path");
      chemin.setAttribute("d", this.arc(182, -90 + i * pas + 1.4, -90 + (i + 1) * pas - 1.4));
      chemin.setAttribute("class", "case");
      chemin.style.setProperty("--i", i);
      cases.appendChild(chemin);
    }
    // Les trois temps de chaque tour de l'agent. Le texte du bas suit l'arc à l'envers pour rester lisible.
    const phases = [["observe", "Observer", -84, 24, true], ["think", "Réfléchir", 36, 144, false], ["act", "Agir", 156, 264, true]];
    const groupe = $("phases");
    groupe.replaceChildren();
    for (const [cle, nom, de, a, horaire] of phases) {
      const trait = document.createElementNS(ns, "path");
      trait.setAttribute("d", this.arc(150, de, a));
      trait.setAttribute("class", "phase");
      trait.dataset.phase = cle;
      const guide = document.createElementNS(ns, "path");
      guide.setAttribute("id", "guide-" + cle);
      guide.setAttribute("d", this.arc(horaire ? 132 : 141, de, a, horaire));
      guide.setAttribute("fill", "none");
      const texte = document.createElementNS(ns, "text");
      texte.setAttribute("class", "phase-nom");
      texte.dataset.phase = cle;
      const surChemin = document.createElementNS(ns, "textPath");
      surChemin.setAttribute("href", "#guide-" + cle);
      surChemin.setAttribute("startOffset", "50%");
      surChemin.setAttribute("text-anchor", "middle");
      surChemin.textContent = nom;
      texte.appendChild(surChemin);
      groupe.append(guide, trait, texte);
    }
    this.compteur(0);
  },
  allumer() {
    const cadran = $("cadran");
    cadran.classList.add("allumage");
    setTimeout(() => cadran.classList.remove("allumage"), 1900);
  },
  vider() { for (const c of $("cases").children) c.setAttribute("class", "case"); },
  marquer(numero, type) {
    const c = $("cases").children[numero - 1];
    if (c) c.setAttribute("class", "case " + type);
  },
  courant(numero) {
    for (const c of $("cases").querySelectorAll(".courant")) c.classList.remove("courant");
    const c = $("cases").children[numero - 1];
    if (c && c.getAttribute("class") === "case") c.classList.add("courant");
  },
  compteur(n) { $("cadran-compteur").textContent = `${n} / ${etat.maxEtapes}`; },
};

export function changerEtat(nom) {
  document.body.dataset.etat = nom;
  $("cadran-mot").textContent = (MOTS[nom] || nom).toLocaleUpperCase("fr-FR");
  $("cadran").setAttribute("aria-label", `Alfred : ${(MOTS[nom] || nom).toLowerCase()}`);
}
