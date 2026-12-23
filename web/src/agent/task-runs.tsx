import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AppPageHeader, AppPageSection, AppPageTitle } from "@kit/layouts/app";
import { Task01Icon } from "@kit/icons";
import type { AppArea } from "../app/area";
import { useAreaApi, useWhoami } from "../app/services";
import { TaskRuns, taskRunsApi, taskRunsQuery } from "../blocks/task-runs";
import { SeriesPauseButton, TaskSeriesList, taskSeriesApi, taskSeriesKey, taskSeriesQuery } from "../blocks/task-series";

/**
 * THE AGENT'S OWN. Activity: when the agent looks for pull requests (`GET /app/task-series`), which
 * a role that may change things can pause, and what it did (`GET /app/task-runs`).
 */
export const taskRunsArea: AppArea = {
  id: "task-runs",
  label: "Activity",
  icon: Task01Icon,
  path: "/task-runs",
  routes: () => [{ path: "task-runs", Component: TaskRunsPage }],
};

function TaskRunsPage() {
  const api = useAreaApi(taskRunsApi);
  const runs = useQuery(taskRunsQuery(api));
  return (
    <div className="flex flex-col gap-page-section" data-origin="own">
      <AppPageHeader description="When the agent looks for pull requests, and what it did, newest first.">
        <AppPageTitle>Activity</AppPageTitle>
      </AppPageHeader>
      <Schedules />
      <AppPageSection title="What it did">
        <TaskRuns
          label="What it did"
          query={runs}
          itemLabel={{ singular: "run", plural: "runs" }}
          emptyDescription="The agent's work shows here once its worker has started."
        />
      </AppPageSection>
    </div>
  );
}

function Schedules() {
  const api = useAreaApi(taskSeriesApi);
  const series = useQuery(taskSeriesQuery(api));
  const queryClient = useQueryClient();
  const { mayChange } = useWhoami();
  // Resuming a series may queue its next occurrence, which is a run too.
  const refresh = () => Promise.all([queryClient.invalidateQueries({ queryKey: taskSeriesKey }), queryClient.invalidateQueries({ queryKey: ["task-runs"] })]);
  return (
    <AppPageSection title="Schedule">
      <TaskSeriesList
        label="Schedule"
        query={series}
        actions={mayChange ? (row) => <SeriesPauseButton api={api} row={row} onChanged={refresh} /> : undefined}
        emptyDescription="The schedule shows here once the agent's worker has started."
      />
    </AppPageSection>
  );
}
