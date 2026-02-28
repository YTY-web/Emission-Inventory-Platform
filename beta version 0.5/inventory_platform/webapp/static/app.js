// app.js

(function () {
  "use strict";

  function qs(id) {
    return document.getElementById(id);
  }

  // Function to safely format the values from UI selections
  function safeStr(x) {
    if (x === null || x === undefined) return "";
    const s = String(x).trim();
    if (!s) return "";
    const low = s.toLowerCase();
    if (low === "nan" || low === "none" || low === "(none)") return "";
    return s;
  }

  async function fetchJSON(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) {
      const t = await r.text().catch(() => "");
      throw new Error(`HTTP ${r.status}: ${t || url}`);
    }
    return await r.json();
  }

  // Function to update the EF data based on selected filter criteria
  async function refreshEFData(state) {
    const params = new URLSearchParams({
      dataset: state.dataset,
      sector: state.sector,
      fuel: state.fuel,
      fuel_subtypes: state.fuel_subtypes,
      c1: state.c1,
      c2: state.c2,
      data_sources: state.data_sources,
    });

    // Fetch the data for EF rows based on filters
    const data = await fetchJSON(`/api/scenario?${params.toString()}`);
    renderEFRows(data.rows || []);
  }

  // Render EF data rows based on the fetched data
  function renderEFRows(rows) {
    const tableBody = qs('efTable').querySelector('tbody');
    tableBody.innerHTML = '';
    if (!rows.length) {
      const tr = document.createElement('tr');
      tr.innerHTML = `<td colspan="4" class="tiny">No EF data available.</td>`;
      tableBody.appendChild(tr);
      return;
    }

    rows.forEach(row => {
      const tr = document.createElement('tr');
      tr.innerHTML = `
        <td>${row.sheet || 'N/A'}</td>
        <td>${row.tech || 'N/A'}</td>
        <td>${row.ef || 'N/A'}</td>
        <td>${row.unit || 'N/A'}</td>
      `;
      tableBody.appendChild(tr);
    });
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
    };

    // Initialize the state object
    let state = {
      dataset: '',
      sector: '',
      fuel: '',
      fuel_subtypes: '',
      c1: '',
      c2: '',
      data_sources: ''
    };

    // Set the initial state based on user selection
    async function setInitialState() {
      const meta = await fetchJSON("/api/meta");
      const datasets = meta.datasets || [];
      const firstDataset = datasets[0] || '';
      els.selDataset.value = firstDataset;
      state.dataset = firstDataset;

      // Initialize the UI based on the filters
      await refreshEFData(state);
    }

    // Event listeners for UI changes (filter changes)
    els.selDataset.addEventListener('change', async () => {
      state.dataset = els.selDataset.value;
      await refreshEFData(state);
    });

    els.selSector.addEventListener('change', async () => {
      state.sector = els.selSector.value;
      await refreshEFData(state);
    });

    els.selFuel.addEventListener('change', async () => {
      state.fuel = els.selFuel.value;
      await refreshEFData(state);
    });

    els.selFuelSubtypes.addEventListener('change', async () => {
      state.fuel_subtypes = els.selFuelSubtypes.value;
      await refreshEFData(state);
    });

    els.selC1.addEventListener('change', async () => {
      state.c1 = els.selC1.value;
      await refreshEFData(state);
    });

    els.selC2.addEventListener('change', async () => {
      state.c2 = els.selC2.value;
      await refreshEFData(state);
    });

    els.selDataSources.addEventListener('change', async () => {
      state.data_sources = els.selDataSources.value;
      await refreshEFData(state);
    });

    // Fetch the initial state
    await setInitialState();
  }

  // Wait for DOM content to load and then initialize
  document.addEventListener("DOMContentLoaded", () => {
    init().catch((error) => {
      console.error("Initialization failed:", error);
    });
  });

})();