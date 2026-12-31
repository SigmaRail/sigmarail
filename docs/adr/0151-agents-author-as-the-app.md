# 0151. Agents' commits and GitHub work are authored by the `sigmarail` App

- **Status:** Accepted (2026-12-27, [#1591](https://github.com/SigmaRail/sigmarail/pull/1591)), on the owner's decision ([#1590](https://github.com/SigmaRail/sigmarail/issues/1590)); amended by the owner 2026-12-28: until rule 2's job is built, a cloud session works as the person who started it ([#1600](https://github.com/SigmaRail/sigmarail/issues/1600)); amended by the owner 2026-12-30: commits under the owner's name pass rule 7's check; refines [0085](0085-standing-team-and-live-review.md) rule 7
- **Date:** 2026-12-27
- **Context doc:** `AGENTS.md`, "Hard rules"
- **Need:** the owner, 2026-12-27, on [#1590](https://github.com/SigmaRail/sigmarail/issues/1590): "every agent commit, branch, pull request, issue and comment is authored by sigmarail[bot], cloud sessions included."
- **Cost:** no table, rows or populate time. One session hook, one CI job, one Actions workflow, one environment and a second App key to look after.

## Decision

1. **On the workstation,** the session hook sets `GIT_AUTHOR_*` and `GIT_COMMITTER_*` to `sigmarail[bot] <374387117+sigmarail[bot]@users.noreply.github.com>` in the session's environment. Git config is not changed, so a person's own terminal still commits as that person.
2. **A cloud session hands its work to one Actions job.** It can sign in to GitHub only as the owner, so it does two things there: push `cloud/<branch>`, and start the job by `workflow_dispatch` with the branch, title and body. Issues and comments go through the same job. If a cloud session can't start it, `workflow_run` does. Until the job works, a cloud session uses GitHub as the person who started it.
3. **The job** re-authors the commits that aren't on `main`, without co-author, "Generated with" or session lines. It pushes them to `<branch>`, opens the pull request or updates the one it opened, and deletes `cloud/<branch>`. It never merges, never forces a push and never pushes to `main`.
4. **The job treats everything it is handed as untrusted.** It runs only `main`'s copy of its own code, and reads the cloud branch as git data: no checkout, build or hook from it. Inputs arrive as environment variables, never inside shell text, and branch names must match a strict pattern.
5. **Its key is a second App key** in an Actions environment limited to `main`, with administrators unable to bypass that limit. Only the step that makes the token sees the key. The token covers this repository's contents, pull requests and issues, and not its workflows.
6. **If `workflow_run` is used,** the job goes on only when the run that started it was a `push`, in this repository, to a `cloud/` branch, and succeeded. It would otherwise also start for a fork's pull request, with the key within reach.
7. **`ci-ok` checks who wrote a pull request.** One opened by the App passes only if the App or the owner (by user id) is the author of every commit and no message has a co-author line. The owner is allowed because a cloud session commits as them. GitHub may be the committer. A person's own passes, a cloud session's included until the job is built. A manual CI run has no pull request to check, so it reports as `ci-ok (manual run)`, which `main` doesn't accept.
8. **Past commits stay as they are.** The check skips pull requests numbered at or below one fixed number, the newest when it merges. Commits already on them are not rewritten.

## Why

History should show which work was an agent's and which was the owner's. Today both carry the owner's name.

Rejected:
- **The App's key in the cloud session:** any code the session runs could read it. In the job, no branch can.
- **Git config on the workstation:** it would also rename the owner's own commits.
- **A repository secret:** a workflow on any branch could read it.
- **Rewriting the open branches:** it needs forced pushes and new reviews, and the owner asked to leave past commits alone.

**Where this is weak.** The check catches mistakes, not intent: a pull request can edit the check that judges it, a commit's author can be typed by hand, and an agent's pull request under the owner's login looks like the owner's, which every cloud session's does for now. The second key can do all the first can, on every repository the App is installed on; it only lets one be revoked without the other. "Never merges" is the job's code, not a GitHub limit; `main` stays behind `ci-ok`.

## Consequences

- **0085 rule 7 is refined:** the Lead opens each goal's draft pull request, except a cloud session's, which the session opens itself for now and the job opens once it works. Only the Lead pushes, except a cloud session's push of its own branch (rule 2). The Lead still reviews and merges it ([0048](0048-merge-on-green-and-lead-acceptance.md)). [0133](0133-work-folder-staging-channel.md) is unchanged: a cloud branch never writes to staging.
- `AGENTS.md` says "never with a person's login". The one exception is a cloud session: all its GitHub work for now, and only rule 2's push and job start once the job works.
- A cloud session can't change `.github/workflows/`; a workstation agent makes that change.
- "Update branch" clicked by a person adds a commit in that person's name, so agents merge `main` in from the workstation or through the job.
- #1591 builds rules 1, 7 and 8. The cloud-session issue builds the rest, starting with a trial of the job start.
