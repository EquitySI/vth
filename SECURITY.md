# Security Policy

## Supported versions

Only the latest release gets security fixes. A fix lands on the main branch first and ships in
the next release; older releases are not patched. Before you report, check that the problem is
still present in the latest release or on the main branch.

## Reporting a vulnerability

Report privately; do not open a public issue, pull request or discussion about it.

1. Open the repository's **Security** tab.
2. Choose **Report a vulnerability**.
3. Fill in the form and submit it.

Only the maintainers and you can see the report. If the **Report a vulnerability** button is
not shown, private reporting is not turned on for this copy of the repository, and this policy
names no other channel. Do not post anything about the problem in public.

## What to include

- The affected component (for example the Rust core, the Python package, the `pbt` CLI, the
  server, or the web, desktop or mobile app) and the version or commit.
- What an attacker can do, and what they need first (local access, a network position, a
  crafted alpha or data file, valid credentials).
- Steps to reproduce: the smallest input, command or request that shows the problem.
- What you expected to happen and what happened instead.
- Any fix or mitigation you suggest.

Do not include real credentials, API keys or account data in the report. Use made-up values.

## What happens next

1. A maintainer acknowledges the report in its private advisory.
2. We confirm the problem, judge its impact and agree with you on a disclosure date.
3. We prepare the fix in a temporary private fork linked to the advisory, then merge it and
   publish a release.
4. We publish the advisory with the fixed version and credit you, unless you ask us not to.

Please keep the details private until the advisory is published.
