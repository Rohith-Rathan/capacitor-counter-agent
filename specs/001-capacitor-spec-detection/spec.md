# Feature Specification: Capacitor Specification Detection

**Feature Branch**: `001-capacitor-spec-detection`

**Created**: 2026-12-22

**Status**: Draft

**Input**: User description: "Allow the user to upload a capacitor image, read the printed MFD specification, compare it with the expected specification (initially 2.25 MFD) and return PASS / FAIL / UNCERTAIN with a simulated PROCEED / STOP command." Shared dashboard requirements live in `prd.md` §4 and §7–8.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Verify a capacitor's MFD rating (Priority: P1)

An operator uploads a capacitor image in the Capacitor card. The system reads the printed MFD value, compares it with the expected value (2.25 MFD) and shows PASS, FAIL or UNCERTAIN with the detected value, confidence, explanation and simulated command.

**Why this priority**: This is the whole purpose of the card; without it nothing else has value.

**Independent Test**: Upload one image each of a 2.25 MFD capacitor, a different-MFD capacitor, and an image with no readable rating. Each yields PASS/PROCEED, FAIL/STOP and UNCERTAIN/STOP respectively.

**Acceptance Scenarios**:

1. **Given** an image whose printed rating is 2.25 MFD read with sufficient confidence, **When** the user runs the inspection, **Then** the result is PASS, the simulated command is PROCEED, and the detected value, confidence and explanation are shown.
2. **Given** an image whose printed rating is a different value (e.g. 3 MFD) read with sufficient confidence, **When** the user runs the inspection, **Then** the result is FAIL, the command is STOP, and the explanation names the detected and expected values.
3. **Given** an image where the rating is missing, unreadable, or read with insufficient confidence, **When** the user runs the inspection, **Then** the result is UNCERTAIN, the command is STOP, and the explanation states why no reliable reading was obtained.
4. **Given** an image in which no capacitor is found, **When** the user runs the inspection, **Then** the result is UNCERTAIN and the command is STOP.

---

### User Story 2 - Re-run inspections independently (Priority: P2)

The operator uploads another image to the same card and inspects again, without a page refresh and without affecting the Packing Box card.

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

- Rating printed in equivalent notation (e.g. "2.25 MFD", "2.25 µF", "2.25uF") is treated as the same value; tolerance markings (e.g. ±5%) and voltage markings (e.g. 440 VAC) do not affect the result.
- Several different ratings visible in one image (multiple capacitors or dual-rating labels) → UNCERTAIN, never PASS.
- Partially occluded, blurred, glare-affected, rotated or very low-resolution text → UNCERTAIN unless read with sufficient confidence.
- Close misreads (2.25 vs 2.5 vs 3) must not be resolved to PASS when confidence is insufficient.
- A valid image containing no capacitor → UNCERTAIN (not an error); only invalid/corrupt files are errors.
- Selecting a file but not running the inspection shows no result and no command.
- Double-clicking Analyse does not produce duplicate or conflicting results.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Users MUST be able to upload a capacitor image and see a preview before and after inspection.
- **FR-002**: The system MUST validate the file (supported image type, readable, within size limit) before analysis and reject invalid files with a clear message.
- **FR-003**: The system MUST locate the capacitor in the image and read its printed MFD specification from the image itself.
- **FR-004**: The system MUST compare the detected MFD with the expected MFD, which defaults to 2.25 MFD and is changeable by configuration without altering inspection logic.
- **FR-005**: The system MUST return **PASS** only when the detected MFD equals the expected MFD with confidence at or above the minimum threshold.
- **FR-006**: The system MUST return **FAIL** when a different MFD is detected with confidence at or above the minimum threshold.
- **FR-007**: The system MUST return **UNCERTAIN** when the capacitor is not found, the specification is missing or unreadable, readings conflict, or confidence is below the threshold.
- **FR-008**: The system MUST map PASS → simulated PROCEED, and FAIL or UNCERTAIN → simulated STOP. Comparison and command mapping MUST be deterministic rules, not model output.
- **FR-009**: Invalid or failed inspections MUST show an Inspection Error and issue no motor command.
- **FR-010**: The card MUST display the uploaded image, result status, expected MFD, detected MFD (or "not detected"), confidence (or "not available"), a plain-language explanation, and the simulated command.
- **FR-011**: Results MUST come from actual analysis of the uploaded image. If the required recognition capability is unavailable, the card MUST report the integration as pending rather than return placeholder or hardcoded results.
- **FR-012**: The card MUST be labelled POC / Simulation Mode and MUST NOT imply a real motor or conveyor action occurred.
- **FR-013**: The card MUST operate independently of the Packing Box card in state, errors and loading indication, and MUST show a loading indicator while analysing.
- **FR-014**: The inspection logic MUST NOT depend on the upload control or on how the command is delivered, so that live camera input and PLC output can replace them later.
- **FR-015**: The 440 VAC voltage rating is informational only and MUST NOT affect PASS/FAIL.

### Key Entities

- **Capacitor Inspection Request**: one image plus the expected MFD in force.
- **Capacitor Inspection Result**: status (PASS/FAIL/UNCERTAIN/Error), expected value, detected value (nullable), confidence (nullable), explanation, simulated command (none on error), control mode = SIMULATED. Shape follows the PRD §6 response contract.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A user can upload an image and see a result within 10 seconds on a typical demo machine.
- **SC-002**: On the project's sample set, every image with a clearly legible 2.25 MFD rating is PASS and every image with a clearly legible different rating is FAIL.
- **SC-003**: 0% of unreadable, missing-rating or no-capacitor sample images are reported as PASS.
- **SC-004**: Every non-PASS outcome shows an explanation a non-technical operator can act on.
- **SC-005**: 100% of invalid-file uploads produce an error message and no PROCEED/STOP command, with the page remaining usable.

## Assumptions

- Expected MFD is 2.25 and is defined in one configurable place.
- The minimum confidence threshold is configurable; its initial value is set during planning by calibrating against sample images.
- MFD and µF are equivalent units; only the capacitance value is validated.
- Supported formats (e.g. JPEG, PNG) and the size limit are chosen in planning.
- Images are single still frames; one capacitor per image is the expected case.
- No authentication, camera, PLC or real motor control is in scope (PRD §10).
- Inspection history (PRD P1) is not part of this specification.
- **POC waiver (decided by the user, 2026-12-22)**: no capacitor-detector model weights exist and the user chose not to block on them. Until such weights are supplied, the system reads text from the whole frame instead of first locating the capacitor (FR-003's locating step is not performed), and every result is explicitly marked "capacitor presence not verified". Locating the capacitor first becomes the default again once detector weights are available.
- Reference print layout (user sample, AMCAP 2.25 MFD capacitor): rating `2.25 MFD` with `+/- 5%` below it, `440 VAC`, plus unrelated numbers (`IS: 2993`, `50 Hz`, `-25/85/21`, a `01.2027` date, a long reference number). Only the number next to the capacitance unit is the rating.
