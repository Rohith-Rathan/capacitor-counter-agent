# PRD: Capacitor Quality Inspection Dashboard

**Version:** 1.0  
**Type:** Proof of Concept (POC)  
**Development Approach:** Spec-Driven Development (SDD)  
**Target Build Time:** 30 minutes

## 1. Product Overview

Build a simple web application for a capacitor manufacturing company to demonstrate AI-powered quality inspection using computer vision.

The application will have two independent inspection modules:

1. Capacitor Specification Detection.
2. Packing Box Quantity Detection.

For this POC, users will upload images manually instead of connecting industrial cameras. The application will analyse images, validate results against predefined requirements and display simulated conveyor belt commands.

The underlying inspection logic must be reusable when transitioning to live camera feeds and actual PLC integration.

## 2. Objectives

- Demonstrate capacitor specification verification.
- Demonstrate capacitor quantity verification inside packaging boxes.
- Display PASS, FAIL or UNCERTAIN inspection results.
- Generate PROCEED or STOP conveyor commands.
- Provide a simple interface to upload images and view results.
- Keep image input, inspection logic and motor-control output independently replaceable.

## 3. Application Modules

### Module 1: Detect Capacitor

**Purpose:** Verify whether an uploaded capacitor image belongs to the expected capacitor variety.

**Default configuration:**
- Expected capacitance: 2.25 MFD.
- Expected voltage: 440 VAC (informational, not a pass/fail criterion in this POC).

**Workflow:**
1. User uploads a capacitor image.
2. Backend processes the image.
3. Object detection identifies the capacitor.
4. OCR extracts printed specifications.
5. System compares detected MFD against expected MFD.
6. System generates an inspection result.
7. Dashboard displays the result and simulated conveyor command.

**Business Rules:**

| Condition | Inspection Result | Motor Command |
|---|---|---|
| 2.25 MFD recognized | PASS | PROCEED |
| 3 MFD recognized | FAIL | STOP |
| Other MFD recognized | FAIL | STOP |
| Specification unreadable or read with insufficient confidence | UNCERTAIN | STOP |
| Capacitor not detected | UNCERTAIN | STOP |
| Image invalid | Inspection Error | No command |

### Module 2: Detect Packing Box Count

**Purpose:** Verify whether the uploaded packaging image contains the required number of capacitors.

**Default configuration:**
- Required quantity: 50 capacitors.

**Workflow:**
1. User uploads a packing box image.
2. Backend processes the image.
3. Object detection / instance segmentation identifies individual capacitors.
4. System counts detected capacitors.
5. System compares the count against 50.
6. System generates an inspection result.
7. Dashboard displays the result and simulated conveyor command.

**Business Rules:**

| Condition | Inspection Result | Motor Command |
|---|---|---|
| Exactly 50 detected | PASS | PROCEED |
| Less than 50 | FAIL | STOP |
| More than 50 | FAIL | STOP |
| Count uncertain due to overlap, occlusion or low confidence | UNCERTAIN | STOP |
| Image invalid | Inspection Error | No command |

## 4. Dashboard Requirements

Build a single-page dashboard containing two independent inspection cards.

### Card 1: Capacitor Detection

Required elements:
- Module title and description.
- Image upload control.
- Uploaded image preview.
- Analyse Image button.
- Expected MFD display.
- Detected MFD result.
- Confidence.
- Inspection status badge.
- Failure reason.
- Conveyor command: PROCEED / STOP.

### Card 2: Packing Box Count

Required elements:
- Module title and description.
- Image upload control.
- Uploaded image preview.
- Analyse Image button.
- Required quantity display.
- Detected quantity.
- Confidence.
- Inspection status badge.
- Failure reason.
- Conveyor command: PROCEED / STOP.

### General UI Requirements

- Clean, professional industrial dashboard.
- Responsive layout.
- Clearly distinguish PASS, FAIL and UNCERTAIN.
- Show loading indicators during analysis.
- Show meaningful error messages.
- Allow users to upload another image and repeat inspection.
- Keep inspection results independent between the two cards.
- Include a visible POC / Simulation Mode indicator.
- Both cards live on one page; each shows its own image, status, confidence, explanation and simulated command.
- Shared UI components and infrastructure are reused across cards; the two inspection pipelines stay independent.

**Feature specifications** (per-module requirements, acceptance criteria, edge cases):
- [specs/001-capacitor-spec-detection](specs/001-capacitor-spec-detection/spec.md)
- [specs/002-box-quantity-detection](specs/002-box-quantity-detection/spec.md)

## 5. Technical Architecture

### Frontend
- React
- TypeScript
- Tailwind CSS

### Backend
- Python
- FastAPI

### Computer Vision
- OpenCV for image processing.
- YOLO for object detection.
- PaddleOCR for capacitor specification recognition.
- YOLO Instance Segmentation for packing box counting.

### Data Storage
- SQLite or in-memory storage for the POC.
- No authentication required.

### API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /api/inspection/capacitor | Inspect capacitor image |
| POST | /api/inspection/box-count | Inspect packing box image |
| GET | /api/inspection/history | Retrieve inspection history |

## 6. Inspection Response Contract

Both inspection APIs should return a consistent response structure.

Example:

{
  "inspection_id": "INS-001",
  "inspection_type": "capacitor",
  "status": "FAIL",
  "expected_value": "2.25 MFD",
  "detected_value": "3 MFD",
  "confidence": 0.96,
  "reason": "Incorrect capacitor specification",
  "motor_command": "STOP",
  "control_mode": "SIMULATED"
}

For uncertain results, the detected value or confidence may be null when unavailable.

## 7. Architecture and Future Production Compatibility

Maintain three independent layers:

**Input Adapter**
- POC: Manual image upload.
- Production: Live industrial camera feed.

**Inspection Engine**
- Image processing.
- Object detection.
- OCR.
- Instance segmentation.
- Business validation.
- PASS / FAIL / UNCERTAIN decision.

**Output Adapter**
- POC: Simulated conveyor command.
- Production: PLC communication through Modbus TCP / OPC UA or supported industrial protocol.

The inspection engine must not directly depend on image upload controls or PLC hardware.

No actual motor-control commands should be sent during the POC.

## 8. Non-Functional Requirements

- Validate uploaded image formats.
- Handle invalid and unreadable images gracefully.
- Do not classify uncertain results as PASS.
- Keep the two inspection workflows independent.
- Display processing errors without crashing the application.
- Do not claim successful motor operation based on a simulated command.
- Keep the architecture modular for production integration.

## 9. Acceptance Criteria

1. User can upload a capacitor image.
2. System can analyse the image and display the detected specification.
3. System correctly applies the configured 2.25 MFD validation rule.
4. User can upload a packing box image.
5. System can analyse the image and display the detected quantity.
6. System correctly applies the 50-unit validation rule.
7. Both modules display PASS, FAIL or UNCERTAIN.
8. Both modules display the corresponding simulated PROCEED or STOP command.
9. Failure and uncertainty reasons are displayed.
10. User can perform multiple inspections without refreshing the application.
11. Results from one module do not overwrite the other module's state.
12. No actual PLC or motor connection is required.

## 10. Explicitly Out of Scope

Do not implement these in the 30-minute POC:

- Industrial camera integration.
- Live video processing.
- PLC communication.
- Actual conveyor motor control.
- Authentication and user management.
- Role-based access.
- Advanced analytics and reporting.
- Cloud deployment.
- Production-grade hardware safety integration.

## 11. Implementation Priority

| Priority | Feature |
|---|---|
| P0 | Dashboard with two inspection cards |
| P0 | Image upload and preview |
| P0 | Capacitor inspection API |
| P0 | Box counting API |
| P0 | PASS / FAIL / UNCERTAIN logic |
| P0 | Simulated motor commands |
| P1 | Inspection history |
| P0 | Confidence display |
| P2 | Production camera and PLC integration |

**Delivery Definition:** A working local web application where users can upload capacitor and packaging images, trigger both inspection workflows, view inspection decisions and see simulated conveyor commands.

**Important implementation constraint:** Do not fabricate computer vision results. Use actual model inference where pretrained models are available. If suitable model weights or dependencies are unavailable, clearly identify the integration as pending rather than presenting hardcoded results as AI analysis.