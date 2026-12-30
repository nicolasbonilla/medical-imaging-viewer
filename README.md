<h1 align="center">
  <br>
  MSTool-AI
  <br>
</h1>

<h3 align="center">
  A Cloud-Native Platform for Multiple Sclerosis MRI Analysis,<br>
  Longitudinal Disease Tracking, and AI-Assisted Clinical Reporting
</h3>

<p align="center">
  <a href="https://app.mstool-ai.com"><strong>Live Application</strong></a> &nbsp;&bull;&nbsp;
  <a href="https://mstool-ai-qms.web.app"><strong>QMS Platform</strong></a> &nbsp;&bull;&nbsp;
  <a href="docs/Technical_Documentation_MS_Brain_MRI_Viewer.md"><strong>Technical Documentation</strong></a> &nbsp;&bull;&nbsp;
  <a href="docs/MS_Brain_MRI_Viewer_Technical_Documentation.pdf"><strong>PDF Report</strong></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-research_prototype,_not_CE--marked-orange?style=flat-square" alt="Research prototype, not CE-marked">
  <img src="https://img.shields.io/badge/QMS-AI_Powered-teal?style=flat-square" alt="QMS">
  <img src="https://img.shields.io/badge/React-18.3-61DAFB?logo=react" alt="React">
  <img src="https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi" alt="FastAPI">
  <img src="https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript" alt="TypeScript">
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python" alt="Python">
  <img src="https://img.shields.io/badge/NiiVue-0.67-blueviolet" alt="NiiVue">
  <img src="https://img.shields.io/badge/Cloud_Run-deployed-4285F4?logo=googlecloud" alt="Cloud Run">
  <img src="https://img.shields.io/badge/WebAuthn-passkeys-orange" alt="WebAuthn">
  <img src="https://img.shields.io/badge/DICOMweb-PACS-red" alt="DICOMweb">
  <img src="https://img.shields.io/badge/HL7_FHIR-R4-dc3545" alt="FHIR">
  <img src="https://img.shields.io/badge/DICOM--SEG-export-purple" alt="DICOM-SEG">
  <img src="https://img.shields.io/badge/CI%2FCD-GitHub_Actions-2088FF?logo=githubactions" alt="CI/CD">
</p>

---

## Abstract

**MSTool-AI** is a full-stack cloud-native web application engineered for the visualization, interactive segmentation, quantitative analysis, and longitudinal tracking of brain magnetic resonance imaging (MRI) data in the clinical context of **Multiple Sclerosis (MS)**. The platform integrates real-time 2D and 3D neuroimaging visualization with automated lesion detection, region-specific classification conforming to the **MAGNIMS 2024 consensus guidelines** (Barkhof et al., 2025), IoU-based longitudinal disease progression tracking, normative brain volumetry with z-score percentile computation, and AI-assisted report drafts via the **Claude API** — measurements only are sent to the AI service, no names, dates of birth, record numbers or free text (CAPA-014).

The system implements a decoupled client-server architecture with a **React/TypeScript** single-page application deployed on Firebase Hosting and a **FastAPI/Python** backend deployed on Google Cloud Run with auto-scaling. State management employs the Zustand library following a single-source-of-truth pattern. Hospital integration is achieved through **DICOMweb** (QIDO-RS/WADO-RS) for PACS connectivity, **DICOM-SEG** for standardized segmentation export, and **HL7 FHIR R4** for EHR interoperability. The codebase comprises approximately **84,000 lines** of production code across **224+ files**, with CI/CD automation (GitHub Actions), 35+ automated tests, clinical measurement tools (ruler, angle, ROI), WebAuthn/Passkeys biometric authentication, edge-based neural network inference via ONNX Runtime Web, and Model Context Protocol (MCP) server integration for Claude-native tool use.

**Live application**: [app.mstool-ai.com](https://app.mstool-ai.com) | **QMS Platform**: [mstool-ai-qms.web.app](https://mstool-ai-qms.web.app)

---

## Table of Contents

1. [Clinical Motivation](#1-clinical-motivation)
2. [Quality Management System (QMS)](#2-quality-management-system-qms)
3. [System Architecture](#3-system-architecture)
4. [Core Features](#4-core-features)
5. [Mathematical Foundations](#5-mathematical-foundations)
6. [Technology Stack](#6-technology-stack)
7. [Getting Started](#7-getting-started)
8. [Deployment](#8-deployment)
9. [Project Structure](#9-project-structure)
10. [Security & Compliance](#10-security--compliance)
11. [Performance](#11-performance)
12. [References](#12-references)
13. [License](#13-license)

---

## 1. Clinical Motivation

Multiple Sclerosis is a chronic inflammatory demyelinating disease of the central nervous system affecting approximately 2.8 million people worldwide (MS International Federation, 2023). MRI serves as the primary paraclinical tool for MS diagnosis, monitoring, and treatment response evaluation. The revised **McDonald 2024 criteria** (Montalban et al., 2025) place increased emphasis on quantitative MRI biomarkers including:

- **Dissemination in Space (DIS)**: Lesion presence across distinct CNS anatomical regions
- **Lesion burden quantification**: Total and regional T2/FLAIR hyperintensity volume
- **Longitudinal progression**: New, enlarging, or resolving lesions across serial examinations
- **Brain atrophy metrics**: Volumetric deviation from age-matched normative distributions

MSTool-AI addresses the gap between research-grade neuroimaging tools (FSL, FreeSurfer, ITK-SNAP) and the clinical workflow by providing a **browser-based, zero-installation platform** that integrates visualization, segmentation, quantitative analysis, and AI-assisted reporting in a single application accessible from any device.

---

## 2. Quality Management System (QMS)

MSTool-AI is a **research prototype**: it is not CE-marked and is not a medical device placed on the market. Its software is developed under the IEC 62304 lifecycle with the **software safety class C** (the highest *software* safety class: a software failure could contribute to death or serious injury) — a classification of the software process, not a device class or a certification. In preparation for a possible future CE marking under the EU Medical Devices Regulation (2017/745), this project is monitored by a dedicated **AI-powered Quality Management System**.

### MSTool-AI-QMS

> **Live Platform**: [mstool-ai-qms.web.app](https://mstool-ai-qms.web.app)
> **Repository**: [github.com/nicolasbonilla/mstool-ai-qms](https://github.com/nicolasbonilla/mstool-ai-qms)

MSTool-AI-QMS is a **separate companion application** that continuously monitors this repository via GitHub API and automates regulatory compliance using large language models (Claude Sonnet 4, Anthropic) and agentic AI workflows. It does **not** modify the medical device code — it is a read-only observer that analyzes, scores, and reports.

#### Why a Dedicated QMS?

Commercial QMS solutions (Ketryx ~$50K/yr, Greenlight Guru ~$30K/yr, MasterControl ~$100K+/yr) provide workflow management but lack deep code-level intelligence. MSTool-AI-QMS takes a fundamentally different approach: it **reads the actual source code, test files, and documentation** to compute compliance metrics and uses **LLM reasoning** for intelligent analysis.

#### What It Does

| Capability | Description | AI Role |
|-----------|-------------|---------|
| **Compliance Dashboard** | Real-time scoring across IEC 62304, ISO 13485, IEC 81001-5-1, and CE Mark | Weighted scoring algorithm |
| **Audit Simulator** | 20 IEC 62304 clauses checked against real repository evidence | AI generates remediation plans |
| **Traceability Graph** | Interactive visualization: 106 REQs → Architecture → 30 Code modules → 10 Test files → 86 Risk Controls | AI-assisted orphan detection |
| **Form Manager** | 11 regulatory templates (TPL-01 to TPL-11) with 178 fields, e-signatures, PDF export | AI auto-fills forms from code analysis |
| **SOUP Monitor** | Dependency parsing + NVD CVE scanning + IEC 62304 safety classification | AI risk assessment per dependency |
| **AI Assistant** | Floating chat panel — CAPA generation (5 Whys), code review, risk detection, compliance Q&A | Claude Sonnet 4 (Anthropic) |

#### Regulatory Standards Enforced

| Standard | Scope | QMS Coverage |
|----------|-------|-------------|
| **IEC 62304:2006+A1:2015** | Medical device software lifecycle | 20 clauses checked automatically |
| **ISO 13485:2016** | Quality management systems | Forms, audit trail, document control |
| **ISO 14971:2019** | Risk management | Traceability graph, risk verification (TPL-04) |
| **IEC 81001-5-1:2021** | Health software cybersecurity | SOUP monitoring, auth coverage analysis |
| **ISO/IEC 27001:2022** | Information security management | ISMS-001 control mapping (42 controls, 95% alignment) |
| **EU MDR 2017/745** | Medical device regulation | Compliance scoring, incident reporting (TPL-08) |
| **EU AI Act 2024/1689** | AI governance | AI documentation, transparency tracking |

#### QMS self-assessment scores of April 2026 (not a conformity assessment; no CE marking exists)

These scores were given in April 2026 by the project's own automatic checker, which reads the documentation. They are not an
audit, no notified body has seen them, and they have not been recomputed since; the full application review of December 2026
([CAPA-017](docs/iec62304/records/capa/CAPA-017_Full_Application_Review_2026-12-15.md)) found and corrected defects that they
do not reflect.

| Standard | Score of the automatic checker, April 2026 |
|----------|-------|
| IEC 62304 | 97.1% |
| ISO 13485 | 96.3% |
| Cybersecurity | 93.9% |
| Readiness for the CE process (self-assessed) | 96.6% |

#### QMS Architecture

The QMS is deployed as a fully independent cloud application:

- **Frontend**: React + TypeScript on Firebase Hosting ([mstool-ai-qms.web.app](https://mstool-ai-qms.web.app))
- **Backend**: FastAPI on Cloud Run (14 route modules (60+ endpoints))
- **Database**: Cloud Firestore (forms, audit trail, user profiles)
- **Auth**: Firebase Authentication with role-based access (Admin, QMS Manager, Developer, QA, Clinical Advisor, Viewer)
- **AI**: Claude Sonnet 4 (Anthropic) for intelligent compliance analysis
- **Data Source**: This repository via GitHub API (read-only)

#### AI Capabilities in Detail

The QMS uses **agentic AI at Level 3 (Assistive)** — the AI generates complete outputs that are presented to humans for review:

| Agent | Input | Output |
|-------|-------|--------|
| **CAPA Generator** | Problem description + affected module | Root cause analysis (5 Whys), risk assessment, corrective/preventive actions |
| **Code Reviewer** | Source file path | TPL-03 Code Review Checklist with pass/fail per criterion, issues with line numbers |
| **Risk Detector** | Recent commits (automatic) | Risk severity per change, affected Class C modules, recommended actions |
| **Audit Analyzer** | Audit results | Prioritized remediation plan with effort estimates and deadlines |
| **Form Auto-Fill** | Template ID | Pre-populated fields from real repository data with confidence scores |
| **Compliance Chat** | Natural language question | IEC 62304/ISO 13485/EU MDR guidance with clause references |

#### Regulatory Documentation in This Repository

This repository contains 33+ regulatory documents under `docs/`:

```
docs/
├── iec62304/                          # IEC 62304 lifecycle documents
│   ├── 00_IEC_62304_Master_Compliance_Document.md
│   ├── 01_Software_Development_Plan.md
│   ├── 02_Software_Requirements_Specification.md  (106 requirements)
│   ├── 03_Risk_Management_File.md                 (36+ hazards)
│   ├── 04_Software_Architecture_Design.md
│   ├── 05_Traceability_Matrix.md
│   ├── 06_Detailed_Design_Specification.md
│   ├── 07_Configuration_Management_Plan.md
│   ├── 08_Problem_Resolution_Procedure.md
│   ├── 09_SOUP_Bill_of_Materials.md
│   ├── 10_Verification_Validation_Plan.md
│   ├── 11_Maintenance_Plan.md
│   ├── 12_Cybersecurity_Assessment.md
│   ├── 13_Release_Procedure.md
│   └── 14_Segregation_Analysis.md
├── qms/                               # ISO 13485 quality management + ISO 27001 ISMS
│   ├── QM-001_Quality_Manual.md
│   ├── ISMS-001_Information_Security_Management.md  (ISO 27001 Annex A mapping)
│   ├── QP-001_Document_Control.md
│   ├── QP-003_Management_Review.md
│   ├── QP-004_Internal_Audit.md
│   ├── QP-005_Supplier_Evaluation.md
│   └── QP-007_Complaints_Handling.md
├── mdr/                               # EU MDR technical documentation
│   ├── TD-001_Technical_Documentation.md
│   └── PMS-001_Post_Market_Surveillance_Plan.md
├── clinical/                          # Clinical evaluation
├── usability/                         # IEC 62366 usability engineering
└── ai-act/                            # EU AI Act compliance
    └── AIA-001_AI_Act_Compliance.md
```

All these documents are automatically monitored by the QMS for freshness, completeness, and consistency with the codebase.

---

## 3. System Architecture

```
                         ┌─────────────────────────┐
                         │   Firebase Hosting (CDN) │
                         │   React SPA + Assets     │
                         └───────────┬─────────────┘
                                     │ HTTPS/WSS
                         ┌───────────▼─────────────┐
                         │   Google Cloud Run       │
                         │   FastAPI (Auto-scaling)  │
                         └──┬──────┬──────┬────────┘
                            │      │      │
                   ┌────────▼┐ ┌───▼───┐ ┌▼────────┐
                   │Firestore│ │  GCS  │ │Vertex AI│
                   │ (NoSQL) │ │(Blobs)│ │  (ML)   │
                   └─────────┘ └───────┘ └─────────┘
```

**Frontend** (React 18 + TypeScript): Single-page application with Zustand state management, NiiVue WebGL2 volume rendering, Canvas-based 2D segmentation, and ONNX Runtime Web for edge inference.

**Backend** (FastAPI + Python 3.11): Asynchronous REST API with dependency injection, serving NIfTI/DICOM files, computing volumetry and lesion metrics, orchestrating AI segmentation via Vertex AI, and generating clinical reports via the Claude API.

**Persistence**: Google Cloud Firestore (document metadata, patient records, WebAuthn credentials), Google Cloud Storage (NIfTI/DICOM binary blobs, segmentation masks), Redis (response caching).

---

## 4. Core Features

### 3.1 Medical Image Visualization

| Capability | Description |
|-----------|-------------|
| **2D Slice Viewer** | NIfTI navigation with windowing (brightness/contrast), zoom, pan, voxel value inspection |
| **3D Volume Rendering** | NiiVue WebGL2 ray-casting with real-time rotation, colormaps (Gray, Hot, Bone, Viridis, Inferno, etc.) |
| **Multiplanar Reconstruction** | 2x2 grid (3D + Axial + Coronal + Sagittal) with bidirectional crosshair synchronization |
| **Clip Plane** | Interactive volume slicing with full-range slider (0-100%), axial/coronal/sagittal, synced to 2D crosshairs |
| **Multi-Panel Layout** | Side-by-side comparison (1x1, 1x2, 2x2) with synchronized slice navigation |
| **Sequence Detection** | Automatic BIDS filename parsing for FLAIR, T1w, T2w, PDw sequences |

### 3.2 Interactive Segmentation Engine

- **Local-First Architecture**: ITK-SNAP-inspired workflow — load 3D mask once, paint locally in browser memory, save on demand. Zero network latency during editing.
- **Paint Tools**: Brush (circle/square), eraser, flood fill (BFS), threshold-based region growing
- **Label Presets**: Default (4 labels) and **MAGNIMS Regional** (Periventricular, Juxtacortical, Infratentorial, Deep White Matter, Active Gd+, Black Hole T1)
- **Per-Label Visibility**: Toggle individual labels on/off in both viewing and editing modes
- **Draw-Over Control**: All labels, empty only, or specific label
- **Undo/Redo**: Slice-level snapshots with keyboard shortcuts (Ctrl+Z / Ctrl+Shift+Z)

### 3.3 MAGNIMS Region Classification

*CAPA-006 (2026-09-28)*: this section previously described a two-tier classification (parcellation primary, MSMask fallback) and, from 2026-02-28 until 2026-04-03, distance thresholds of 3/4/3 mm that the code no longer applied; the four-path order below is what the code does.

Deterministic MAGNIMS contact rule (MAGNIMS / McDonald 2024; Filippi et al. 2019): PV = abutting the lateral ventricles, JC = abutting the cortex, IT = in or touching the brainstem/cerebellum, otherwise DWM. On the parcellation, MSMask and geometric paths the priority is IT > PV > JC > DWM; the LST-AI path copies LST-AI's zones voxel by voxel. Only PV, JC and IT count towards brain DIS (spinal cord and optic nerve are not evaluated from the images; clinician-entered evidence for them is accepted by the DIS assessment). In `auto` mode the paths are tried in this order, the first that applies is used, and the path used is reported. If no path can be applied validly, the request is refused (HTTP 422) with the reasons — no regions are guessed. Region-assignment accuracy has not been measured for any path (HAZ-005 residual risk undetermined).

1. **LST-AI zones**: only if another segmentation of the same image was produced by LST-AI (`validation_source` contains `lst-ai`); LST-AI integration disabled by default (`LSTAI_ENABLED=false`, not enabled by the deployment pipeline). Copies, voxel by voxel, the zone LST-AI assigned: no contact rule and no priority, so one lesion can receive more than one region; lesion voxels outside LST-AI's zones become DWM without a warning.
2. **Parcellation + Euclidean Distance Transform**: with an explicit `parcellation_id`, or when another segmentation of the same image looks like a FreeSurfer parcellation: ≥ 3 of the labels {2,3,4,7,8,10,16,41,42,43} and ≥ 1 of {16,41,42,43}, and not a MAGNIMS zone map (an explicit `parcellation_id` that fails this test is refused with HTTP 422). SynthSeg integration disabled by default (`SYNTHSEG_ENABLED=false`, not enabled by the deployment pipeline; when enabled it runs as a separate service at `SYNTHSEG_ENDPOINT`). Reference structures: lateral ventricles {4,43}, cortex {3,42}, brainstem/cerebellum {7,8,16,46,47}. "Abutting" = minimum distance between lesion voxel centres and the structure ≤ 1.5 mm (PV, JC, IT). With slices thicker than 1.5 mm, contact through the slice direction is not detected; at 1 mm voxels, diagonal (corner) neighbours at 1.73 mm are missed.
3. **MSMask atlas** (adapted from LST-AI's MSMask, Wiltgen et al., 2024; the adaptation has not been validated). **Only for images already registered to MNI152**: no registration is performed, and the image grid must meet all of: isotropic voxels (max/min spacing ≤ 1.05); axes aligned with and not permuted relative to the world axes (within ~2.5°); field of view within 25 % of 181×217×181 mm on each axis; grid centre within 10 mm of the MNI template centre (0, −18, 18) mm; a spatial transform in the header (sform or qform code ≠ 0). Native clinical scans normally fail these conditions. The zone map is generated fresh for every classification (a stored zone map is never reused). Zones: the atlas ventricle, cortex and infratentorial structures dilated by one voxel (3×3×3 cube on the 1 mm atlas) and intersected with atlas white matter, plus the infratentorial structures themselves; zone precedence IT > PV > JC. A lesion takes the highest-priority zone that any of its voxels lies in (IT > PV > JC > DWM, the DWM zone being the remaining atlas white matter); a lesion with no voxel in any zone is DWM by default and flagged "No WM zone — DWM by default". If the grid check fails: HTTP 422 when `msmask` is requested explicitly; in `auto` the geometric path is tried and an amber "Atlas regions not used" warning is shown. The grid check cannot certify true normalization (an image resampled onto an MNI grid without registration passes). The check is on the grid, not on registration: an image resampled onto an MNI grid without registration, or a well-behaved native 3D isotropic scan with an MNI-like field of view and centre, can pass it; SPM12 'Normalise: Write' outputs with the default bounding box are refused (their grid centre is about 10.5 mm from the template centre).
4. **Geometric heuristics** (coordinate rules, not anatomical landmarks; accuracy not measured). Refused unless the source image can be read, its orientation can be determined, its slice axis runs from inferior to superior (axial; sagittal, coronal or superior-to-inferior slice order is refused), it is tilted no more than 30° from that axis, it is 3-D, it is on the same grid as the lesion mask and it is not blank. Brain outline = Otsu threshold (×0.3) of the image intensities, holes filled (the head outline if the image is not skull-stripped); IT = lesion centroid in the lowest 25 % of the outline's extent along the slice axis; PV = mean distance of the lesion's voxels from the brain centre < 35 % of the largest such distance in the image array; JC = lesion within min(8 mm, 15 % of the outline's maximum depth) of the outline surface; otherwise DWM. Whenever regions come from this path the UI shows an amber "Geometric heuristics: coordinate rules, not anatomical landmarks; their accuracy has not been measured…" warning (or the atlas warning when the atlas was refused).

- **Zone Map Overlay**: Semi-transparent background visualization of anatomical zones with independent opacity control.
- **Region Evidence (no confidence score)**: Region assignment is a deterministic MAGNIMS rule; no per-lesion confidence is reported (REQ-SAFE-010, amended 2026-09-28; HAZ-005). Each lesion shows the evidence of the path used: distances to landmarks in mm (parcellation), or the fraction of lesion voxels inside the assigned zone ("Lesion % in zone", MSMask), with a "No WM zone — DWM by default" warning when Deep White Matter was assigned by default. Region-assignment accuracy has not yet been measured against expert region labels.

### 3.4 Lesion Analysis & DIS Assessment

- **Connected Component Extraction**: `scipy.ndimage.label()` with ~~26-connectivity~~ 18-connectivity (faces + edges, RC-030; corrected in the CAPA-006 review), noise filtering (< 3.0 mm³)
- **McDonald 2024 DIS Criteria**: Automated assessment across periventricular, juxtacortical, and infratentorial regions
- **Lesion Dashboard**: Interactive table with per-lesion volume, region, centroid, click-to-navigate, CSV export
- **Auto-Classification**: One-click region reclassification with method selection (~~EDT vs. atlas~~ Auto, MSMask atlas or Geometric; CAPA-006 review)

### 3.5 Longitudinal Tracking

Cross-study comparison of lesion masks between serial MRI examinations:

- **IoU-Based Matching**: Greedy bipartite matching with IoU ≥ 0.3 threshold
- **Status Classification**: NEW (TP2-only), RESOLVED (TP1-only), ENLARGED (>20% volume increase), SHRUNK (>20% decrease), STABLE (≤20%)
- **Dual-Color Visual Overlay**: Blue (TP1-only/resolved), Red (TP2-only/new), Green (persistent) — in both 2D canvas and 3D NiiVue
- **Burden Quantification**: Total lesion volume delta with percentage change
- **Study Selection**: Per-timepoint dropdown with lesion segmentation filtering (excludes brain extraction, zone maps)

### 3.6 Brain Volumetry

- **Voxel-Based Computation**: Structure volumes from SynthSeg parcellation (33 FreeSurfer-compatible labels)
- **Normative Percentile**: Z-score computation against age-group reference distributions using the Gauss error function
- **Abnormality Detection**: Ventricular enlargement (>90th percentile), atrophy-sensitive structures (<10th percentile) including hippocampi, thalami, caudate, putamen
- **Heatmap Overlay**: Hot colormap visualization of anomaly probability maps

### 3.7 Segmentation Comparison Metrics

- **Dice Similarity Coefficient**: DSC(A,B) = 2|A∩B| / (|A|+|B|)
- **Hausdorff Distance (HD₉₅)**: 95th percentile of directed surface distances via EDT
- **Volume Difference**: Absolute (mm³) and percentage change

### 3.8 AI-Assisted Report Generation

Integration with the **Claude API** (Anthropic) for structured clinical report generation:

- **Templates**: General MS, disease activity, lesion burden, comprehensive publication-quality, MS longitudinal
- **Data sent to the AI service**: measurements, labels of the device's fixed vocabulary, sex and a 5-year age band only — no names, dates of birth, record numbers or free text; the clinician's typed text is added to the draft in the application, and a check against the patient record refuses to send on any identifier (CAPA-014)
- **Clinical Data Integration**: Lesion counts, volumes, DIS assessment, longitudinal changes, volumetry data
- **Multi-Language**: English, Spanish, German output
- **MAGNIMS Formatting**: Lesion count ranges, morphology descriptors, enhancement patterns, burden grading

### 3.9 Edge AI Inference

- **ONNX Runtime Web**: Browser-based neural network inference with WebGPU acceleration (WASM fallback)
- **Quick Screen Badge**: Normal/abnormal classification with confidence score and inference time
- **Zero-Latency**: Runs entirely in a Web Worker — no server round-trip
- **Graceful Degradation**: Hidden when model file unavailable

### 3.10 Model Context Protocol (MCP)

Two **read-only** MCP servers (FastMCP, STDIO only) let an AI assistant read what the operating
clinician may read (CAPA-008). Both reach the backend through one client that allows GET and
POST to three compute-only routes, refuses anything else before sending, and removes direct
identifiers from every response. No tool writes a record; the texts state the intended use
(investigational, not for diagnosis).

| Server | Tools | Capabilities |
|--------|-------|-------------|
| Imaging | 5 | Technical metadata (identifiers removed), slices, segmentation list, matplotlib rendering |
| MS Clinical | 5 + 2 resources | Stored region classification, brain-MRI DIS items, lesion analysis, two-timepoint comparison candidates, draft report from measurements |

The segmentation, report and PACS servers were retired on 2026-10-17 (CAPA-008).

### 3.11 Authentication & User Management

- **Firebase Authentication**: JWT-based with token refresh
- **WebAuthn / Passkeys**: Biometric login via Face ID, Windows Hello, fingerprint — FIDO2-compliant, credentials stored in Firestore
- **RBAC**: Role hierarchy (Viewer → Technician → Radiologist → Admin) with 15 granular permissions
- **Session Management**: Configurable idle timeout with warning dialog
- **User Profile**: Account information, activity history, passkey management

### 3.12 Hospital Integration (DICOM/FHIR)

- **DICOMweb PACS Integration**: QIDO-RS study/series search, WADO-RS retrieval with automatic DICOM-to-NIfTI conversion, async import with job tracking, PACS Browser UI (`/app/pacs`)
- **DICOM-SEG Export**: Segmentation masks exported as DICOM Segmentation objects (SOP Class 1.2.840.10008.5.1.4.1.1.66.4, binary segmentation type, bit-packed pixel data) for PACS archival
- **HL7 FHIR R4**: ImagingStudy, DiagnosticReport, and Patient resource generation conforming to the HL7 FHIR R4 specification for EHR interoperability

### 3.13 Platform Features

- **Patient Management**: CRUD with demographic data, medical history, study timeline
- **Study Management**: DICOM/NIfTI organization with series, instances, timepoints
- **Document System**: Upload and manage clinical documents (PDF, images)
- **Internationalization**: Complete localization in English, Spanish, and German (1,160 keys per language)
- **Accessibility**: WCAG 2.1 AA compliance — skip links, ARIA labels, keyboard navigation, focus management
- **Video Introduction**: Fullscreen animated intro on the login page

---

## 5. Mathematical Foundations

### Euclidean Distance Transform (Region Classification)

For each anatomical reference structure M, the distance field is computed as:

```
D_M(x) = min_{y ∈ M} ||x - y||₂ · diag(Δ)
```

where Δ = (Δx, Δy, Δz) is the voxel spacing vector.

### IoU-Based Lesion Matching

```
IoU(Aᵢ, Bⱼ) = |Aᵢ ∩ Bⱼ| / |Aᵢ ∪ Bⱼ|     threshold ≥ 0.3
```

### Normative Percentile (Brain Volumetry)

```
z = (V_measured − μ) / σ
percentile = 50 · (1 + erf(z / √2))
```

### Dice Similarity Coefficient

```
DSC(A, B) = 2|A ∩ B| / (|A| + |B|)
```

### Hausdorff Distance (95th Percentile)

```
HD₉₅(A, B) = max(P₉₅{d(a,B) : a ∈ ∂A}, P₉₅{d(b,A) : b ∈ ∂B})
```

---

## 6. Technology Stack

### Frontend

| Technology | Version | Purpose |
|-----------|---------|---------|
| React | 18.3.1 | Component-based UI framework |
| TypeScript | 5.6.2 | Type-safe development |
| Vite | 5.4.8 | Build tooling with HMR |
| NiiVue | 0.67.0 | WebGL2 NIfTI volume rendering |
| Three.js | 0.169.0 | 3D scene management |
| Zustand | 4.5.5 | Lightweight reactive state management |
| TanStack React Query | 5.56.2 | Server state with caching |
| Tailwind CSS | 3.4.13 | Utility-first styling |
| ONNX Runtime Web | 1.21.0 | Browser-based ML inference |
| i18next | 25.6.3 | Internationalization (3 languages) |
| Framer Motion | 12.23 | Animation library |

### Backend

| Technology | Version | Purpose |
|-----------|---------|---------|
| FastAPI | 0.115.0 | Async REST API framework |
| Python | 3.11+ | Scientific computing ecosystem |
| nibabel | 5.3.0 | NIfTI file I/O |
| SimpleITK | 2.3.1 | Medical image processing |
| NumPy / SciPy | 1.26.4 / 1.13.1 | Array operations, EDT, connected components |
| scikit-image | 0.24.0 | Image analysis algorithms |
| OpenCV | 4.10.0 | Computer vision operations |
| Anthropic SDK | 0.44.0 | Claude API integration |
| py-webauthn | 2.7.1 | WebAuthn/FIDO2 server |
| FastMCP | 2.3.0 | Model Context Protocol servers |
| Firebase Admin | 7.1.0 | Auth, Firestore, Storage |
| Google Cloud AI Platform | 1.136.0 | Vertex AI endpoints |
| httpx | 0.28.1 | Async HTTP (DICOMweb PACS calls) |

### Infrastructure

| Service | Provider | Purpose |
|---------|----------|---------|
| Frontend Hosting | Firebase Hosting | Global CDN, SPA routing, HTTPS |
| Backend Compute | Cloud Run | Auto-scaling 0→N, containerized |
| Database | Firestore | Document metadata, patient records, WebAuthn credentials |
| Blob Storage | Cloud Storage | NIfTI/DICOM files, segmentation masks |
| Cache | Redis | Response caching |
| AI/ML | Vertex AI + Anthropic API | Segmentation + report generation |
| CI/CD (Deploy) | Cloud Build | Docker build + Cloud Run deploy |
| CI/CD (Test) | GitHub Actions | TypeScript, build, pytest, syntax (5 jobs) |

---

## 7. Getting Started

### Prerequisites

- Python 3.11+
- Node.js 18+
- Google Cloud project with Firebase enabled

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your Firebase, GCS, Vertex AI, and Anthropic credentials

uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Create `frontend/.env.local`:
```env
VITE_API_BASE_URL=http://localhost:8000
```

### Edge AI Model (Optional)

The in-browser screening ("Quick Screen") is OFF unless the frontend is built with `VITE_ENABLE_QUICK_SCREEN=true` (PRB-009): its model is not part of the application. When enabled, place an ONNX model at `frontend/public/models/brain_screening.onnx`; the model is looked for once per page and the button appears only when it is served. With the flag off nothing is requested and nothing is shown.

---

## 8. Deployment

### Frontend (Firebase Hosting)

```bash
cd frontend && npm run build && npx firebase deploy --only hosting
```

### Backend (Cloud Run)

```bash
gcloud builds submit --config=cloudbuild.yaml \
  --substitutions=COMMIT_SHA=$(git rev-parse --short HEAD)
```

---

## 9. Project Structure

```
mstool-ai/
├── backend/
│   └── app/
│       ├── main.py                              # FastAPI app, lifespan, CORS
│       ├── api/routes/
│       │   ├── auth.py                          # Auth endpoints + WebAuthn (1200 lines)
│       │   ├── authentication.py                # Login with CAPTCHA; register only if SELF_REGISTRATION_ENABLED (never in production)
│       │   ├── segmentation.py                  # CRUD + analysis + comparison (2100 lines)
│       │   ├── imaging.py                       # NIfTI serving, slice extraction
│       │   ├── ai_segmentation.py               # Vertex AI + volumetry
│       │   ├── ai_report.py                     # Claude report generation
│       │   ├── studies.py                       # Patient/study management
│       │   ├── dicomweb.py                     # DICOMweb PACS integration (10 endpoints)
│       │   └── fhir.py                         # HL7 FHIR R4 (ImagingStudy, Report, Patient)
│       ├── services/
│       │   ├── segmentation_service.py          # Mask I/O, NIfTI conversion (1464 lines)
│       │   ├── ms_region_classifier.py          # MAGNIMS region classification (4-path cascade)
│       │   ├── imaging_service.py               # NIfTI/DICOM processing
│       │   ├── brain_volumetry_service.py       # Volumetric computation
│       │   ├── brain_report_service.py          # Claude API report generation
│       │   ├── lesion_analysis_service.py       # Connected components, DIS criteria
│       │   ├── longitudinal_tracking_service.py # IoU matching, status classification
│       │   ├── segmentation_comparison_service.py # Dice, Hausdorff (HD95)
│       │   └── dicomweb_service.py              # DICOMweb PACS bridge (QIDO/WADO-RS)
│       ├── security/
│       │   ├── auth.py                          # AuthService, RBAC dependencies
│       │   ├── jwt_manager.py                   # JWT creation/validation/revocation
│       │   ├── webauthn_service.py              # WebAuthn credential management
│       │   ├── password.py                      # Argon2id hashing
│       │   ├── rbac.py                          # Role-based access control
│       │   └── user_storage.py                  # AES-256-GCM encrypted user storage
│       ├── mcp/                                 # Model Context Protocol servers (read-only)
│       │   ├── _backend.py                      # The only backend client: GET + compute-only POST
│       │   ├── imaging_server.py
│       │   ├── ms_clinical_server.py
│       │   └── run_all.py                       # Launcher (stdio only)
│       ├── core/
│       │   ├── config.py                        # Environment settings
│       │   ├── security/                        # AES-256-GCM, rate limiting, TLS
│       │   ├── logging/                         # Structured logging, HIPAA audit
│       │   └── interfaces/                      # Abstract service interfaces
│       └── utils/
│           ├── nifti_utils.py                   # NIfTI coordinate transforms
│           ├── dicom_utils.py                   # DICOM parsing
│           └── image_utils.py                   # Image transformations
├── frontend/
│   └── src/
│       ├── components/
│       │   ├── ImageViewer2D.tsx                 # 2D slice viewer with overlays
│       │   ├── ImageViewer3D.tsx                 # NiiVue 3D + multiplanar (950 lines)
│       │   ├── SegmentationCanvasLocal.tsx       # Paint canvas + zone map + longitudinal (970 lines)
│       │   ├── SegmentationPanel.tsx             # Tools, labels, presets
│       │   ├── ControlPanel.tsx                  # 3D controls, clip plane, longitudinal
│       │   ├── LesionDashboard.tsx               # DIS + lesion table + classification
│       │   ├── LongitudinalCompare.tsx           # Cross-study comparison
│       │   ├── MAGNIMSZoneMapPanel.tsx           # Zone map generation + overlay
│       │   ├── BrainVolumetryPanel.tsx           # Volumetry dashboard
│       │   ├── AIReportPanel.tsx                 # Report generation UI
│       │   ├── UserMenu.tsx                      # Unified user dropdown
│       │   ├── QuickScreenBadge.tsx              # Edge AI badge
│       │   ├── MeasurementOverlay.tsx            # Ruler, angle, ROI tools (SVG)
│       │   ├── ScreenshotButton.tsx              # PNG export from viewer
│       │   └── KeyboardShortcutsModal.tsx        # Shortcut help (press ?)
│       ├── pages/
│       │   ├── LoginPage.tsx                     # Auth + video background + passkey
│       │   ├── ProfilePage.tsx                   # User info + passkey management
│       │   ├── PACSBrowserPage.tsx               # DICOMweb PACS search + import
│       │   ├── PatientsPage.tsx                  # Patient directory
│       │   └── PatientDetailPage.tsx             # Patient details + studies
│       ├── hooks/                               # 22 React hooks
│       ├── store/                               # 5 Zustand stores
│       ├── api/                                 # API clients (segmentation, AI, DICOMweb, FHIR)
│       ├── workers/                             # Web Workers (ONNX, binary protocol)
│       ├── utils/
│       │   ├── webauthn.ts                      # WebAuthn browser API helpers
│       │   └── ...                              # Performance, encryption, accessibility
│       ├── i18n/locales/                        # en.json, es.json, de.json
│       ├── types/index.ts                       # All TypeScript interfaces (1330 lines)
│       ├── ViewerApp.tsx                        # Main viewer (1200 lines)
│       └── App.tsx                              # Routing + providers
├── docs/
│   ├── Technical_Documentation_MS_Brain_MRI_Viewer.md
│   ├── MS_Brain_MRI_Viewer_Technical_Documentation.pdf
│   ├── Production_Readiness_Analysis.md         # State-of-art + regulatory analysis
│   ├── Strategic_Roadmap_MSTool_AI.md           # 18-month deployment roadmap
│   └── generate_pdf.py                          # ReportLab PDF generator
├── .github/workflows/ci.yml                     # CI/CD pipeline (5 jobs)
├── test_endpoints.sh                            # Pre/post-deploy verification (9 checks)
├── cloudbuild.yaml
└── README.md
```

### Codebase Statistics

| Metric | Value |
|--------|-------|
| Total files | 224+ |
| Total lines of code | ~84,000 |
| Frontend (React/TypeScript) | ~40,500 lines |
| Backend (Python/FastAPI) | ~43,400 lines |
| Test lines | ~5,300 lines |
| Automated tests | 35+ (pytest + vitest) |
| API endpoints | ~70 |
| i18n keys | 1,160 per language |
| Frontend components | 48 |
| React hooks | 22 |
| Zustand stores | 5 |
| Backend services | 26 |
| MCP tools | 22 |
| CI/CD | GitHub Actions (5 jobs) |

---

## 10. Security & Compliance

The security architecture is designed against **IEC 81001-5-1:2021** (required for CE marking) using **ISO 27001:2022 Annex A** as the control framework, as recommended by **MDCG 2019-16 Rev.1**. No conformity assessment or certification has been performed: the mapping in `docs/qms/ISMS-001_Information_Security_Management.md` (42 controls) is a self-assessment, and several of its rows are under re-assessment (PRB-022).

| Layer | Mechanism | IEC 81001-5-1 | ISO 27001 |
|-------|-----------|:-------------:|:---------:|
| Authentication | Password (Argon2id) + JWT; optional WebAuthn passkeys; no second factor enforced; accounts created by an administrator, self-registration off (PRB-020, PRB-022) | 5.3.2 | A.8.5 |
| Access Control | RBAC with 4 roles, 15 permissions | 5.3.3 | A.5.2, A.8.3 |
| Encryption at Rest | AES-256-GCM (user data), GCS server-side encryption | 5.3.5 | A.8.24 |
| Encryption in Transit | TLS 1.3 enforced (Cloud Run + Firebase) | 5.3.5 | A.8.24 |
| AI report data | Measurements only to the AI service (no names, dates of birth, record numbers or free text); identifier check before sending (CAPA-014) | 5.3.6 | A.8.12 |
| Audit Logging | Structured JSON logs + QMS immutable audit trail | 5.3.7 | A.8.15, A.5.28 |
| Input Validation | Pydantic schemas + sanitization on all endpoints | 5.3.10 | A.8.7, A.8.28 |
| SOUP Management | SBOM (CycloneDX) + npm/pip audit in CI + QMS CVE scan | 5.3.11, 5.3.12 | A.5.9, A.8.8 |
| Rate Limiting | Token bucket (100 req/min per IP) | 5.3.9 | A.8.20 |
| Password Policy | Argon2id, 12+ chars, complexity, history | 5.3.2 | A.8.5 |
| Session Management | Configurable timeout, automatic logout | 5.3.4 | A.8.5 |
| Secure Development | IEC 62304 Class C lifecycle, CODEOWNERS, CI/CD | 5.3.1 | A.8.25, A.8.26 |
| QMS Monitoring | [MSTool-AI-QMS](https://mstool-ai-qms.web.app) — AI-powered compliance (93.9%) | 5.3.1 | A.5.36 |
| Secrets Management | Cloud-excluded env.yaml, .gitignore protected | 5.3.5 | A.8.24 |

---

## 11. Performance

| Optimization | Impact |
|-------------|--------|
| Custom Binary Protocol | 17–42x throughput vs Base64 JSON |
| Two-Tier Cache (Memory + IndexedDB) | <1ms (L1) / 2–10ms (L2) access |
| Canvas Pooling | Eliminates GC pressure during slice navigation |
| Virtual Scrolling | O(visible) render for large patient/study lists |
| Web Workers | Non-blocking AI inference and binary decode |
| Transferable Buffers | Zero-copy ArrayBuffer transfer to workers |

---

## 12. References

1. Montalban, X., et al. (2025). Revised McDonald criteria for the diagnosis of multiple sclerosis. *Lancet Neurology*, 24(10), 850–865.

2. Barkhof, F., et al. (2025). MAGNIMS-CMSC-NAIMS 2024 consensus guidelines on the use of MRI in patients with multiple sclerosis. *Lancet Neurology*, 24(10), 866–879.

3. Wiltgen, T., et al. (2024). LST-AI: A deep learning ensemble for accurate MS lesion segmentation. *NeuroImage: Clinical*, 42, 103611.

4. Filippi, M., et al. (2019). Assessment of lesions on magnetic resonance imaging in multiple sclerosis: practical guidelines. *Brain*, 142(7), 1858–1875.

5. Thompson, A. J., et al. (2018). Diagnosis of multiple sclerosis: 2017 revisions of the McDonald criteria. *Lancet Neurology*, 17(2), 162–173.

6. Fischl, B. (2012). FreeSurfer. *NeuroImage*, 62(2), 774–781.

7. Billot, B., et al. (2023). SynthSeg: Segmentation of brain MRI scans of any contrast and resolution without retraining. *Medical Image Analysis*, 86, 102789.

8. Dice, L. R. (1945). Measures of the amount of ecologic association between species. *Ecology*, 26(3), 297–302.

9. Huttenlocher, D. P., Klanderman, G. A., & Rucklidge, W. J. (1993). Comparing images using the Hausdorff distance. *IEEE TPAMI*, 15(9), 850–863.

10. Maurer, C. R., Qi, R., & Raghavan, V. (2003). A linear time algorithm for computing exact Euclidean distance transforms. *IEEE TPAMI*, 25(2), 265–270.

---

## 13. License

MIT License, copyright (c) 2026 Daita AI. See [LICENSE](LICENSE). MSTool-AI is research software; it is not a medical device and is not approved for clinical use.

---

<p align="center">
  <sub>Built with React, FastAPI, NiiVue, Claude API, and WebAuthn. Deployed on Google Cloud.</sub><br/>
  <sub>Quality managed by <a href="https://mstool-ai-qms.web.app">MSTool-AI-QMS</a> — AI-powered regulatory compliance for IEC 62304 Class C.</sub>
</p>
