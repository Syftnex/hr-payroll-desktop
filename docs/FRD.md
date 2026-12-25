# Syftnex HR Payroll
## Functional Requirements Specification (FRS)

**Version 1.0 | Proposed scope for product and engineering review | 20 December 2026**

This document defines the proposed functional scope for a free, single-computer, self-hosted desktop edition of Syftnex HR & Payroll. The application is intended to run locally on one computer, store business data on that computer, and support core HR and payroll work without an internet connection.

> **Status:** Proposed v1 requirements for product-owner and engineering review. Limits and edition boundaries below are recommendations, not previously confirmed commercial commitments.

## 1. Product definition

Free HR Payroll is a single-computer, offline-first installation for a small business. It uses the existing React frontend and Python backend where practical, packaged as a desktop application. It is not a LAN server or a self-hosted multi-user network edition.

### 1.1 Product principles
- **Local-first:** Core workflows must work without internet access. Employee, attendance, leave, payroll, payslip, reporting, backup and restore data remain local.
- **Single-computer scope:** This edition is for one computer only. It is not a LAN server, multi-computer installation, hosted service or remote-access product.
- **Reuse the existing product:** Reuse the existing React frontend and Python business logic wherever practical. Add a desktop shell and local deployment adapters rather than maintaining a separate product fork.
- **Useful free edition:** The free edition must support a complete small-business workflow: employee records, attendance, leave, basic monthly payroll and payslips.
- **Safe upgrade path:** Customers must be able to back up and export their data. Paid SaaS features must not be used to block access to existing local records or exports.

### 1.2 Proposed product assumptions

| Area | Proposed assumption |
|---|---|
| Deployment | Packaged desktop application with a locally running Python backend and React interface. |
| Data location | Database and uploaded files are stored on the same computer. No cloud database or cloud file storage is required. |
| Company limit | One company/legal entity per installation. |
| Employee limit | Proposed limit: up to 10 active employees. Archived employee records remain viewable and do not count as active employees. |
| Concurrency | One computer and one local application instance. No LAN access or simultaneous multi-computer use. |
| Market defaults | Pakistan-oriented defaults: PKR currency, Asia/Karachi time zone and configurable local date formats. These defaults must remain configurable where appropriate. |
| Free licence | No mandatory online activation, subscription check or time-limited trial. Final distribution and licence terms require product-owner approval. |
| Platform | Initial operating-system target is still to be confirmed. Windows 10/11 64-bit is a practical first-release candidate, not a locked requirement in this document. |

## 2. User roles

| Role | Responsibilities |
|---|---|
| Administrator / Owner | Sets up the company, manages employee records, attendance, leave, salary settings, payroll, users if enabled, backups and restores. |
| HR / Payroll Operator | Optional second local account in v1. If included, can maintain employee and attendance records and prepare payroll, but cannot change installation, restore data or manage the administrator account. |

## 3. Functional requirements

Priority: **Must** = required for v1 release; **Should** = recommended for v1 if effort allows.

### A. Installation and desktop application

| ID | Functional requirement | Priority |
|---|---|---|
| FR-INS-001 | The product shall be distributed as a desktop installer for each supported operating system. The installer shall include the required application runtime so the customer does not need to install Python, Node.js, a browser or a database server manually. | Must |
| FR-INS-002 | On first launch, the application shall show a setup wizard to create the local administrator account, enter the company profile, confirm currency and time-zone defaults, and choose or confirm the local data directory. | Must |
| FR-INS-003 | The application shall create and manage its local database, file-storage directory, logs and backup directory. These paths shall be documented and must not be placed inside a temporary installation folder. | Must |
| FR-INS-004 | The desktop shell shall start the bundled Python backend, wait for a successful health check, and then load the React interface. If the backend fails to start, the application shall show a useful error and recovery instructions. | Must |
| FR-INS-005 | The desktop shell shall stop the local backend safely when the application closes and shall prevent accidental duplicate backend instances. | Must |
| FR-INS-006 | The local API shall bind to loopback only (127.0.0.1 or an equivalent local IPC mechanism). The application shall not expose the backend or database to the LAN by default. | Must |
| FR-INS-007 | The application shall provide a desktop shortcut and a normal application launch experience. Customers shall not need to type a localhost URL or use a terminal for routine use. | Must |

### B. Company setup and local access

| ID | Functional requirement | Priority |
|---|---|---|
| FR-CMP-001 | The installation shall support one company profile containing company name, address, contact details, logo (optional), currency, time zone, payroll period and default working-week settings. | Must |
| FR-CMP-002 | The application shall allow an administrator to edit company settings. Changes to currency or payroll settings shall not silently rewrite previously finalized payroll records. | Must |
| FR-AUTH-001 | The application shall require a local administrator login before displaying employee, attendance, leave or payroll information. | Must |
| FR-AUTH-002 | Passwords shall be stored using an appropriate password-hashing algorithm; plaintext passwords shall never be stored in application tables, logs or backups as readable values. | Must |
| FR-AUTH-003 | The administrator shall be able to lock or log out of the application. The application should automatically lock after a configurable period of inactivity. | Should |
| FR-AUTH-004 | If a second local HR/Payroll Operator account is implemented in v1, its permissions shall be predefined and shall not include application configuration, restore, or administrator management. | Should |

### C. Employee management

| ID | Functional requirement | Priority |
|---|---|---|
| FR-EMP-001 | The user shall be able to create, view, edit, search, filter and archive employee records. | Must |
| FR-EMP-002 | Each employee shall have a unique employee code. The application shall generate a code automatically and allow an administrator to edit it before saving, subject to uniqueness validation. | Must |
| FR-EMP-003 | An employee profile shall support, at minimum: name, employee code, phone or email (optional), joining date, department, designation, employment status, salary basis and basic compensation details. CNIC, address, bank details and emergency contact shall be optional fields. | Must |
| FR-EMP-004 | The application shall support Active and Archived employee status. Archiving an employee shall preserve their historical attendance, leave, payroll and payslip records. | Must |
| FR-EMP-005 | The free edition shall allow no more than 10 active employees. The limit shall be enforced by the backend, not only by hiding or disabling frontend controls. Archived employees shall not count toward the active limit. | Must |
| FR-EMP-006 | When the active employee limit is reached, the application shall explain the limit and offer the user an upgrade/information path. It shall not delete, hide or make existing employee records inaccessible. | Must |
| FR-EMP-007 | The user shall be able to export employee data to a documented CSV format. A basic CSV import may be provided with row-level validation and an import preview. | Should |

### D. Attendance management

| ID | Functional requirement | Priority |
|---|---|---|
| FR-ATT-001 | The user shall be able to record daily attendance for active employees using at least Present, Absent, Half Day, Leave and Holiday statuses. | Must |
| FR-ATT-002 | The user shall be able to mark attendance for multiple employees in one operation and then correct individual records before saving. | Must |
| FR-ATT-003 | The application shall prevent duplicate attendance entries for the same employee and date unless the product explicitly supports multiple shifts in a later edition. | Must |
| FR-ATT-004 | The user shall be able to edit an attendance record and provide a reason for a correction. The application shall retain an audit entry for changes to saved attendance. | Must |
| FR-ATT-005 | The application shall provide daily and monthly attendance views and summaries by employee. | Must |
| FR-ATT-006 | The application shall support company working days, weekly holidays and manually entered public/company holidays. | Must |
| FR-ATT-007 | Attendance shall be available without biometric devices, internet services or external attendance APIs. Biometric integration is outside the free edition scope. | Must |

### E. Leave management

| ID | Functional requirement | Priority |
|---|---|---|
| FR-LEV-001 | The administrator shall be able to configure basic leave categories, such as Annual, Casual, Sick and Unpaid, including whether each category is paid or unpaid. | Must |
| FR-LEV-002 | The user shall be able to record a leave request or leave entry for an employee with start date, end date, leave type, days and notes. | Must |
| FR-LEV-003 | The application shall support Pending, Approved and Rejected leave statuses. An authorized local user shall be able to approve or reject a recorded request. | Must |
| FR-LEV-004 | The application shall validate date ranges and warn about overlapping leave entries for the same employee. | Must |
| FR-LEV-005 | The application shall provide a basic leave summary by employee and leave category. Approved unpaid leave shall be available to the payroll calculation as an input. | Must |

### F. Basic payroll

| ID | Functional requirement | Priority |
|---|---|---|
| FR-PAY-001 | The user shall be able to maintain a salary structure for each employee, including basic salary and configurable earning and deduction components. | Must |
| FR-PAY-002 | The application shall support monthly payroll periods in v1. Other pay frequencies may be considered later. | Must |
| FR-PAY-003 | The user shall be able to create a payroll run for a selected month and review the employees and salary inputs included in that run. | Must |
| FR-PAY-004 | The payroll calculation shall show gross earnings, each deduction, total deductions and net payable separately for every employee. | Must |
| FR-PAY-005 | The application shall allow authorized users to enter one-time additions and deductions for a payroll run, with a description and amount. | Must |
| FR-PAY-006 | The application may calculate an unpaid-absence deduction using a company-configured divisor/rule. The divisor and calculation method shall be visible and editable before payroll is finalized. | Should |
| FR-PAY-007 | Before finalization, the application shall show a payroll preview and flag missing salary data, duplicate runs, invalid amounts or unresolved attendance/leave inputs. | Must |
| FR-PAY-008 | The user shall explicitly confirm before finalizing a payroll run. A finalized run shall become read-only; corrections shall be made through a clearly recorded adjustment or reversal workflow. | Must |
| FR-PAY-009 | The application shall preserve payroll history by employee and pay period, including the calculation inputs and final net amount used at the time of finalization. | Must |
| FR-PAY-010 | The user shall be able to mark payroll as Paid or Unpaid and record a payment date and optional payment reference. The application shall not initiate bank transfers. | Must |
| FR-PAY-011 | The free edition shall provide configurable/manual deductions. Automated FBR income-tax, EOBI, PESSI/SESSI or other statutory calculations shall not be advertised as compliant unless separately implemented, verified and maintained against applicable rules. | Must |

### G. Payslips and reports

| ID | Functional requirement | Priority |
|---|---|---|
| FR-OUT-001 | The application shall generate a printable/downloadable PDF payslip for an employee in a finalized payroll run. | Must |
| FR-OUT-002 | A payslip shall identify the company, employee, employee code, pay period, earnings, deductions and net payable amount. | Must |
| FR-OUT-003 | The application shall provide an employee register, monthly attendance summary, leave summary and monthly payroll register. | Must |
| FR-OUT-004 | Reports shall support filtering by month, employee and relevant status where applicable. | Should |
| FR-OUT-005 | The user shall be able to print or export supported reports to PDF and CSV. Exported reports shall reflect the currently selected filters. | Must |

### H. Data ownership, backup and restore

| ID | Functional requirement | Priority |
|---|---|---|
| FR-DATA-001 | All operational data shall be stored locally on the customer computer. The free edition shall not require a cloud database or cloud file-storage account. | Must |
| FR-DATA-002 | The application shall allow the user to create a full backup containing the database and required uploaded files/documents. | Must |
| FR-DATA-003 | The application shall support scheduled or prompted local backups and allow the user to select an external folder or removable drive as a backup destination. | Must |
| FR-DATA-004 | The application shall support restore from a valid backup. Before replacing current data, it shall create or request a safety backup and show a clear confirmation. | Must |
| FR-DATA-005 | Backup files shall be integrity-checked. Encrypted backup archives should be supported, with the encryption passphrase supplied by the user and never recoverable by Syftnex. | Should |
| FR-DATA-006 | The user shall be able to export business data in documented, usable formats. The application shall not require a paid subscription to export customer-owned records. | Must |
| FR-DATA-007 | The application shall validate imported backup files and reject corrupted or incompatible files without damaging the current installation data. | Must |

### I. Offline operation, updates and edition controls

| ID | Functional requirement | Priority |
|---|---|---|
| FR-OFF-001 | All core workflows in this specification shall work without an internet connection after installation. | Must |
| FR-OFF-002 | The application shall not require online account sign-in, online license verification, cloud callbacks or recurring activation checks to continue using the free edition. | Must |
| FR-OFF-003 | Analytics, telemetry, crash uploads, cloud sync, email, SMS, WhatsApp, remote access and external API calls shall be disabled by default. Any future optional outbound feature shall require explicit user configuration and consent. | Must |
| FR-UPD-001 | The application shall support manual installation of signed updates. Checking for or downloading updates may use the internet, but normal application use shall not depend on an update service. | Must |
| FR-UPD-002 | Before a software update or database schema migration, the application shall create or require a verified backup. | Must |
| FR-UPD-003 | If an update or migration fails, the application shall show a recoverable error and preserve the pre-update backup. It shall not silently delete or reset customer data. | Must |
| FR-ED-001 | The free edition shall enforce the one-company and 10-active-employee limits in backend business logic. | Must |
| FR-ED-002 | The application shall identify itself clearly as free HR Payroll and provide an upgrade-information screen without blocking access to existing local data. | Should |

## 4. Free edition boundaries

| Area | Scope |
|---|---|
| Included in free HR Payroll | Single company; one computer; offline core use; employee records; attendance; basic leave; basic monthly payroll; payslips; essential reports; local backup/restore; data export. |
| Not included in Free v1 | LAN/multi-computer access; multiple companies or branches; cloud hosting; remote/mobile access; cloud sync; biometric device integration; SMS/WhatsApp/email delivery; bank transfer integration; API access; advanced analytics; recruitment; performance management; training; benefits administration; advanced loans/advances; SSO; managed backups or priority support. |
| Compliance boundary | No claim of automatic Pakistan statutory payroll compliance until every applicable calculation and reporting requirement is implemented, tested and maintained. |
| No data lock-in | The free edition may limit active employee count and advanced modules, but it must not block backup, restore, payslip history or export of customer-owned data. |

## 5. Key user workflows

| Workflow | Expected steps |
|---|---|
| First-time setup | Install app -> create local administrator -> enter company settings -> configure working days -> add first employee -> create salary structure. |
| Monthly payroll | Review attendance and approved unpaid leave -> open monthly payroll -> review calculation inputs -> resolve warnings -> preview -> finalize -> generate payslips -> mark payment status. |
| Backup and recovery | Create backup -> save to a different drive or removable media -> verify backup -> restore through guided flow when required. |
| Employee limit reached | When 10 active employees exist, block creation/reactivation of another active employee -> explain the limit -> preserve existing data -> show upgrade information. Archiving an employee must not delete their history. |

## 6. Release acceptance checklist
- [ ] A clean supported computer can install and launch the application without the customer manually installing Python, Node.js, a database server or configuring a browser.
- [ ] After installation, the user can disconnect the internet and complete employee, attendance, leave, monthly payroll, payslip, reporting, backup and restore workflows.
- [ ] The application stores operational data and uploaded documents on the same computer and continues to show the same data after restart.
- [ ] The 10-active-employee limit is enforced by backend endpoints as well as the user interface; archived employee history remains accessible.
- [ ] The local API/database is not reachable from another computer on the LAN in the default free HR Payroll configuration.
- [ ] A finalized payroll run cannot be silently edited; a correction leaves a traceable adjustment/reversal history.
- [ ] A backup can be restored into a clean installation and reproduces the expected company, employee, attendance, leave, payroll and document records.
- [ ] The application does not transmit employee or payroll data to Syftnex or any third party in the default offline configuration.
- [ ] An update creates a verified backup before migration and does not proceed destructively when the backup or migration check fails.

## 7. Decisions to confirm before implementation

| Decision | Recommendation / question |
|---|---|
| Initial operating systems | Confirm Windows-only first release or Windows + Ubuntu. Recommended: start with one OS and add the second after installer and update testing. |
| Database engine | Audit current Python ORM, SQL queries, transactions and migrations before selecting SQLite or bundling the current database engine locally. |
| Employee limit | Validate 10 active employees with prospective users. A different cap can be selected before development without changing the requirement structure. |
| Local user roles | Decide whether v1 includes only one administrator account or also a restricted HR/Payroll Operator account. |
| Attendance granularity | Confirm whether v1 needs only daily statuses or also check-in/check-out times, shifts and overtime. The baseline scope uses daily statuses. |
| Payroll rules | Confirm which salary calculation rules are already implemented and tested. Keep statutory calculations out of marketing claims until verified. |
| Distribution licence | Confirm whether the free edition is free-to-use proprietary software or open source, and define redistribution and commercial-use terms. |
| Paid conversion path | Decide how customers will migrate local records into the existing SaaS, including supported import format and mapping validation. |

## 8. Implementation guidance

- Keep one shared business-logic codebase where possible; isolate deployment-specific concerns behind adapters/configuration.
- Package the Python backend with the desktop app; do not require customers to install Python, Node.js or a database manually.
- Bind the local backend to loopback only. Do not expose a LAN listener in this single-computer edition.
- Treat the active employee limit as a server-side entitlement/business rule. Do not implement it only as a disabled UI button.
- Keep backup, restore and export available in the free edition.
- Build a repeatable installer, update and database-migration test for every supported operating system.
- Do not start implementation of a second database engine until the current Python data-access layer has been audited.

---

**Document owner:** Syftnex Product / Engineering  
**Document type:** Functional Requirements Specification  
**Edition:** Free HR Payroll, single-computer and offline-first
