// La fenêtre du smoke test.

import { $, api, element, etat, memoire } from "./outils.js";
import { Adresses } from "./adresses.js";
import { annoncer, Parole } from "./voix.js";

// --- Smoke test d'un site : vérification rapide, rapport pour un PO ----------------------
export const Smoke = {
  id: null, minuterie: null,
  fenetre() { return $("fenetre-smoke"); },
  ouvrir() {
    if (!$("smoke-url").value) $("smoke-url").value = memoire.lire("smoke-url") || (etat.selection && etat.selection.url) || "";
    this.majModele();
    this.fenetre().showModal();
    if (!this.id) $("smoke-url").focus();
  },
  majModele() {
    const infos = etat.statut ? etat.statut.providers.claude : null;
    if (this.id) return;
    if (!infos || !infos.ready) this.message(infos ? infos.hint : "", "alerte");
    else this.message(`Moteur : Claude, modèle ${infos.model} (modifiable dans « Moteur de l'agent »).`);
  },
  message(texte, ton = "") { $("smoke-message").dataset.ton = ton; $("smoke-message").textContent = texte; },
  occuper(oui) {
    for (const id of ["smoke-url", "smoke-max", "smoke-squash", "smoke-identifiant", "smoke-mot-de-passe", "smoke-fenetre", "smoke-lancer"]) $(id).disabled = oui;
    $("smoke-lancer").hidden = oui;
    $("smoke-arreter").hidden = !oui;
    $("bouton-smoke").textContent = oui ? "Smoke test en cours…" : "Smoke test d'un site";
  },
  async lancer() {
    const url = $("smoke-url").value.trim();
    if (!/^https?:\/\/\S+/.test(url)) return this.message("L'adresse à tester doit commencer par http:// ou https://.", "alerte");
    memoire.ecrire("smoke-url", url);
    const corps = {
      url, max_pages: Number($("smoke-max").value) || 25, squash_projet: $("smoke-squash").value.trim(),
      identifiant: $("smoke-identifiant").value.trim(), mot_de_passe: $("smoke-mot-de-passe").value,
      fenetre: $("smoke-fenetre").checked,
    };
    try {
      const job = await api("/api/smoke", { method: "POST", corps });
      Adresses.retenir(url);
      $("smoke-mot-de-passe").value = "";
      this.suivre(job);
      Parole.dire("Je lance le smoke test.");
    } catch (erreur) { this.message(erreur.message, "alerte"); }
  },
  suivre(job) {
    this.id = job.id;
    this.occuper(true);
    $("smoke-resultat").hidden = true;
    $("smoke-suivi").hidden = false;
    this.message("");
    this.afficher(job);
    clearInterval(this.minuterie);
    this.minuterie = setInterval(() => this.actualiser(), 1500);
  },
  async actualiser() {
    if (!this.id) return;
    try { this.afficher(await api(`/api/smoke/${this.id}`)); }
    catch (erreur) { this.message(erreur.message, "alerte"); }
  },
  afficher(job) {
    const pourcent = Math.min(100, Math.round(100 * job.pages_verifiees / job.max_pages));
    $("smoke-jauge").style.width = `${job.statut === "termine" ? 100 : pourcent}%`;
    const anomalies = job.anomalies ? `, ${job.anomalies} anomalie${job.anomalies > 1 ? "s" : ""}` : "";
    $("smoke-avancement").textContent = `${job.pages_verifiees} page${job.pages_verifiees > 1 ? "s" : ""} vérifiée${job.pages_verifiees > 1 ? "s" : ""} sur ${job.max_pages} au maximum${anomalies} · ${job.duree_s} s`;
    $("smoke-journal").textContent = (job.journal || []).join("\n");
    $("smoke-journal").scrollTop = $("smoke-journal").scrollHeight;
    if (job.statut === "en_cours") return;
    clearInterval(this.minuterie);
    this.id = null;
    this.occuper(false);
    if (job.statut !== "termine") {
      this.message(job.erreur || "Test interrompu.", "alerte");
      return;
    }
    $("smoke-resultat").hidden = false;
    $("smoke-verdict").dataset.verdict = job.verdict;
    $("smoke-verdict").textContent = `${job.verdict} : ${job.phrase}`;
    $("smoke-synthese").textContent = job.synthese || "";
    const liens = $("smoke-liens");
    liens.replaceChildren();
    const lien = (texte, href, telecharger) => {
      const a = element("a", "bouton-fichier", texte);
      a.href = href;
      if (telecharger) a.download = ""; else { a.target = "_blank"; a.rel = "noopener"; }
      liens.append(a);
    };
    if (job.fichiers.rapport) lien("Ouvrir le rapport", job.fichiers.rapport, false);
    if (job.fichiers.squash) lien("Télécharger l'import Squash TM", job.fichiers.squash, true);
    Parole.dire(`Smoke test terminé. Verdict : ${job.verdict}.`, { important: true });
    annoncer(`Smoke test de ${job.url} : ${job.verdict}, ${job.phrase}.`, { parler: false });
  },
  async arreter() {
    if (!this.id) return;
    try { await api(`/api/smoke/${this.id}/stop`, { method: "POST", corps: {} }); this.message("Arrêt demandé : Alfred termine la vérification en cours."); }
    catch (erreur) { this.message(erreur.message, "alerte"); }
  },
};
