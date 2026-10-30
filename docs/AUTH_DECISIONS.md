# Profit Centres sign-in: decisions needed (D1–D8)

**For:** Sir Nicko (architecture, identity), Wayne (infrastructure, security), Finance (Suzyn) and Paul.
**From:** Reil Jake Engaña, 2026-10-30. **Status:** proposals. Nothing below has been switched on.

## What already exists

The code to let people (and AI agents) read Profit Centres safely is built and tested locally:
- a person signs in with an identity provider and gets a token;
- the Profit Centres server checks that token, looks up who it belongs to in a table of approved identities, and reads their roles from the database;
- each request can only read, and row-level security still limits what each person sees.

It runs on test databases only. **To use it on Supabase DEV, and later with real people, these eight decisions are needed.** Each one has a recommendation, but the decision belongs to the owner named.

| # | Decision | Owner | Blocks |
|---|---|---|---|
| D1 | Which sign-in tokens we trust | Sir Nicko, Wayne | Everything below |
| D2 | Whether we share sign-in with Fiscus | Sir Nicko | D1, D7 |
| D3 | Who may approve a person's access, and on what evidence | Finance, Wayne | Any real user |
| D4 | Approving the server's database login and where its password lives | Wayne, Sir Nicko | DEV runbook step 4 |
| D5 | Applying migration 0012 to Supabase DEV | Reil Jake, with Sir Nicko | DEV runbook step 2 |
| D6 | What each role may read | Finance (Suzyn), Paul | Any real user |
| D7 | How AI agents use the MCP server | Sir Nicko | MCP beyond testing |
| D8 | Where the API runs, with TLS and rate limits | Wayne | Anything beyond one laptop |

---

## D1. Which sign-in tokens we trust

**Question:** do we accept Microsoft Entra ID access tokens directly, or Supabase Auth tokens (with Entra as the provider behind Supabase)?

| | Entra ID directly | Supabase Auth, Entra behind it |
|---|---|---|
| Who issues the token | Microsoft, for a Profit Centres API app registration | Supabase, after the person signs in with Microsoft |
| Fits Geidi's existing sign-in | Yes, same as Microsoft 365 | Yes, one step removed |
| Settings needed | Issuer `https://login.microsoftonline.com/<tenant>/v2.0`, keys from `…/discovery/v2.0/keys`, audience = the API registration, tenant ID check | Issuer `https://<project>.supabase.co/auth/v1`, keys from `…/auth/v1/.well-known/jwks.json`, audience `authenticated` |
| Catch | The API registration must issue v2 tokens (`accessTokenAcceptedVersion: 2`). Token lifetimes follow Entra policy (about an hour) | The project must use the new asymmetric signing keys: **the code refuses the legacy shared-secret (HS256) tokens on purpose.** The audience `authenticated` is shared by every app on that project |

**Recommendation:** Entra ID directly, with its own API app registration and a dedicated audience. It is one less system in the trust chain, it matches Fiscus (D2), and the tenant check is built in. Either way it is configuration only, not new code.

**Either way, needed from Sir Nicko and Wayne:** the exact issuer, the audience, the tenant ID, and agreement that ID tokens are never accepted as access tokens (they would need a separate audience).

## D2. Whether we share sign-in with Fiscus

**Question:** do Profit Centres and Fiscus share one app registration and identity, or keep separate ones?

**Why it matters:** in Entra, a person's `sub` is different for each app registration. Our approved-identity table is keyed by issuer and `sub`. With separate registrations, each person needs one link per registration; that is simple and safe, but nothing is shared. Fiscus's own roles (Admin, Owner, Reviewer, Member) are separate from ours either way: there is no automatic mapping, and "Owner" in Fiscus does not make anyone a cost owner here.

**Recommendation:** separate app registrations, with the same tenant and sign-in experience. This keeps each product's permissions independent. Revisit if Fiscus and Profit Centres merge into one Finance UI.

**Needed from Sir Nicko:** confirmation of how Fiscus signs people in today. No Fiscus code was available to check.

## D3. Who may approve a person's access

**Question:** who may add a row that says "this sign-in identity is this person", and what evidence do they need?

**Today:** only the database owner can, by running SQL. Every row records who added it and why, can be revoked once, can never be edited or deleted, and is audited.

**Recommendation:** for DEV, the owner adds links only for named test accounts, with a ticket reference. Before any real user:
- Finance names who may request access;
- Wayne or an admin adds the link from the person's Entra object ID, never from an email someone typed;
- a leaver's link is revoked as part of the leaver checklist.

A self-service admin screen can come later and would need its own design.

## D4. The server's database login

**Question:** may we create a database login `pc_api` that the Profit Centres server uses, and may it be trusted to say who the user is?

**What it can do:** on its own, nothing. It cannot even read the schema. During a request, it looks up the signed-in person and then reads as them, read-only, under row-level security. It can never write. The code refuses to run if the login is a superuser, owns the schema, can write, or has picked up privileges it should not have.

**The risk:** whoever holds its password can read as any approved person. That is the same trust Supabase's own `authenticator` login has today.

**Recommendation:** approve it for DEV.
- Generate the password in the vault and set it with `\password` in psql, so it never appears in a script, a chat or the SQL editor history.
- Store it only in the server's secret store.
- Rotate it every 90 days and whenever someone with access leaves.

## D5. Applying migration 0012 to Supabase DEV

**Question:** may 0012 (the approved-identity table, its lookup function and the gateway group role) be applied to DEV?

**Safety:**
- It adds new objects only; nothing existing changes.
- It has been tested on PostgreSQL 15, 16 and 17.
- It has a tested rollback.
- DEV holds no real data.
- The steps, checks and rollback are in [AUTH_DEV_RUNBOOK.md](AUTH_DEV_RUNBOOK.md).

**Recommendation:** approve, after D1 and D4, in one sitting with the runbook.

## D6. What each role may read

The proposed table, enforced in both the API and the MCP server:

| What | Who |
|---|---|
| Who am I, and my roles | Anyone with an approved identity |
| Expense totals per month, per currency | Reviewer, cost owner, finance, payment approver, admin |
| Open financial exceptions | Reviewer, cost owner, finance, payment approver, admin |
| My own lines still waiting for my cost decision | Cost owners, and only their own |

Row-level security still applies on top. For example, a cost owner cannot see other owners' decisions.

**Questions for Finance:**
1. Should reviewers and payment approvers see expense totals for the whole company, or nothing beyond their own work?
2. Should open exceptions be visible to cost owners, or only to Finance?
3. Is anything here sensitive enough to hide from admins?

## D7. How AI agents use the MCP server

**Question:** when an AI agent (for example Claude) reads Profit Centres through MCP, whose identity does it use?

| | Per-user token | Service identity |
|---|---|---|
| Who the database sees | The person who started the agent | A named agent account with its own link and a narrow role |
| Audit | Shows the person | Shows the agent; the person must be logged separately |
| Fits | Interactive use, like Fiscus | Scheduled or unattended jobs |
| Token refresh | The person signs in; a helper refreshes a token file. The server re-reads it on every call | Client-credentials flow, renewed automatically |

**Recommendation:** per-user tokens only, for now. An agent then sees exactly what its user may see and nothing more. A service identity needs its own role and Finance's agreement on what it may read.

Every MCP tool is read-only today, and the code refuses to register a write tool. Any write tool would need approval and a separate design: four-eyes rules, and an audit of which agent acted for whom.

## D8. Where the API runs

**Question:** where does the Profit Centres API run, and what sits in front of it?

**Today:** it listens only on the local machine (127.0.0.1) and refuses anything else. It has no TLS, rate limiting or request logging of its own, by design.

**Recommendation:** run it behind Geidi's approved proxy (Janus or Octelium, Wayne's call). The proxy provides:
- TLS;
- rate limiting per client;
- request logging, without tokens;
- an allow-list of who can reach it.

Until then, it is for local testing only.

---

**What happens next:** once D1, D4 and D5 are agreed, the DEV runbook can be run. It uses one test account and no real users or data. D3 and D6 must be settled before any real person is given access.
