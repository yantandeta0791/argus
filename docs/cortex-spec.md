# Cortex · Governed trade review

## Problem Statement

A retail director needs to know whether a promotion earned more. Separate reports can disagree, and granting every reviewer access to underlying orders and journals is excessive.

## Solution

Start with a read-only, single-operator review of a synthetic two-week joint release. Show the calculation, evidence and limits of the conclusion. Keep the demonstration usable offline and offer opt-in nonproduction checks against Azure Databricks and Azure OpenAI.

## User Stories

1. As a director, I want sales and profit compared in CAD so I can spot diverging trends.
2. As a controller, I want a margin bridge so I can reproduce the change.
3. As a planner, I want availability compared in percentage points so I can investigate stockouts.
4. As an analyst, I want the grain and release version so I can reconcile reports.
5. As a French-speaking reviewer, I want equivalent questions to yield the same numbers.
6. As an associate, I want operational figures without sensitive financial details.
7. As a steward, I want incomplete or duplicate releases withheld so incorrect comparisons stop.
8. As a publisher, I want withdrawal to block delivery even when a query is running.
9. As an auditor, I want a decision reference without question bodies or credentials.
10. As an operator, I want a local browser demo that requires no cloud account.
11. As an evaluator, I want the same synthetic SQL run on a test warehouse.
12. As a platform owner, I want optional model-assisted routing with no model-authored figures.
13. As a report owner, I want Power BI permissions preserved when a measure is onboarded.
14. As a document owner, I want source revocations respected across search and citations.
15. As a sponsor, I want measurable readiness gates before further rollout.
16. As a security reviewer, I want shared access blocked pending live identity validation.

## Implementation Decisions

- A process represents one fixed audience. Cortex checks fixed role and tool grants before retrieval. No role, source identifier, URL or SQL comes from the request.
- The browser and HTTP interface use a reviewed synthetic release. Compare two fiscal weeks at a single region, channel and category. Use decimal arithmetic and preserve undefined rates.
- A regional model may select a supported intent only. Unavailable cloud evidence fails closed. No cloud credentials enter the browser.
- Authoritative enterprise sources, delegated identity and multi-user hosting require their own acceptance work.

## Testing Decisions

Exercise the public HTTP request and response, including the browser entry point, using native Rust HTTP tests and the browser walkthrough. Test remote connections at their process or HTTP boundary with no live credentials. Use an independent worked example of +10% sales, −14,000 CAD profit, −400 basis points and +4 percentage points of stockouts. Exercise denial, withdrawal and invalid evidence alongside success.

## Out of Scope

The first runnable increment excludes production data, network deployment, arbitrary SQL, autonomous writes, native report ingestion and organization-wide search.

## Further Notes

Only synthetic fixtures may be used. Later tickets are separate gates for real identity, releases, reporting, search and recovery. A successful local run grants no production approval.
