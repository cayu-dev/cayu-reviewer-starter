import type { AgentIdentity, AppArea, ShellParts } from "../app/area";
import { reviewsArea } from "./reviews";
import { taskRunsArea } from "./task-runs";

/**
 * THE AGENT'S OWN. What the shell shows for this Agent: its name and its pages, in navigation
 * order. A page is an `AppArea` in this folder; listing it here adds it. The shell adds the links
 * to Cayu's Inbox and Developer dashboard.
 */
export const identity: AgentIdentity = {
  name: "Reviewer",
  group: "Agent",
  description: "Reviews pull requests and checks its own findings",
};

export const areas: AppArea[] = [reviewsArea, taskRunsArea];

export const shell: ShellParts = {};
