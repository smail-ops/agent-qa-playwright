// La fenêtre du test de tension.

import { $, api, element, memoire } from "./outils.js";
import { Adresses } from "./adresses.js";
import { annoncer, Parole } from "./voix.js";

// --- Test de tension : montée par paliers jusqu'à 100 utilisateurs simultanés ----------------
export const Tension = {
  id: null, minuterie: null,
  ETATS: { fluide: "Fluide", ralenti: "Ralentit", degrade: "Dégradé", rupture: "Rupture" },
  CHAMPS: ["url", "utilisateurs", "duree", "autorise", "pages", "identifiant", "mot-de-passe", "lancer", "demo"],
  fenetre() { return $("fenetre-tension"); },
  ouvrir() {
    if (!$("tension-url").value) $("tension-url").value = memoire.lire("tension-url") || "http://localhost:8000";
    this.majAutorisation();
    this.fenetre().showModal();
    if (!this.id) $("tension-url").focus();
  },
  local(adresse) {
    try {
      const hote = new URL(adresse).hostname;
      return hote === "localhost" || hote.endsWith(".localhost") || /^127\./.test(hote) || hote === "[::1]";
    } catch { return true; }  // adresse en cours de frappe : rien à demander encore
  },
  majAutorisation() {
    const cacher = this.local($("tension-url").value.trim());
    $("tension-bloc-autorisation").hidden = $("tension-note-autorisation").hidden = cacher;
  },
  message(texte, ton = "") { $("tension-message").dataset.ton = ton; $("tension-message").textContent = texte; },
  occuper(oui) {
    for (const nom of this.CHAMPS) $(`tension-${nom}`).disabled = oui;
    $("tension-lancer").hidden = $("tension-demo").hidden = oui;
    $("tension-arreter").hidden = !oui;
    $("bouton-tension").textContent = oui ? "Test de tension en cours…" : "Test de tension";
  },
  async lancer(demo = false) {
    const url = demo ? "demo" : $("tension-url").value.trim();
    if (!demo) {
      if (!/^https?:\/\/\S+/.test(url)) return this.message("L'adresse à tester doit commencer par http:// ou https://.", "alerte");
      if (!this.local(url) && $("tension-autorise").value.trim().length < 5) {
        this.message("Indiquez qui a autorisé ce test.", "alerte");
        return $("tension-autorise").focus();
      }
      memoire.ecrire("tension-url", url);
    }
    const corps = { url, utilisateurs: Number($("tension-utilisateurs").value), duree: Number($("tension-duree").value) };
    if (!demo) Object.assign(corps, {
      autorise_par: $("tension-autorise").value.trim(), pages: $("tension-pages").value,
      identifiant: $("tension-identifiant").value.trim(), mot_de_passe: $("tension-mot-de-passe").value,
    });
    try {
      const job = await api("/api/tension", { method: "POST", corps });
      if (!demo) Adresses.retenir(url);
      $("tension-mot-de-passe").value = "";
      this.suivre(job);
      Parole.dire("Je lance le test de tension.");
    } catch (erreur) { this.message(erreur.message, "alerte"); }
  },
  suivre(job) {
    this.id = job.id;
    this.occuper(true);
    $("tension-resultat").hidden = true;
    $("tension-suivi").hidden = false;
    this.message("");
    this.afficher(job);
    clearInterval(this.minuterie);
    this.minuterie = setInterval(() => this.actualiser(), 1000);
  },
  async actualiser() {
    if (!this.id) return;
    try { this.afficher(await api(`/api/tension/${this.id}`)); }
    catch (erreur) { this.message(erreur.message, "alerte"); }
  },
  delai(ms) {
    if (ms === null || ms === undefined) return "";
    return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1).replace(".", ",")} s`;
  },
  ligne(utilisateurs, etat, texte, mesures) {
    const tr = element("tr");
    tr.dataset.etat = etat;
    const echecs = mesures && mesures.demandes ? `${(100 * mesures.taux_erreur).toFixed(1).replace(".0", "").replace(".", ",")} %` : "";
    for (const valeur of [utilisateurs, texte, mesures ? this.delai(mesures.p95_ms) : "", echecs]) tr.append(element("td", "", String(valeur)));
    return tr;
  },
  afficher(job) {
    const fini = job.statut !== "en_cours";
    $("tension-jauge").style.width = `${fini ? 100 : Math.min(98, Math.round(100 * job.duree_s / job.duree_prevue_s))}%`;
    const nombre = `${job.demandes} page${job.demandes > 1 ? "s" : ""} demandée${job.demandes > 1 ? "s" : ""} · ${job.duree_s} s`;
    $("tension-avancement").textContent = fini ? nombre
      : job.phase === "reperage" ? "Repérage des pages, avec un seul visiteur…"
      : job.phase === "fin" ? `J'attends les dernières réponses… ${nombre}`
      : `${job.actifs} utilisateur${job.actifs > 1 ? "s" : ""} en même temps · ${nombre}`;
    const corps = $("tension-paliers");
    corps.replaceChildren();
    job.paliers_prevus.forEach((utilisateurs, i) => {
      const palier = job.paliers[i];
      if (palier) corps.append(this.ligne(utilisateurs, palier.etat, this.ETATS[palier.etat], palier));
      else if (!fini && i === job.paliers.length && job.phase === "montee") corps.append(this.ligne(utilisateurs, "direct", "En cours", job.en_direct));
      else corps.append(this.ligne(utilisateurs, "attente", fini || job.phase === "fin" ? "Non joué" : "À venir", null));
    });
    if (!fini) return;
    clearInterval(this.minuterie);
    this.id = null;
    this.occuper(false);
    if (job.statut !== "termine") {
      $("tension-suivi").hidden = true;
      this.message(job.erreur || "Test interrompu.", "alerte");
      return;
    }
    this.message("");
    $("tension-resultat").hidden = false;
    $("tension-verdict").dataset.verdict = job.verdict;
    $("tension-verdict").textContent = `${job.verdict} : ${job.phrase}`;
    $("tension-synthese").textContent = job.synthese;
    const lien = element("a", "bouton-fichier", "Ouvrir le rapport");
    lien.href = job.fichiers.rapport;
    lien.target = "_blank";
    lien.rel = "noopener";
    $("tension-liens").replaceChildren(lien);
    Parole.dire(`Test de tension terminé. Verdict : ${job.verdict}.`, { important: true });
    annoncer(`Test de tension${job.url === "demo" ? " de la démo" : ` de ${job.url}`} : ${job.verdict}, ${job.phrase}.`, { parler: false });
  },
  async arreter() {
    if (!this.id) return;
    try { await api(`/api/tension/${this.id}/stop`, { method: "POST", corps: {} }); this.message("Arrêt demandé : j'écris le rapport des paliers déjà mesurés."); }
    catch (erreur) { this.message(erreur.message, "alerte"); }
  },
};
