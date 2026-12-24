# OpportunityOS — Phase 7A Global Source Inventory

**Research Date:** 2026-12-25  
**Scope:** Verified official APIs, public feeds, datasets, and non-feasible leads across global regions and the 15 canonical OpportunityOS categories.  
**Rules:** No websites were scraped. `robots.txt` alone is never treated as permission. Undocumented endpoints are never classified as official APIs.

---

## Existing Implemented Sources (Baseline — Phases 2B)

| Source | Region | Categories | Status | Auth | Official Endpoint / Docs |
| --- | --- | --- | --- | --- | --- |
| **Grants.gov (`search2` + `fetchOpportunity`)** | United States | `grant`, `research_program` | **Implemented (Confirmed Public API)** | None | `https://api.grants.gov/v1/api/search2` / `https://www.grants.gov/` |
| **EU Funding & Tenders (SEDIA Search API)** | Europe | `grant`, `funding`, `research_program` | **Implemented (Portal Gateway — schema drift risk)** | Query `apiKey=SEDIA` | `https://api.tech.ec.europa.eu/search-api/prod/rest/search` |
| **USAJOBS Search API** | United States | `internship`, `fellowship` (student-scoped) | **Implemented (Auth Required)** | `Authorization-Key` + `User-Agent` email | `https://data.usajobs.gov/api/search` / `https://developer.usajobs.gov/` |
| **RSS/Atom Connector** | Global (source-dependent) | Configurable | **Implemented (Confirmed Public Feed)** | None | Generic RSS 2.0 / Atom 1.0 |
| **Generic JSON Feed Connector** | Global (source-dependent) | Configurable | **Implemented (Configurable)** | None / env | Explicit dot-path field mapping |

---

## Newly Researched Candidate Sources

### 1. Confirmed Public APIs / Auth-Required Official APIs (Feasible)

| Source Name | Authority | Region / Scope | Primary Categories | Access Classification | Auth | Official Docs / Endpoint | Languages | Notes & Limits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **ReliefWeb API v2 (`/v2/training`)** | UN OCHA (Multilateral) | Global (strong Africa, Asia, Middle East, LatAm) | `course`, `conference`, `fellowship` | **Confirmed Official API (Appname Required)** | Approved `appname` query param (free) | `https://api.reliefweb.int/v2/training` · Swagger: `https://api.reliefweb.int/v2/swagger/api` | Multilingual (`training_language` field) | Returns live open calls (`dates.registration_deadline`, `cost: free\|fee-based`, `format: online\|on-site`). |
| **ReliefWeb API v2 (`/v2/jobs`)** | UN OCHA (Multilateral) | Global | `internship`, `volunteering`, `fellowship` | **Confirmed Official API (Appname Required)** | Approved `appname` query param (free) | `https://api.reliefweb.int/v2/jobs` · Swagger: `https://api.reliefweb.int/v2/swagger/api` | Primarily `en`, some `fr`/`es` | Filter by `job_type` (internship/consultancy/volunteer) — do **not** ingest all general humanitarian jobs. |
| **UN Volunteers (UNV) Open API** | UNV (Multilateral) | Global | `volunteering`, `exchange_program` | **Authentication Required (Official API)** | Free signup on UNV developer portal | `https://apidata.unv.org/` | Primarily `en`, `fr`, `es` | Dedicated official API for global volunteer assignments. |
| **UKRI Gateway to Research (GtR) API v3** | UK Research & Innovation | United Kingdom (Europe) | `research_program`, `grant`, `funding` | **Confirmed Public API** | **None** | `https://gtr.ukri.org/api/v3/awards` · Swagger: `https://gtr.ukri.org/swagger` | `en` | Open Government Licence. Best for research intelligence & funded programs (verify open-call vs. awarded status!). |
| **World Bank Projects & Operations API v2** | World Bank (Multilateral) | Global (strong developing economies) | `grant`, `funding` | **Confirmed Public API** | **None** | `https://search.worldbank.org/api/v2/projects?format=json` | `en` (some multilingual metadata) | Returns `grantamt`, `idacommamt`, `boardapprovaldate`. Track active/pipeline vs. closed clearly. |
| **OpenAlex API (`/awards`, `/funders`, `/institutions`)** | OpenAlex (Open Scholarly Graph) | Global | `research_program`, `grant` | **Confirmed Public API** | Optional free API key (recommended for dedicated quota) | `https://api.openalex.org/awards` · `https://api.openalex.org/funders` | Multilingual titles | Covers awarded grants globally (Crossref/NIH/KAKEN/Europe PMC). **Historical/awarded data**, not live application deadlines. |
| **NSF Award Search API** | U.S. National Science Foundation | United States | `research_program`, `grant` | **Confirmed Public API** | **None** | `https://www.nsf.gov/open/` | `en` | Keyless JSON; primarily **awarded** research grants (useful for funder/program intelligence). |

### 2. Official Open Data Portals (Historical / Dataset-Oriented)

| Source Name | Authority | Region | Categories | Access Classification | Auth | Official Docs | Caveats |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **India Open Gov Data (`data.gov.in`)** | NIC / MeitY (India) | South Asia (India) | `scholarship`, `grant` | **Public Dataset / Auth Required** | Free API key (`api-key`) | `https://data.gov.in/` · `https://api.data.gov.in/resource/{resource_id}` | Datasets are mostly **disbursement statistics**, not live student application calls. |
| **Canada Open Gov Grants & Contributions (CKAN)** | Government of Canada | North America (Canada) | `grant`, `funding` | **Public Dataset / API (1,000 row cap)** | None | `https://open.canada.ca/data/api/action/package_search` | Proactive disclosure of **awarded** agreements, not open calls. |

### 3. Confirmed NOT Currently Feasible (No Official Public API / Do Not Scrape)

| Platform | Region | Target Categories | Classification | Official Reason |
| --- | --- | --- | --- | --- |
| **Devpost** | Global | `hackathon`, `competition` | **Not currently feasible** | No official public developer API or RSS feed; ToS strictly regulates automated scraping. |
| **MLH (Major League Hacking)** | Global | `hackathon`, `developer_program` | **Research lead only** | No official public cross-platform developer API or RSS documentation identified. |
| **Google Summer of Code (GSoC)** | Global | `developer_program`, `internship`, `volunteering` | **Research lead only** | No live public REST API or official RSS feed (annual archive site only). |
| **DAAD Scholarship Database** | Germany / Global | `scholarship`, `exchange_program`, `fellowship` | **Not currently feasible** | No official public REST/JSON API or RSS feed (internal endpoints are undocumented & restricted). |
| **Australia GrantConnect (`grants.gov.au`)** | Oceania (Australia) | `grant`, `funding` | **Not currently feasible (API)** | No public REST API; offers manual web search & spreadsheet exports only. |
| **UNESCO Careers** | Global | `internship`, `fellowship` | **Research lead only** | No advertised public developer REST API for automated retrieval. |
| **UNDP Jobs (`jobs.undp.org`)** | Global | `internship`, `fellowship`, `volunteering` | **Research lead only** | No official documented REST API (third-party aggregators exist but require separate license/ToS review). |

> **Important Distinction:** OpportunityOS must never silently classify awarded-grant datasets (OpenAlex, NSF Awards, UKRI GtR, Canada Gs&Cs) as *open applications with deadlines*. Unknown application deadlines must remain `NULL`.
