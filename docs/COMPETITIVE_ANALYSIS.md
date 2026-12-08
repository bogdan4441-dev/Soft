# Competitive analysis (2026-12-08)

Sources read for this page (only what the pages state; nothing was assumed beyond them):
- GDTF Builder help — https://gdtf-share.com/help/users/gdtf_builder/
- grandMA3 manual, fixture types — https://help.malighting.com/grandMA3/2.3/HTML/fixture_types.html
- GDTF workflow overview — https://gdtf-share.com/landing/news/a_GDTF_workflow.php

| Capability | GDTF Builder (online) | grandMA3 fixture builder | B·LumaForge 0.1.0 Alpha |
|---|---|---|---|
| Create a fixture from scratch | yes (account needed, stored in GDTF Share) | yes, on the console | yes: editor + creation from a document |
| Geometry, wheels, prisms, macros, mode dependencies | yes (dedicated pages) | partly (parameters/attributes) | **no** — channels/modes/ranges only (PLANNED) |
| Create from a manufacturer manual | no | no | **yes, heuristic + optional AI (EXPERIMENTAL)**: PDF, CSV/TSV/TXT, XLSX, DOCX |
| Per-fact provenance / evidence (page, method) | no | no | yes (`provenance.evidence`) |
| Offline, local data, no account | no (online, account) | console only | yes (SQLite, local) |
| Firmware versions per fixture, A↔B compare | no | no | yes |
| Revision history / diff / lifecycle (DRAFT→VALIDATED, never self-certified) | no | no | yes |
| Library discovery (GDTF Share, local folders) | n/a | MA/GDTF Share download | yes (GDTF Share live not verified) |
| Export to console formats | GDTF | MA3 native | GDTF; MA3/Avolites/ChamSys **PLANNED** (need real sample files) |

## Positioning
The product is not a replacement for GDTF Builder's geometry/wheel editing. Its value is the step **before** it:
turning an unstructured manual into a validated, evidence-backed channel/mode description, then editing, versioning and exporting it.

## Consequences for the architecture
1. Keep the manual-ingestion pipeline (extract → human review → create) as the core differentiator; every extracted fact carries evidence.
2. Never present heuristic/AI output as verified: LOW-confidence candidates are unchecked by default.
3. Geometry/wheels/prisms: out of scope for 0.1.x; import of existing GDTF files is the route for those (PLANNED).
4. Console exports are gated on real sample files from the user.
