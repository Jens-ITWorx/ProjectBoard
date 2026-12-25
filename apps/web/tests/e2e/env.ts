// Where the E2E stack runs and who signs in. Override with E2E_BASE_URL when the stack uses another port.
export const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:18090";
export const OWNER = {sub: "e2e-owner", name: "Eva Eigenaar"};
export const REVIEWER = {sub: "e2e-reviewer", name: "Rik Reviewer"};
