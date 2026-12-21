# CLAUDE.md — Local-First AI Privacy Platform

## 1. Project Overview

Build a local-first document privacy platform that detects and removes personally identifiable information (PII) and confidential information from documents before users share them with external AI services.

The application must process all documents locally on the user's computer.

**Core principle: Privacy by design.**

Original documents, extracted content, detected entities, and sensitive mappings must never be transmitted to external servers.

### Product vision

Build two products powered by one shared privacy engine:

1. Desktop application for individuals and businesses.
2. Local API and SDK for developers integrating privacy protection into their applications.

The product is NOT an AI chatbot. Its primary purpose is reliable document anonymization.

## 2. Product Requirements

### Supported document formats

Initial MVP:
- PDF
- DOCX
- XLSX
- CSV
- TXT

Future:
- PPTX
- ODT
- Images
- Additional document formats.

### Supported languages

- English
- Russian
- Kazakh

Documents may contain multiple languages simultaneously.

### Sensitive information categories

The detection engine must support:

1. Person names.
2. Phone numbers.
3. Email addresses.
4. Physical addresses.
5. Kazakhstan IIN and other national identifiers.
6. Bank account information.
7. Company confidential information.
8. Dates of birth.
9. IPv4 and IPv6 addresses.

The detection system must be extensible through custom recognizers.

## 3. Technology Stack

### Desktop application

- Tauri 2
- React
- TypeScript
- Vite
- MUI Joy
- React Query

### Backend / processing engine

- Python 3
- FastAPI
- Pydantic
- Microsoft Presidio
- spaCy
- GLiNER
- ONNX Runtime

### Document processing

- PyMuPDF for PDF
- python-docx for DOCX
- openpyxl for XLSX
- Python CSV module for CSV
- PaddleOCR or Tesseract for OCR

### Storage

- SQLite
- Encrypted local sensitive mapping storage
- No external database requirement.

### Testing

- Pytest
- Playwright
- Unit tests
- Integration tests
- Security tests
- Multilingual benchmark tests

## 4. Architecture

Use modular architecture with a shared processing engine.

Main modules:

engine/
- api/
- core/
  - pipeline/
  - detection/
  - anonymization/
  - document_ir/
  - verification/
- recognizers/
  - common/
  - english/
  - russian/
  - kazakh/
- parsers/
  - pdf/
  - docx/
  - xlsx/
  - csv/
- exporters/
- ocr/
- storage/
- models/

apps/
- desktop/

packages/
- python-sdk/
- typescript-sdk/

tests/
- detection/
- documents/
- security/
- multilingual/

### Architectural principles

1. Separate document parsing from PII detection.
2. Use a common intermediate document representation (IR).
3. Keep format-specific parsers and exporters independent.
4. Use a shared detection engine.
5. Use dependency injection where appropriate.
6. Keep business logic independent of the desktop UI.
7. Do not duplicate detection logic between desktop and API.
8. Prefer small, testable modules.

## 5. PII Detection Engine

Implement a hybrid detection system.

### Layer 1: Deterministic recognizers

Use regex, validation, normalization and checksums.

Examples:
- Email
- Phone
- IIN
- IP addresses
- Bank identifiers

### Layer 2: Named Entity Recognition

Use NLP models to identify:
- Person names
- Organizations
- Locations
- Addresses

### Layer 3: Contextual detection

Support custom dictionaries, keyword rules and contextual classifiers.

Examples:
- Internal project names
- Confidential department names
- Salary information
- Internal business identifiers

### Layer 4: Human verification

Users must be able to:
- Confirm detections.
- Reject false positives.
- Add missing sensitive information.
- Change replacement values.
- Select detection categories.

Never silently assume that automated detection is complete.

### Detection result model

Every detected entity should include:

- Entity type
- Original text
- Start offset
- End offset
- Confidence score
- Language
- Source document location
- Suggested replacement
- Detection method

Do not include original sensitive values in application logs.

## 6. Anonymization Modes

Implement two initial modes.

### Blackout

Permanently remove the original sensitive content.

Example:

John Smith → [blackout]

### Placeholder

Replace information with consistent placeholders.

Example:

John Smith → [PERSON_001]

All occurrences of the same entity in one document should receive the same placeholder.

Maintain a separation between anonymized output and any reversible mapping.

Mappings must be encrypted and stored locally.

Do not export mappings with anonymized documents.

## 7. Document Processing

### PDF

Use PyMuPDF.

Requirements:
- Extract text.
- Detect text positions.
- Support OCR for scanned PDFs.
- Apply actual PDF redaction.
- Remove original text, not just visually cover it.
- Verify redacted content cannot be extracted.
- Inspect metadata.

Never implement PDF blackout using only black rectangles.

### DOCX

Use python-docx and inspect the underlying OOXML package.

Requirements:
- Paragraphs
- Tables
- Headers
- Footers
- Comments
- Tracked changes
- Document metadata

### XLSX

Use openpyxl.

Requirements:
- All worksheets.
- Hidden worksheets.
- Cell values.
- Relevant formulas.
- Comments.
- Hyperlinks.
- Workbook metadata.

Do not silently modify formulas or destroy workbook structure.

### CSV

Support standard CSV parsing, encoding detection and export.

### OCR

Extract text and bounding boxes from scanned documents.

Support English, Russian and Kazakh.

If OCR confidence is insufficient, warn the user and require manual review.

## 8. Desktop UI

Build a simple, professional desktop interface.

Main screens:

1. Dashboard
2. Document upload
3. Detection review
4. Redaction settings
5. Export results
6. Settings

### Dashboard

- Drag and drop files.
- Recently processed documents.
- Processing status.
- Offline status indicator.

### Detection review

- Document preview.
- Highlight detected sensitive entities.
- Entity categories.
- Confidence information.
- Approve/reject actions.
- Manual entity addition.

### Settings

- Supported languages.
- Sensitive entity categories.
- Replacement mode.
- Custom recognizers.
- Local storage settings.

### Export

- Export sanitized document.
- Show processing report.
- Show warnings about unsupported content.
- Verify exported document.

## 9. Local API

Use FastAPI.

Default address:

127.0.0.1:8765

Endpoints:

POST /api/v1/analyze
POST /api/v1/redact
POST /api/v1/process
GET /api/v1/jobs/{id}
GET /api/v1/documents/{id}/report
GET /api/v1/health

The API must not be publicly exposed by default.

Security requirements:
- Bind to localhost only.
- Authenticate local requests.
- Validate file paths and permissions.
- Restrict filesystem access.
- Avoid sensitive logging.
- Validate all input.
- Prevent arbitrary file access.

Provide Python SDK first, then TypeScript SDK.

## 10. Security Requirements

This is a privacy-focused product. Security is a core functional requirement.

Mandatory:

1. No cloud inference.
2. No external document uploads.
3. No telemetry containing document information.
4. No external network requests during processing.
5. No sensitive information in logs.
6. Encrypted local mapping storage.
7. Secure temporary file handling.
8. Metadata inspection and removal.
9. Export verification.
10. No silent cloud fallback.
11. All model inference must be local.
12. Document processing must work without internet access.

Model weights must be packaged locally or explicitly downloaded before offline operation.

The product must never claim that a document is fully anonymized solely because a detection model completed successfully.

## 11. Development Principles

- Write maintainable, production-oriented code.
- Use type hints in Python.
- Use strict TypeScript.
- Validate data with Pydantic.
- Use clear interfaces and dependency boundaries.
- Write unit tests for every recognizer.
- Add integration tests for document processing.
- Do not introduce unnecessary dependencies.
- Avoid overengineering.
- Document architectural decisions.
- Never implement fake functionality or placeholder security.
- Do not claim offline capability without verifying network behavior.
- Preserve original document formatting whenever possible.
- Report unsupported document features explicitly.

## 12. Development Roadmap

### Phase 1: Core engine

- Initialize Python project.
- Integrate Presidio.
- Implement common recognizers.
- Implement Kazakhstan IIN recognizer.
- Implement phone and email detection.
- Implement English and Russian detection.
- Define common document IR.
- Implement anonymization pipeline.

Deliverable: Working CLI that anonymizes text locally.

### Phase 2: Document processing

- PDF parser and exporter.
- DOCX parser and exporter.
- XLSX parser and exporter.
- CSV support.
- Document metadata inspection.
- Export verification.

Deliverable: Working document anonymization engine.

### Phase 3: Desktop application

- Tauri setup.
- React interface.
- Upload workflow.
- Detection review.
- Redaction settings.
- Export workflow.

Deliverable: Usable desktop application.

### Phase 4: Multilingual support

- Russian NER.
- Kazakh NER evaluation and improvement.
- Multilingual OCR.
- Mixed-language document support.
- Country-specific recognizers.

Deliverable: English, Russian and Kazakh support.

### Phase 5: Security and API

- Local encryption.
- Local API authentication.
- Offline verification.
- Security testing.
- Python SDK.
- TypeScript SDK.

Deliverable: MVP release.

## 13. Quality Requirements

Measure detection quality separately by language and entity type.

Track:
- Precision
- Recall
- F1
- Redaction completeness
- Formatting preservation
- Processing time
- Memory usage

Create synthetic test documents with known sensitive information.

Target:
- 99%+ precision and recall for deterministic identifiers on the defined test corpus.
- 95%+ NER recall on the defined benchmark corpus.
- 100% removal of approved detections from successfully exported files.

These are targets, not assumed capabilities.

## 14. Claude Code Working Instructions

Before implementing features:

1. Read this CLAUDE.md.
2. Read relevant documentation in docs/.
3. Inspect the existing repository.
4. Understand existing architecture.
5. Identify dependencies and risks.
6. Propose an implementation plan.
7. Implement incrementally.
8. Add tests.
9. Run tests.
10. Report what was implemented and what remains incomplete.

Do not implement the entire product in one operation.

Work milestone by milestone.

Do not change architectural decisions without explaining why.

When requirements are ambiguous, ask for clarification rather than inventing important behavior.

Always prioritize privacy, detection accuracy, document integrity and maintainability.

## 15. First Task

Start with Phase 1 only.

Do not build the desktop application yet.

First:

1. Inspect the project directory.
2. Propose the initial Python engine structure.
3. Define Pydantic models for documents and detected entities.
4. Set up Presidio.
5. Implement email, phone, IP and Kazakhstan IIN recognizers.
6. Implement basic person-name detection for English and Russian.
7. Implement placeholder anonymization.
8. Create synthetic multilingual test cases.
9. Add unit tests.
10. Create a CLI interface.

The first milestone must demonstrate:

Input text → Detection → Reviewable results → Anonymized text.

Everything must run locally without internet access after dependencies and models have been installed.

Do not proceed to Phase 2 until Phase 1 tests pass.