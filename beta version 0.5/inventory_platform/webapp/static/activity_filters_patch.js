(function () {
  "use strict";

  function qs(id) {
    return document.getElementById(id);
  }

  function safeStr(x) {
    if (x === null || x === undefined) return "";
    const s = String(x).trim();
    if (!s) return "";
    const low = s.toLowerCase();
    if (low === "nan" || low === "none" || low === "(none)") return "";
    return s;
  }

  function optionNone() {
    const o = document.createElement("option");
    o.value = "";
    o.textContent = "(none)";
    return o;
  }

  function setOptions(sel, values, selectedValue) {
    const keep = safeStr(selectedValue);
    sel.innerHTML = "";
    sel.appendChild(optionNone());
    (values || []).forEach((v) => {
      v = safeStr(v);
      if (!v) return;
      const o = document.createElement("option");
      o.value = v;
      o.textContent = v;
      if (v === keep) o.selected = true;
      sel.appendChild(o);
    });
  }

  async function fetchJSON(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) {
      const t = await r.text().catch(() => "");
      throw new Error(`HTTP ${r.status}: ${t || url}`);
    }
    return await r.json();
  }

  function stateFromUI(els) {
    return {
      dataset: safeStr(els.selDataset.value),
      sector: safeStr(els.selSector.value),
      fuel: safeStr(els.selFuel.value),
      fuel_subtypes: safeStr(els.selFuelSubtypes.value),
      c1: safeStr(els.selC1.value),
      c2: safeStr(els.selC2.value),
      data_sources: safeStr(els.selDataSources.value),
    };
  }

  function resetDownstream(els, fromKey) {
    if (fromKey === "dataset") {
      els.selSector.value = "";
      els.selFuel.value = "";
      els.selFuelSubtypes.value = "";
      els.selC1.value = "";
      els.selC2.value = "";
      els.selDataSources.value = "";
      return;
    }
    if (fromKey === "sector") {
      els.selFuel.value = "";
      els.selFuelSubtypes.value = "";
      els.selC1.value = "";
      els.selC2.value = "";
      els.selDataSources.value = "";
      return;
    }
    if (fromKey === "fuel") {
      els.selFuelSubtypes.value = "";
      els.selC1.value = "";
      els.selC2.value = "";
      els.selDataSources.value = "";
      return;
    }
    if (fromKey === "fuel_subtypes") {
      els.selC1.value = "";
      els.selC2.value = "";
      els.selDataSources.value = "";
      return;
    }
    if (fromKey === "c1") {
      els.selC2.value = "";
      els.selDataSources.value = "";
      return;
    }
    if (fromKey === "c2") {
      els.selDataSources.value = "";
      return;
    }
  }

  function dispatchState(state) {
    window.__activity_filters_state__ = { ...state };
    window.dispatchEvent(new CustomEvent("activityFiltersChanged", { detail: { ...state } }));
  }

  async function refreshHierarchy(els, resetFrom) {
    resetDownstream(els, resetFrom);

    const st = stateFromUI(els);
    const params = new URLSearchParams({
      dataset: st.dataset,
      sector: st.sector,
      fuel: st.fuel,
      fuel_subtypes: st.fuel_subtypes,
      c1: st.c1,
      c2: st.c2,
      data_sources: st.data_sources,
    });

    const data = await fetchJSON(`/api/hierarchy?${params.toString()}`);

    const sectors = data.sector || data.main_sector || [];
    const fuels = data.fuel || data.subsector || [];
    const fuelSubs = data.fuel_subtypes || [];
    const c1s = data.c1 || [];
    const c2s = data.c2 || [];
    const dataSources = data.data_sources || data.data_source || [];

    setOptions(els.selSector, sectors, els.selSector.value);
    setOptions(els.selFuel, fuels, els.selFuel.value);
    setOptions(els.selFuelSubtypes, fuelSubs, els.selFuelSubtypes.value);
    setOptions(els.selC1, c1s, els.selC1.value);
    setOptions(els.selC2, c2s, els.selC2.value);
    setOptions(els.selDataSources, dataSources, els.selDataSources.value);

    dispatchState(stateFromUI(els));
  }

  async function init() {
    const els = {
      selSector: qs("selSector"),
      selFuel: qs("selFuel"),
      selFuelSubtypes: qs("selFuelSubtypes"),
      selC1: qs("selC1"),
      selC2: qs("selC2"),
      selDataSources: qs("selDataSources"),
      selDataset: qs("selDataset"),
      hintMapping: qs("hintMapping"),
    };

    const required = Object.values(els).filter(Boolean);
    if (!els.selSector || !els.selFuel || !els.selFuelSubtypes || !els.selC1 || !els.selC2 || !els.selDataSources || !els.selDataset) {
      return;
    }

    let meta;
    try {
      meta = await fetchJSON("/api/meta");
    } catch (e) {
      meta = { datasets: ["IEA", "USGS", "WSA", "GFED", "OTHER"] };
    }

    setOptions(els.selDataset, meta.datasets || [], els.selDataset.value || (meta.datasets && meta.datasets[0]) || "");

    await refreshHierarchy(els, null);

    els.selDataset.addEventListener("change", () => refreshHierarchy(els, "dataset"));
    els.selSector.addEventListener("change", () => refreshHierarchy(els, "sector"));
    els.selFuel.addEventListener("change", () => refreshHierarchy(els, "fuel"));
    els.selFuelSubtypes.addEventListener("change", () => refreshHierarchy(els, "fuel_subtypes"));
    els.selC1.addEventListener("change", () => refreshHierarchy(els, "c1"));
    els.selC2.addEventListener("change", () => refreshHierarchy(els, "c2"));
    els.selDataSources.addEventListener("change", () => refreshHierarchy(els, "data_sources"));

    if (els.hintMapping) {
      els.hintMapping.innerHTML = 'All dropdowns are derived from <b>EF_mapping.xlsx</b>.';
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    init().catch(() => {});
  });
})();