# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary: municipal health teams in Brazilian municipalities, especially staff running daily SUS operations across regulation/TFD, reception, laboratory, pharmacy, patient transport, and administration.

## Product Purpose

Unify the daily operations of municipal health secretariats in one secure, SUS-compatible web platform. The system originated in Guapé-MG and is designed to be parameterized and reused by any Brazilian municipality for public, non-commercial use. It covers regulation/TFD, transport and fleet, municipal laboratory and BPA billing, APAC, oxygen therapy, basic pharmacy, APS/e-SUS PEC monitoring, WhatsApp messaging, public portals, and governance.

## Positioning

One integrated platform for the municipal SUS operation — covering regulation, care logistics, billing, pharmacy, primary care, public access, and governance — configurable per municipality instead of requiring separate tools.

## Operating Context

Works within Brazilian municipal health workflows and SUS programs, including e-SUS PEC, SIGTAP, BPA, APAC, and LGPD requirements. Delivered as a web application (React frontend + FastAPI backend) with Docker Compose/Nginx deployment documented in the repository.

## Capabilities and Constraints

- Modules: TFD/regulation, trips and fleet, municipal laboratory and BPA/SUS billing, APAC, oxygen therapy and equipment, basic pharmacy and supplies, APS/e-SUS PEC indicators, WhatsApp messaging, public portals with QR codes, governance/audit.
- Role-based access control (RBAC), audit trail of changes, and LGPD-compliant data handling are binding constraints.
- The interface is in Brazilian Portuguese (pt-BR).
- Municipality-specific identity and parameters (name, coat of arms, colors, units, fleets, local rules) must be customizable.

## Brand Commitments

- Existing product name: Sistema Integrado de Gestão da Saúde Municipal.
- Municipal identity is configurable per city, including name, coat of arms, colors, and local parameters.
- Public-sector, non-commercial purpose.

## Evidence on Hand

- `README.md`: product overview, modules, architecture, API, RBAC, security, and setup guide.
- `ANALISE_UX_UI.md`: existing UX/UI review and improvement notes.
- `frontend/src/`: implemented React/Tailwind interface and pages.
- `.openchamber/screenshots/`: existing UI screenshots.
- No customer testimonials or published case studies found in the repository; do not fabricate them.

## Product Principles

1. One integrated platform for the whole municipal SUS operation.
2. Organize around the daily work of municipal health teams.
3. Reusable and parameterizable for any Brazilian municipality.
4. Trust by design: LGPD, RBAC, and auditability.
5. Portuguese-first and locally adaptable identity.

## Accessibility & Inclusion

Open decision: no formal accessibility standard has been confirmed yet. Repository UX notes suggest WCAG AA targets, but this is not yet a confirmed product requirement.
