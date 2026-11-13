---
description: Reconcile the roadmap with real progress and regenerate ROADMAP.md
---

Sync the LuminaVideo roadmap following CLAUDE.md. Extra instructions (optional): $ARGUMENTS

## Steps

1. **Pull current state**
   - Milestones: `gh api repos/{owner}/{repo}/milestones?state=all`
   - Roadmap issues: `gh issue list --state all --limit 500 --json number,title,state,milestone,labels,closedAt`
   - Recent work: `git fetch origin && git log origin/main --since="2 weeks ago" --oneline`
   - What is really built: refresh a code graph of origin/main and use it to check open issues, as CLAUDE.md describes

2. **Reconcile** and report to me before changing anything:
   - Issues that look done in the code/commits but are still open
   - Issues past their target date that are still open → suggest `status:at-risk`
   - Milestones whose open issues can't plausibly finish by the due date
   - Open issues without a milestone or workstream label, and milestones without a due date
   - Apply the changes I approve. Apply anything in the extra instructions above directly (e.g. "push M3 back two weeks"), but confirm moves over one week as CLAUDE.md requires.

3. **Regenerate `ROADMAP.md`** with exactly these sections:
   - `Last synced: YYYY-MM-DD`
   - A Mermaid Gantt chart:
     ```mermaid
     gantt
       title LuminaVideo Roadmap
       dateFormat YYYY-MM-DD
       axisFormat %b %d
       todayMarker on
       section Stage 1 – Orchestration layer
       Provider fallback (#12) :done, i12, 2026-11-03, 2026-11-14
       Cost routing (#13)      :active, i13, 2026-11-10, 2026-11-28
       Stage 1 due             :milestone, s1, 2026-11-30, 0d
     ```
     One `section` per dated milestone in due-date order; milestones with no due date stay out of the chart and go in the table as "no date". A task bar runs from its `Start:` line in the issue body to its `Target:` line, or from the day it was opened to the milestone's due date when they are missing. Task status: closed → `done`, open and started → `active`, `status:at-risk` or overdue → `crit`. End each section with a `milestone` marker at the due date. (The dates above are only a format example.)
   - A table: Milestone | Due | Progress (closed/total, %) | Status (on track / at risk / done)
   - "At risk" and "Blocked" lists linking the issues.

4. **Finish**
   - Show me a 3–5 line summary of what changed.
   - Commit with `docs: sync roadmap (YYYY-MM-DD)`. Don't push unless I ask.