# Emission Horizon Platform

## Overview

**Emission Horizon Platform** is a research-oriented emissions inventory system that connects **activity pathway structure** with **emission factor (EF) records** to support transparent, modular emission calculation workflows. The platform is designed to help users navigate standardized activity pathways via cascading filters, load pollutant-specific EF workbooks in a consistent way, select EF rows (by technology and other attributes when available), define activity inputs, and compute emissions using structured allocation across technologies. This project is still being actively developed, and some parts—especially **custom activity recognition**—are still being worked on and may not yet cover all edge cases.

---

## What This System Is

Emission Horizon is not a single-purpose calculator; it is a framework built around three connected layers. The **activity structure layer** is driven by a standardized mapping file (currently based on `EF_mapping.xlsx`) that defines a consistent pathway hierarchy—Dataset, Sector, Fuel, Fuel Subtypes, C1, C2, and technology codes where available—and this mapping drives the UI cascading filters so each selection constrains the next dropdown. The **emission factor layer** is based on pollutant-specific Excel workbooks (for example `EF_record_{Pollutant}_vXX.xlsx`), and the system scans the EF directory to discover which pollutants are available, supports generic extraction for common EF layouts, and applies pollutant-aware handling for structured families such as **PAHs** and **PM** where sub-components may be required. The **calculation layer** follows the model *Emission = Activity × EF* and supports composing calculation items by combining a chosen pathway (filters plus an activity row), a set of selected EF rows, and an allocation scheme that distributes activity shares across technologies, then deriving totals by summing technology contributions within each item and aggregating across items.

---

## Current Capabilities

At the current stage, the platform supports a complete minimal workflow loop—**Filter → Load EF → Select EF → Define Activity → Calculate**—and the supporting features are already functional. The UI provides cascading pathway filters driven directly by the mapping file, the backend discovers available pollutants by scanning EF workbooks, and the scenario loader can return EF rows under the active pathway filters when EF sheets expose compatible fields. For pollutant families that require sub-selection, the platform supports sub-pollutant selection such as PAHs species selection and PM subtype selection. Within the EF table, users can select rows and keep those selections stable while navigating within the same scenario view. On the activity side, the platform provides an activity inputs table that can be seeded from the current filters, extended with manually added custom rows, and controlled by selecting which row is active for calculation. On the calculation side, users can add EF rows into calculation blocks, allocate activity shares across technologies with real-time updates, see per-technology contributions and per-item subtotals update immediately, and maintain a running grand total across all calculation items.

---

## Work in Progress

The platform is still evolving and should be treated as a living system under active iteration rather than a finalized product. **Custom activity recognition is still being worked on**: the system can already accept manual activity rows and use them in calculation, but broader recognition, alignment, and validation across arbitrary custom activity structures is still under development. Other areas that may be refined over time include more robust cross-dataset alignment behavior, wider schema tolerance for diverse EF table layouts, and richer workflows for scenario comparison and scaling, with ongoing improvements expected as the system expands in coverage and stability.

---

## Data & Structural Assumptions

Emission Horizon assumes that mapping tables define valid pathway structure, EF workbooks define pollutant-specific technology factors with units, and the UI behaves as a structured selector rather than an unconstrained free-form editor. Where fields are missing or inconsistent across EF sheets, the platform applies best-effort extraction and prioritizes traceability and safe fallbacks, leaving room for iterative cleanup and standardization as the underlying datasets and EF tables are improved.

---

## Conceptual Project Layout

The system is organized around a small set of core components. `app.py` implements the backend server and API endpoints for meta discovery, hierarchy generation, sub-pollutant discovery, and scenario loading. The web UI lives under `inventory_platform/webapp/`, with `inventory_platform/webapp/static_min/` serving as the static frontend output directory. The pathway hierarchy is driven by `sources_mapping/EF_mapping.xlsx`, emission factor workbooks are stored under `EF/`, and runtime caches are stored under `.cache/` to stabilize EF parsing and metadata reuse.

---

## License



Contributing
We welcome contributions to the Emission Horizon Platform. If you’d like to contribute, please follow these steps:

Fork the repository.
Create a new branch for your changes.
Make your changes and ensure they follow the coding standards.
Submit a pull request with a clear description of the changes you made.
Please make sure to include tests for new features and maintain the existing code style.

License
This project is licensed under the MIT License. See the LICENSE file for details.

Contact
For questions or support, please reach out to your_email@example.com.
MIT License.