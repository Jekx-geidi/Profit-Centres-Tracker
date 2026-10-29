// @ts-check
/**
 * Demonstration roles. NOT AUTHENTICATION and NOT SECURITY: anyone can change the role in the
 * page, and hiding a button stops nobody. In production every one of these limits must be
 * enforced by verified identity and the database (docs/DATABASE.md §11, migration 0010).
 *
 * The capabilities mirror the tested role-permission matrix in docs/DATABASE.md §11, which is
 * itself a proposal Finance has not confirmed.
 */

export const ROLES = {
  finance: { label: "Finance", actor: "finance.demo@example.test" },
  cost_owner: { label: "Cost owner", actor: null }, // the owner is picked separately
  reviewer: { label: "Reviewer", actor: "reviewer.demo@example.test" },
  payment_approver: { label: "Payment approver", actor: "payments.demo@example.test" },
  admin: { label: "Administrator", actor: "admin.demo@example.test" },
};

/** capability → roles that have it (DATABASE.md §11 matrix) */
const CAPABILITIES = {
  read_expenses: ["finance", "cost_owner", "reviewer", "payment_approver", "admin"],
  read_all_decisions: ["finance", "reviewer", "admin"],
  decide_own_lines: ["cost_owner"],
  read_card_and_bank_evidence: ["finance"],
  manage_exceptions: ["finance"],
  propose_mappings: ["finance"],
  read_demo_log: ["finance", "admin"],
  read_payment_decisions: ["finance", "payment_approver", "admin"],
};

/** @param {string} role @param {keyof typeof CAPABILITIES} capability */
export function can(role, capability) {
  return (CAPABILITIES[capability] ?? []).includes(role);
}

export const CAPABILITY_NAMES = Object.keys(CAPABILITIES);

/** Shown on the page: what nobody has decided yet. */
export const UNRESOLVED = [
  "Who may resolve or dismiss an exception: the prototype lets Finance only (not confirmed by Finance).",
  "Who approves a Business Unit → cost-centre mapping, and whether a Fiscus Owner should be involved.",
  "Whether cost owners may see other owners' lines at all (today: lines yes, decisions no).",
  "Whether reviewers may see card and bank evidence (today: Finance only).",
  "What payment approval covers and where it lives: it is Finance's process; this prototype does not perform it.",
  "Whether an administrator should see financial data at all, beyond decisions and the audit log.",
  "Whether margin (revenue links) is visible beyond Finance and administrators.",
];
