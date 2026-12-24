// La fenêtre de l'audit.

import { $, api, element, etat, memoire } from "./outils.js";
import { Adresses } from "./adresses.js";
import { annoncer, Parole } from "./voix.js";

// --- Audit d'un site : performance, API, accessibilité, pannes, aspect, et comparaison ------
export const Audit = {
  id: null, minuterie: null,
  CHAMPS: ["url", "max", "reference", "pages", "identifiant", "mot-de-passe", "lancer"],
  fenetre() { return $("fenetre-audit"); },
  async ouvrir() {
    if (!$("audit-url").value) $("audit-url").value = memoire.lire("audit-url") || (etat.selection && etat.selection.url) || "";
    this.fenetre().showModal();
    if (this.id) return;
    $("audit-url").focus();
    this.chargerReferences();
  },
  async chargerReferences() {
    const liste = $("audit-reference"), choix = liste.value;
    try {
      const { audits } = await api("/api/audits");
      const options = [new Option("Dernier audit de ce site", ""), new Option("Ne pas comparer", "aucune")];
      for (const a of audits) {
        const date = new Date(a.date).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
        options.push(new Option(`${date}, ${a.url.replace(/^https?:\/\//, "").replace(/\/$/, "")}`, a.id));
      }
      liste.replaceChildren(...options);
      liste.value = options.some((o) => o.value === choix) ? choix : "";
    } catch { /* la liste reste sur « dernier audit » */ }
  },
  message(texte, ton = "") { $("audit-message").dataset.ton = ton; $("audit-message").textContent = texte; },
  occuper(oui) {
    for (const nom of this.CHAMPS) $(`audit-${nom}`).disabled = oui;
    for (const c of document.querySelectorAll("input[name='audit-controle']")) c.disabled = oui;
    $("audit-lancer").hidden = oui;
    $("audit-arreter").hidden = !oui;
    $("bouton-audit").textContent = oui ? "Audit en cours…" : "Audit d'un site";
  },
  async lancer() {
    const url = $("audit-url").value.trim();
    if (!/^https?:\/\/\S+/.test(url)) return this.message("L'adresse à tester doit commencer par http:// ou https://.", "alerte");
    const controles = Array.from(document.querySelectorAll("input[name='audit-controle']:checked"), (c) => c.value);
    if (!controles.length) return this.message("Cochez au moins un contrôle.", "alerte");
    memoire.ecrire("audit-url", url);
    const corps = { url, controles, max_pages: Number($("audit-max").value), reference: $("audit-reference").value,
                    pages: $("audit-pages").value, identifiant: $("audit-identifiant").value.trim(), mot_de_passe: $("audit-mot-de-passe").value };
    try {
      const job = await api("/api/audit", { method: "POST", corps });
      Adresses.retenir(url);
      $("audit-mot-de-passe").value = "";
      this.suivre(job);
      Parole.dire("Je lance l'audit du site.");
    } catch (erreur) { this.message(erreur.message, "alerte"); }
  },
  suivre(job) {
    this.id = job.id;
    this.occuper(true);
    $("audit-resultat").hidden = true;
    $("audit-suivi").hidden = false;
    this.message("");
    this.afficher(job);
    clearInterval(this.minuterie);
    this.minuterie = setInterval(() => this.actualiser(), 1500);
  },
  async actualiser() {
    if (!this.id) return;
    try { this.afficher(await api(`/api/audit/${this.id}`)); }
    catch (erreur) { this.message(erreur.message, "alerte"); }
  },
  afficher(job) {
    const fini = job.statut !== "en_cours";
    $("audit-jauge").style.width = `${fini ? 100 : job.total ? Math.min(98, Math.round(100 * job.fait / job.total)) : 2}%`;
    const duree = job.duree_s >= 60 ? `${Math.floor(job.duree_s / 60)} min ${String(job.duree_s % 60).padStart(2, "0")} s` : `${job.duree_s} s`;
    $("audit-avancement").textContent = fini ? `Audit terminé en ${duree}.` : `${job.etape} · ${duree}`;
    $("audit-pages-faites").textContent = job.pages.map((p) => `${p.page} : ${p.problemes} problème${p.problemes > 1 ? "s" : ""}`).join(" · ");
    if (!fini) return;
    clearInterval(this.minuterie);
    this.id = null;
    this.occuper(false);
    if (job.statut !== "termine") {
      $("audit-suivi").hidden = true;
      this.message(job.erreur || "Audit interrompu.", "alerte");
      return;
    }
    this.message("");
    $("audit-resultat").hidden = false;
    $("audit-verdict").dataset.verdict = job.verdict;
    $("audit-verdict").textContent = `${job.verdict} : ${job.phrase}`;
    $("audit-synthese").textContent = job.synthese;
    $("audit-bulletin").replaceChildren(...job.bulletin.map((b) => {
      const tr = element("tr");
      tr.dataset.note = b.note;
      tr.append(element("td", "", b.libelle), element("td", "", b.note), element("td", "", b.phrase));
      return tr;
    }));
    const lien = element("a", "bouton-fichier", "Ouvrir le rapport");
    lien.href = job.fichiers.rapport;
    lien.target = "_blank";
    lien.rel = "noopener";
    $("audit-liens").replaceChildren(lien);
    this.chargerReferences();
    Parole.dire(`Audit terminé. Verdict : ${job.verdict}.${job.tendance ? ` Par rapport au précédent : ${job.tendance.toLowerCase()}.` : ""}`, { important: true });
    annoncer(`Audit de ${job.url} : ${job.verdict}, ${job.phrase}.`, { parler: false });
  },
  async arreter() {
    if (!this.id) return;
    try { await api(`/api/audit/${this.id}/stop`, { method: "POST", corps: {} }); this.message("Arrêt demandé : Alfred termine la mesure en cours."); }
    catch (erreur) { this.message(erreur.message, "alerte"); }
  },
};
