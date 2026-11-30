# Planning Documents — Provita Group ERP (Business Operations & Inventory Module)

**Stage:** Implementation in progress — see the [development log](10-development-log.md).
**Prepared:** 2026-11-10 · **Updated:** 2026-11-11
**Data policy:** Built as an internship project for Provita Group's ERP. The development, test and demo databases contain **fictional data only**; no real company data or internal systems are copied or connected.

## Contents

| # | Document | Covers |
|---|---|---|
| 01 | [Architecture & module breakdown](01-architecture.md) | Architectural style, stack, project layout, the 7 modules, API surface, environments |
| 02 | [Database schema](02-database-schema.md) | Entities, fields, constraints, ER diagram, relationships, data invariants |
| 03 | [Roles & permission matrix](03-roles-and-permissions.md) | Roles, server-side enforcement design, full permission matrix |
| 04 | [Business workflows, rules & edge cases](04-business-workflows-and-rules.md) | Workflows WF-1…7, PO state diagram, rules BR-01…20, edge cases EC-01…29, assumptions |
| 05 | [Functional & non-functional requirements](05-requirements.md) | FR-* with MoSCoW priority, NFR-* with how each is verified |
| 06 | [Security & authorization risks](06-security-and-authorization-risks.md) | Risk register SEC-01…20 mapped to OWASP Top 10, mitigations, verification |
| 07 | [Initial QA strategy](07-qa-strategy.md) | Test levels, techniques, per-module test strategy, test data, exit criteria |
| 08 | [Four-week roadmap](08-roadmap.md) | Weekly plan, milestones, scope-cut order |
| 09 | [UI design guide](09-ui-design-guide.md) | Colours, layout, module tiles, how to add a module or menu |
| 10 | [Development log](10-development-log.md) | Step-by-step record of what was built, owner requests, tests |
| 11 | [User guide](11-user-guide.md) | Logging in, navigation, roles, administrator tasks |
| 12 | [API guide](12-api-guide.md) | REST API v1: authentication, endpoints, status codes, Postman collection |
| 13 | [Deployment guide](13-deployment-guide.md) | Live demo site, second computer, settings |
| — | [Project structure plan](Project_Structure_Plan.md) | **Current plan:** one company, one project, the owner's 10 modules and the 3-week schedule |
| — | [Enterprise upgrade plan](Enterprise_Upgrade_Plan.md) | Phases 1–3, design rules, decisions D10–D22 |

Diagrams use Mermaid and display directly on GitHub and in VS Code (with a Mermaid preview extension).

## Changes requested by the project owner (2026-11-11)
1. **Login by Employee ID.** Every employee has a unique Employee ID (for example `PG-1234`) and logs in with it. The Employee ID replaces the username.
2. **One role per employee.** The Administrator assigns the role when creating the account.
3. **Administrator has full access** to the ERP and is the only role that can create employee accounts / Employee IDs.
4. **Time reduced to 3–4 weeks** — see the revised [roadmap](08-roadmap.md).

## Changes requested by the project owner (step 2)
1. **Colourful design** — see [doc 09](09-ui-design-guide.md).
2. **Dashboard with basic modules only:** Administration, Masters, Inventory, Procurement, Reports.
3. **Simple passwords for now:** one default password (set in `.env`), minimum 8 characters, no forced change at first login (passwords are still stored hashed). Recorded as an accepted development risk (doc 06, SEC-05).
4. **Documentation of every step** ([doc 10](10-development-log.md)) and the project on **GitHub**.

## Decisions (approved)

| ID | Decision | Outcome |
|---|---|---|
| D1 | API framework | Django REST Framework (small API, built in week 3) |
| D2 | How roles are stored | Custom User model with `employee_id` login and a `role` field |
| D3 | Locations | One warehouse |
| D4 | Quantities | Whole numbers only |
| D5 | Stock valuation | Standard cost (the product's `cost_price`) |
| D6 | Separation of duties | Managers cannot approve their own POs. **Administrators are exempt** (owner asked for full admin access). |
| D7 | Test runner | pytest + pytest-django |
| D8 | Over-delivery | Rejected — cannot receive more than ordered |
| D9 | CI | Dropped (local test runs only) |

Assumptions A-1…A-6 in [doc 04](04-business-workflows-and-rules.md#4-assumptions-please-confirm-or-correct) are used as written (single warehouse, currency BDT, time zone Asia/Dhaka) until the owner says otherwise.

## Development environment
- Python 3.13 (installed with `uv`), Django 5.2 LTS.
- PostgreSQL 17 running in Docker (`docker compose up -d db`).
- See the project [README](../README.md) for setup and run instructions.
