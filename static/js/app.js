/* AICIA — comportements génériques, déclenchés par des attributs data-*. Aucune dépendance (hors Bootstrap). */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var fr = function (n) { return String(Math.round(n * 100) / 100).replace(".", ","); };
  var num = function (v) { return parseFloat(String(v).replace(",", ".")); };

  /* R11 : toute suppression passe par une confirmation. <button data-confirm="Message" form="..."> */
  var confirmEl = $("#confirmModal");
  if (confirmEl) {
    var modal = new bootstrap.Modal(confirmEl), pending = null;
    document.addEventListener("click", function (e) {
      var t = e.target.closest("[data-confirm]");
      if (!t) return;
      e.preventDefault(); pending = t;
      $("#confirmMessage").textContent = t.dataset.confirm; modal.show();
    });
    $("#confirmOk").addEventListener("click", function () {
      modal.hide();
      var f = pending && (pending.form || pending.closest("form"));
      if (f) f.submit(); else if (pending && pending.href) location.href = pending.href;
    });
  }

  /* Filtre de tableau côté client : <input data-filter="#idTable"> ; <select data-filter-col="3" data-filter="#idTable"> */
  $$("[data-filter]").forEach(function (inp) {
    inp.addEventListener("input", function () {
      var table = $(inp.dataset.filter);
      var box = $$("[data-filter='" + inp.dataset.filter + "']");
      $$("tbody tr", table).forEach(function (tr) {
        var show = box.every(function (c) {
          var v = c.value.toLowerCase(); if (!v || v.indexOf("tous") === 0) return true;
          var cells = c.dataset.filterCol ? [tr.cells[c.dataset.filterCol]] : $$("td", tr);
          return cells.some(function (td) { return td && td.textContent.toLowerCase().indexOf(v) > -1; });
        });
        tr.hidden = !show;
      });
    });
  });

  /* Champ obligatoire (R7 motif de rejet, motif de recorrection) : <form data-require="#champ"> */
  $$("form[data-require]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      var c = $(f.dataset.require, f);
      if (!c.value.trim()) { e.preventDefault(); c.classList.add("is-invalid"); c.focus(); }
    });
  });

  /* R3 + R14 : note bornée [0, max] et totaux recalculés à chaque saisie. */
  var notes = $$(".note-input");
  if (notes.length) {
    var recalc = function () {
      var sum = 0, bad = false;
      notes.forEach(function (i) {
        var v = num(i.value), max = num(i.dataset.max);
        var ko = isNaN(v) || v < 0 || v > max;
        i.classList.toggle("is-invalid", ko); bad = bad || ko; sum += ko ? 0 : v;
      });
      $("#q-total").textContent = fr(sum);
      $("#copy-total").textContent = fr(num($("#copy-total").dataset.other) + sum);
      $$("[data-needs-valid]").forEach(function (b) { b.disabled = bad; });
    };
    notes.forEach(function (i) { i.addEventListener("input", recalc); });
  }

  /* F4 : contrôle des fichiers avant envoi (extension, taille, nombre). La vraie vérification reste côté serveur. */
  var dz = $("#dropzone");
  if (dz) {
    var input = $("#files"), allowed = dz.dataset.ext.split(","), maxMb = +dz.dataset.maxMb, maxN = +dz.dataset.maxFiles;
    var render = function (files) {
      var ok = 0, rows = Array.prototype.map.call(files, function (f, idx) {
        var ext = f.name.split(".").pop().toLowerCase(), msg = "Accepté", cls = "success";
        if (allowed.indexOf(ext) < 0) { msg = "Refusé : format non autorisé"; cls = "danger"; }
        else if (f.size > maxMb * 1048576) { msg = "Refusé : plus de " + maxMb + " Mo"; cls = "danger"; }
        else if (++ok > maxN) { msg = "Refusé : lot limité à " + maxN + " copies"; cls = "danger"; }
        return "<tr><td>" + f.name.replace(/[<>&]/g, "") + "</td><td>" + (f.size / 1048576).toFixed(1).replace(".", ",") + " Mo</td><td class='text-" + cls + "'>" + msg + "</td></tr>";
      });
      $("#file-rows").innerHTML = rows.join(""); $("#file-count").textContent = files.length;
      $("#file-list").hidden = !files.length;
      var btn = $("#btn-import"); btn.textContent = "Importer " + Math.min(ok, maxN) + " copie" + (ok > 1 ? "s" : ""); btn.disabled = !ok;
    };
    input.addEventListener("change", function () { render(input.files); });
    ["dragenter", "dragover"].forEach(function (ev) { dz.addEventListener(ev, function (e) { e.preventDefault(); dz.classList.add("over"); }); });
    ["dragleave", "drop"].forEach(function (ev) { dz.addEventListener(ev, function (e) { e.preventDefault(); dz.classList.remove("over"); }); });
    dz.addEventListener("drop", function (e) { input.files = e.dataTransfer.files; render(input.files); });
  }

  /* Liste déroulante de filtre : <select data-autosubmit> envoie son formulaire dès qu'on change (sans JS : bouton Filtrer) */
  $$("[data-autosubmit]").forEach(function (sel) { sel.addEventListener("change", function () { sel.form.submit(); }); });

  /* A6 : suivi d'avancement d'un lot — interroge l'URL JSON toutes les 2 s. */
  var lot = $("#lot-progress");
  if (lot) {
    var icons = { done: "✓", running: "…", waiting: "·" };
    var timer;
    var tick = function () {
      fetch(lot.dataset.url).then(function (r) { return r.json(); }).then(function (d) {
        $("#lot-bar").style.width = d.percent + "%"; $("#lot-pct").textContent = d.percent + " %";
        $("#lot-steps").innerHTML = d.steps.map(function (s) {
          return "<li class='d-flex justify-content-between py-1'><span>" + icons[s[1]] + " " + s[0] + "</span><span class='text-muted small'>" +
            { done: "Terminé", running: "En cours", waiting: "En attente" }[s[1]] + "</span></li>";
        }).join("");
        if (d.statut && d.statut !== "EN_COURS") {
          clearInterval(timer);
          if (d.erreurs) { $("#lot-note").hidden = false; $("#lot-note").className = "alert alert-danger small mt-3 mb-0"; $("#lot-note").textContent = d.erreurs + " copie(s) ou fichier(s) en erreur : voir la liste des copies, puis relancer la lecture si besoin."; }
        }
      }).catch(function () {});
    };
    tick(); timer = setInterval(tick, 2000);
  }
  /* Fichier choisi (PDF d'épreuve) : <input type="file" data-file-pick="#zoneMessage"> */
  $$("[data-file-pick]").forEach(function (inp) {
    inp.addEventListener("change", function () {
      var out = $(inp.dataset.filePick), f = inp.files[0];
      if (!f) { out.textContent = ""; return; }
      var ok = /\.pdf$/i.test(f.name) && f.size <= 20 * 1024 * 1024;
      out.textContent = ok ? f.name + " · " + fr(f.size / 1048576) + " Mo" : "Refusé : PDF de 20 Mo maximum";
      out.className = "small mt-2 " + (ok ? "text-success" : "text-danger");
      if (!ok) inp.value = "";
    });
  });

  /* Mot de passe temporaire : <button data-generate-password="#champ"> */
  $$("[data-generate-password]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789-_@#", a = new Uint32Array(16);
      crypto.getRandomValues(a);
      $(btn.dataset.generatePassword).value = Array.prototype.map.call(a, function (x) { return chars[x % chars.length]; }).join("");
    });
  });

  /* Rôle : <select data-role-toggle="#matricule"> ; matricule réservé aux étudiants, <div data-show-role="enseignant"> visible pour ce rôle */
  $$("[data-role-toggle]").forEach(function (sel) {
    var apply = function () {
      var mat = $(sel.dataset.roleToggle);
      mat.disabled = sel.value !== "etudiant";
      if (mat.disabled) { mat.value = ""; }
      $$("[data-show-role]").forEach(function (el) { el.hidden = el.dataset.showRole !== sel.value; });
    };
    sel.addEventListener("change", apply); apply();
  });
  /* Modale préremplie : <button data-bs-target="#m" data-fill='{"id":1,"libelle":"TP"}'> remplit les champs name="..." de #m */
  $$("[data-fill]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var data = JSON.parse(btn.dataset.fill), m = $(btn.dataset.bsTarget);
      $$("[name]", m).forEach(function (f) {
        if (!(f.name in data)) { return; }
        if (f.type === "checkbox") { f.checked = !!data[f.name]; } else { f.value = data[f.name]; }
      });
      var t = $("[data-modal-title]", m); if (t && data.titre) { t.textContent = data.titre; }
    });
  });
})();
