/* Patch ONLY the left "Activity Path Filters" panel.
   - Remove: COUNTRY, COUNTRY ID, UNIT / DATA SOURCE
   - Keep & rename to: Sector, Fuel, Fuel-subtypes, C1, C2, Data sources
   - Keep Dataset dropdown (existing)
   - Cascade by calling /api/hierarchy with: dataset, sector, fuel, fuel_subtypes, c1, c2, data_sources
   - Does NOT touch Emission Factors / Emission Calculation.
*/
(function () {
  "use strict";

  function normText(s) { return String(s || "").trim().toLowerCase(); }
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.from((root || document).querySelectorAll(sel)); }

  function findActivityPanel() {
    const heads = $all("h1,h2,h3,h4,div,span").filter(el => normText(el.textContent) === "activity path filters");
    if (!heads.length) return null;
    let el = heads[0];
    for (let i = 0; i < 10 && el; i++) {
      if (el.classList && (el.classList.contains("card") || el.classList.contains("panel") || el.tagName === "SECTION")) return el;
      el = el.parentElement;
    }
    return heads[0].closest("section") || heads[0].parentElement;
  }

  function getLabelRows(panel) {
    const targets = new Set([
      "main sector","subsector","country","country id","c1 (source)","c2 (source)","unit / data source","dataset"
    ]);
    const labels = $all("label,.label,.fieldLabel,.controlLabel,h5,h6,div,span", panel)
      .filter(el => targets.has(normText(el.textContent)));

    const rows = [];
    labels.forEach(lab => {
      let wrap = lab.closest(".field,.formRow,.row,.control,.group,div") || lab.parentElement;
      let ctl = $("select,input", wrap);
      if (!ctl) {
        let n = lab.nextElementSibling;
        for (let k = 0; k < 8 && n; k++) {
          const cand = $("select,input", n) || (n.tagName === "SELECT" || n.tagName === "INPUT" ? n : null);
          if (cand) { ctl = cand; break; }
          n = n.nextElementSibling;
        }
      }
      if (ctl) rows.push({ labelEl: lab, wrapEl: wrap, controlEl: ctl });
    });
    return rows;
  }

  function setOptions(sel, items, keep) {
    const cur = keep ? sel.value : "";
    sel.innerHTML = "";
    const o0 = document.createElement("option");
    o0.value = "";
    o0.textContent = "(none)";
    sel.appendChild(o0);
    (items || []).forEach(v => {
      const o = document.createElement("option");
      o.value = v;
      o.textContent = v;
      sel.appendChild(o);
    });
    if (keep && cur && (items || []).includes(cur)) sel.value = cur; else sel.value = "";
  }

  async function fetchHierarchy(state) {
    const qs = new URLSearchParams();
    if (state.dataset) qs.set("dataset", state.dataset);
    if (state.sector) qs.set("sector", state.sector);
    if (state.fuel) qs.set("fuel", state.fuel);
    if (state.fuel_subtypes) qs.set("fuel_subtypes", state.fuel_subtypes);
    if (state.c1) qs.set("c1", state.c1);
    if (state.c2) qs.set("c2", state.c2);
    if (state.data_sources) qs.set("data_sources", state.data_sources);
    const r = await fetch("/api/hierarchy?" + qs.toString(), { cache: "no-store" });
    if (!r.ok) throw new Error("Hierarchy HTTP " + r.status);
    return await r.json();
  }

  function patch() {
    const panel = findActivityPanel();
    if (!panel) return;

    const rows = getLabelRows(panel);
    const by = {};
    rows.forEach(r => by[normText(r.labelEl.textContent)] = r);

    const rSector = by["main sector"];
    const rFuel = by["subsector"];
    const rCountry = by["country"];
    const rCountryId = by["country id"];
    const rC1 = by["c1 (source)"];
    const rC2 = by["c2 (source)"];
    const rUnit = by["unit / data source"];
    const rDataset = by["dataset"];

    // Use existing controls; do not change layout system
    if (!rSector || !rFuel || !rC1 || !rC2 || !rDataset) return;

    // Re-purpose Country -> Fuel-subtypes (select)
    // Re-purpose Country ID -> Data sources (select)
    if (rCountry) { rCountry.labelEl.textContent = "FUEL-SUBTYPES"; rCountry.wrapEl.style.display = ""; }
    if (rCountryId) { rCountryId.labelEl.textContent = "DATA SOURCES"; rCountryId.wrapEl.style.display = ""; }
    // Hide Unit/Data source field entirely
    if (rUnit) rUnit.wrapEl.style.display = "none";

    // Rename labels
    rSector.labelEl.textContent = "SECTOR";
    rFuel.labelEl.textContent = "FUEL";
    rC1.labelEl.textContent = "C1";
    rC2.labelEl.textContent = "C2";
    // Dataset keep as-is (do not rename)

    const selSector = rSector.controlEl;
    const selFuel = rFuel.controlEl;
    const selFuelSub = rCountry ? rCountry.controlEl : null;
    const selC1 = rC1.controlEl;
    const selC2 = rC2.controlEl;
    const selDataSrc = rCountryId ? rCountryId.controlEl : null;
    const selDataset = rDataset.controlEl;

    // We require selects for fuel_subtypes and data_sources; if any is input, we still accept but cascade will be partial
    function readState() {
      return {
        dataset: selDataset.value || "",
        sector: selSector.value || "",
        fuel: selFuel.value || "",
        fuel_subtypes: selFuelSub && selFuelSub.tagName === "SELECT" ? (selFuelSub.value || "") : "",
        c1: selC1.value || "",
        c2: selC2.value || "",
        data_sources: selDataSrc && selDataSrc.tagName === "SELECT" ? (selDataSrc.value || "") : ""
      };
    }

    async function refresh(keepSelected) {
      const st = readState();
      const h = await fetchHierarchy(st);

      // fill options progressively
      setOptions(selSector, h.sector || [], keepSelected);
      setOptions(selFuel, h.fuel || [], keepSelected);

      if (selFuelSub && selFuelSub.tagName === "SELECT") setOptions(selFuelSub, h.fuel_subtypes || [], keepSelected);
      setOptions(selC1, h.c1 || [], keepSelected);
      setOptions(selC2, h.c2 || [], keepSelected);
      if (selDataSrc && selDataSrc.tagName === "SELECT") setOptions(selDataSrc, h.data_sources || [], keepSelected);
    }

    function clearDownstream(from) {
      // downstream reset to avoid inconsistent states
      if (from === "sector") {
        selFuel.value = ""; if (selFuelSub && selFuelSub.tagName==="SELECT") selFuelSub.value = "";
        selC1.value = ""; selC2.value = ""; if (selDataSrc && selDataSrc.tagName==="SELECT") selDataSrc.value = "";
      } else if (from === "fuel") {
        if (selFuelSub && selFuelSub.tagName==="SELECT") selFuelSub.value = "";
        selC1.value = ""; selC2.value = ""; if (selDataSrc && selDataSrc.tagName==="SELECT") selDataSrc.value = "";
      } else if (from === "fuel_subtypes") {
        selC1.value = ""; selC2.value = ""; if (selDataSrc && selDataSrc.tagName==="SELECT") selDataSrc.value = "";
      } else if (from === "c1") {
        selC2.value = ""; if (selDataSrc && selDataSrc.tagName==="SELECT") selDataSrc.value = "";
      } else if (from === "c2") {
        if (selDataSrc && selDataSrc.tagName==="SELECT") selDataSrc.value = "";
      }
    }

    // bind
    selDataset.addEventListener("change", () => refresh(false).catch(()=>{}));
    selSector.addEventListener("change", () => { clearDownstream("sector"); refresh(false).catch(()=>{}); });
    selFuel.addEventListener("change", () => { clearDownstream("fuel"); refresh(false).catch(()=>{}); });
    if (selFuelSub && selFuelSub.tagName === "SELECT") {
      selFuelSub.addEventListener("change", () => { clearDownstream("fuel_subtypes"); refresh(false).catch(()=>{}); });
    }
    selC1.addEventListener("change", () => { clearDownstream("c1"); refresh(false).catch(()=>{}); });
    selC2.addEventListener("change", () => { clearDownstream("c2"); refresh(false).catch(()=>{}); });
    if (selDataSrc && selDataSrc.tagName === "SELECT") {
      selDataSrc.addEventListener("change", () => refresh(false).catch(()=>{}));
    }

    // initial load
    refresh(false).catch(()=>{});
  }

  document.addEventListener("DOMContentLoaded", patch);
})();
