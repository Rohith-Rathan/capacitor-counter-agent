# Feature Specification: Packing Box Quantity Detection

**Feature Branch**: `002-box-quantity-detection`

**Created**: 2026-12-22

**Status**: Draft

**Input**: User description: "Allow the user to upload a packing box image, detect and count capacitor bodies (not their wires), compare the count with the expected quantity (initially 50) and return PASS / FAIL / UNCERTAIN with a simulated PROCEED / STOP command." Shared dashboard requirements live in `prd.md` §4 and §7–8.

> **Revision 2026-12-23 (cell-check plan).** The detection model changed from "count capacitors" to a per-cell OpenCV check of the
> 5 x 10 grid (142 x 284 mm box, 28.4 mm cells, 28 mm capacitors); YOLO is parked and unused. Where this note and the text below
> disagree, this note wins. PASS requires **all 50 cells OK**; any missing, misaligned or mis-sized cell is FAIL. Per cell, in order:
> **Missing** = no circle or radius < 9.9 mm (< 50% of expected area); **Misaligned** = centre shift > 8.4 mm (30% of 28 mm);
> **Size anomaly** = diameter outside 25.2-30.8 mm (28 mm +-10%); else **OK**. Image-quality, resolution and box-visibility problems
> stay UNCERTAIN. A cell within a review margin of a limit (shift 1.9 mm, diameter 1.0 mm, provisional) or overlapping a
> neighbouring circle is **Review**: with no clear failure the box is UNCERTAIN (STOP), never PASS. Limits live in `backend/config/box_count.thresholds.json` (`cell` group); the contract is in `contracts/`.
>
> **2026-12-23 (measurement).** Per-cell circles are refined to the sub-pixel rim and the grid origin/pitch refit from them (Hough alone failed clean boxes at some image scales; evidence and live-video design in `specs/003-live-conveyor-inspection/spec.md`). Tolerances above are unchanged.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Verify the quantity in a packing box (Priority: P1)

An operator uploads a packing box image in the Packing Box card. The system counts the capacitor bodies, compares the count with the required quantity (50) and shows PASS, FAIL or UNCERTAIN with the detected count, confidence, explanation and simulated command.

**Why this priority**: This is the whole purpose of the card.

**Independent Test**: Upload one image each of a box with exactly 50 capacitors, a box with fewer or more, and a box where capacitors overlap or are hidden. Each yields PASS/PROCEED, FAIL/STOP and UNCERTAIN/STOP respectively.

**Acceptance Scenarios**:

1. **Given** a box image in which exactly 50 capacitor bodies are counted reliably, **When** the user runs the inspection, **Then** the result is PASS, the simulated command is PROCEED, and the detected count, confidence and explanation are shown.
2. **Given** a box image in which a reliable count is below 50 (e.g. 48), **When** the user runs the inspection, **Then** the result is FAIL, the command is STOP, and the explanation states the shortfall.
3. **Given** a reliable count above 50 (e.g. 52), **When** the user runs the inspection, **Then** the result is FAIL, the command is STOP, and the explanation states the excess.
4. **Given** overlapping, stacked or occluded capacitors that prevent a reliable count, **When** the user runs the inspection, **Then** the result is UNCERTAIN, the command is STOP, and the explanation states that the count could not be established reliably.

---

### User Story 2 - Re-run inspections independently (Priority: P2)

The operator uploads another box image to the same card and inspects again, without a page refresh and without affecting the Capacitor card.

**Why this priority**: Required for repeated demonstration use; depends on Story 1.

**Independent Test**: Run an inspection, upload a second image, run again; the card shows only the second image and result. The other card's state is unchanged throughout.

**Acceptance Scenarios**:

1. **Given** a completed inspection, **When** the user selects a new image, **Then** the previous result is cleared and the new preview is shown until re-inspected.
2. **Given** the other card holds a result, **When** this card is inspected or fails, **Then** the other card's image and result are unchanged.

---

### User Story 3 - Handle invalid input and failures clearly (Priority: P2)

The operator uploads a non-image, corrupt, or oversized file, or the analysis fails. The card shows a clear error and issues no command.

**Why this priority**: Prevents misleading outcomes and crashes.

**Independent Test**: Upload a text file renamed `.jpg`, an unsupported format, and an oversized file; each shows an "Inspection Error" message and no PROCEED/STOP command.

**Acceptance Scenarios**:

1. **Given** an invalid, corrupt or unsupported file, **When** the user submits it, **Then** the card shows an Inspection Error with a meaningful message and no motor command.
2. **Given** the analysis service is unavailable or fails mid-run, **When** the user runs the inspection, **Then** the card shows an error, the page stays usable, and the user can retry.

---

### Edge Cases

- Only capacitor bodies are counted; wires/leads must never add to or change the count.
- Capacitors partly hidden, stacked, tilted or touching so individual bodies cannot be separated → UNCERTAIN, even if the apparent count is 50.
- Empty box clearly visible → reliable count of 0 → FAIL. An image where no box or capacitors can be recognised and no reliable count is possible → UNCERTAIN.
- Foreign objects (packaging material, dividers, labels, other component types) are not counted.
- Poor lighting, blur, glare, or capacitors cut off at the image edge that reduce count reliability → UNCERTAIN.
- Selecting a file but not running the inspection shows no result and no command.
- Double-clicking Analyse does not produce duplicate or conflicting results.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Users MUST be able to upload a packing box image and see a preview before and after inspection.
- **FR-002**: The system MUST validate the file (supported image type, readable, within size limit) before analysis and reject invalid files with a clear message.
- **FR-003**: The system MUST identify individual capacitor bodies in the image and count them, excluding wires/leads and non-capacitor objects.
- **FR-004**: The system MUST compare the count with the expected quantity, which defaults to 50 and is changeable by configuration without altering inspection logic.
- **FR-005**: The system MUST return **PASS** only when the count is exactly the expected quantity and the count is reliable.
- **FR-006**: The system MUST return **FAIL** when a reliable count is above or below the expected quantity.
- **FR-007**: The system MUST return **UNCERTAIN** when overlap, occlusion, image quality or low detection confidence prevent a reliable count. An uncertain count MUST NOT be reported as PASS.
- **FR-008**: The system MUST map PASS → simulated PROCEED, and FAIL or UNCERTAIN → simulated STOP. Comparison and command mapping MUST be deterministic rules, not model output.
- **FR-009**: Invalid or failed inspections MUST show an Inspection Error and issue no motor command.
- **FR-010**: The card MUST display the uploaded image, result status, expected quantity, detected count (or "not available"), confidence (or "not available"), a plain-language explanation, and the simulated command.
- **FR-011**: Results MUST come from actual analysis of the uploaded image. If the required recognition capability is unavailable, the card MUST report the integration as pending rather than return placeholder or hardcoded results.
- **FR-012**: The card MUST be labelled POC / Simulation Mode and MUST NOT imply a real motor or conveyor action occurred.
- **FR-013**: The card MUST operate independently of the Capacitor card in state, errors and loading indication, and MUST show a loading indicator while analysing.
- **FR-014**: The inspection logic MUST NOT depend on the upload control or on how the command is delivered, so that live camera input and PLC output can replace them later.

### Key Entities

- **Box Inspection Request**: one image plus the expected quantity in force.
- **Box Inspection Result**: status (PASS/FAIL/UNCERTAIN/Error), expected quantity, detected count (nullable), confidence (nullable), explanation, simulated command (none on error), control mode = SIMULATED. Shape follows the PRD §6 response contract.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user can upload an image and see a result within 15 seconds on a typical demo machine.
- **SC-002**: On the project's sample set, every clearly visible box with exactly 50 separable capacitors is PASS and every clearly visible box with a different count is FAIL.
- **SC-003**: 0% of overlapping/occluded sample images with an unreliable count are reported as PASS.
- **SC-004**: Every non-PASS outcome shows an explanation a non-technical operator can act on.
- **SC-005**: 100% of invalid-file uploads produce an error message and no PROCEED/STOP command, with the page remaining usable.

## Assumptions

- Expected quantity is 50 and is defined in one configurable place.
- Reliability of a count is judged from detection confidence and overlap/occlusion indicators; the exact thresholds are configurable and set during planning by calibrating against sample images.
- One box per image, photographed from above or at an angle that exposes the capacitor bodies; multi-layer boxes are not supported — hidden lower layers are treated as unreliable → UNCERTAIN.
- Supported formats (e.g. JPEG, PNG) and the size limit are chosen in planning.
- No authentication, camera, PLC or real motor control is in scope (PRD §10).
- Inspection history (PRD P1) is not part of this specification.
