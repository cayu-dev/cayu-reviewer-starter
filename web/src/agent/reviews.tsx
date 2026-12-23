import * as React from "react";
import { Navigate } from "react-router";
import { queryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { type Requester, queryContentProps, watchInterval } from "@kit/data";
import { CheckListIcon } from "@kit/icons";
import { AppPageHeader, AppPageSection, AppPageTitle } from "@kit/layouts/app";
import { AsyncContent, useAction } from "@kit/patterns";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Field,
  FieldLabel,
  Input,
  NativeSelect,
  NativeSelectOption,
  defineStatuses,
} from "@kit/ui";
import type { AppArea } from "../app/area";
import { useAreaApi, useWhoami } from "../app/services";

const finding = z.object({
  path: z.string(),
  line: z.string(),
  code: z.string(),
  title: z.string(),
  why: z.string(),
  how: z.string(),
  reason: z.string(),
  number: z.number().optional(),
});
const said = z.object({
  since: z.string().nullable(),
  nothing_new: z.boolean(),
  findings: z.array(finding),
  dropped: z.array(finding),
  gaps: z.array(z.string()),
  errors: z.array(z.string()),
});
const review = z.object({
  repository: z.string(),
  number: z.number(),
  commit: z.string(),
  title: z.string().nullable(),
  author: z.string().nullable(),
  problem: z.string().nullable(),
  review: said.nullable(),
});
const listed = review.extend({
  id: z.string(),
  url: z.string().nullable(),
  posting: z.object({ status: z.string(), reason: z.string().nullable(), url: z.string().nullable() }).nullable(),
});
const reviews = z.object({
  sample: z.boolean(),
  repositories: z.array(z.string()),
  no_model: z.string().nullable(),
  working: z.boolean(),
  looked: z.boolean(),
  gaps: z.array(z.string()),
  refused: z.string().nullable(),
  reviews: z.array(listed),
  example: review.extend({ note: z.string() }).nullable(),
});
const outsiders = z.object({
  pulls: z.array(z.object({ repository: z.string(), number: z.number(), title: z.string(), author: z.string(), url: z.string() })),
  gaps: z.array(z.string()),
});
type Outsider = z.infer<typeof outsiders>["pulls"][number];
type Reviews = z.infer<typeof reviews>;
type Review = z.infer<typeof review>;
type Listed = z.infer<typeof listed>;
type Finding = z.infer<typeof finding>;

function reviewsApi(request: Requester) {
  return {
    read: (signal?: AbortSignal) => request("reviews", { signal, schema: reviews }),
    outsiders: (signal?: AbortSignal) => request("reviews/outsiders", { signal, schema: outsiders }),
    ask: (repository: string, number: number) => request("reviews/ask", { method: "POST", body: { repository, number } }),
  };
}

const postings = defineStatuses<string>({
  pending_approval: { label: "Waiting for you", tone: "waiting" },
  unsettled: { label: "Approved, not posted yet", tone: "waiting" },
  nothing_to_post: { label: "Nothing to post", tone: "neutral" },
  completed: { label: "Posted", tone: "success" },
  denied: { label: "Declined, not posted", tone: "neutral" },
  not_asked: { label: "Can't be proposed yet. A later look tries again", tone: "danger" },
  failed: { label: "Couldn't be posted. The next look asks again", tone: "danger" },
  refused: { label: "GitHub refused it. Not asked again", tone: "danger" },
  expired: { label: "Not answered in time. The next look asks again", tone: "neutral" },
  closed: { label: "Closed without an answer. The next look asks again", tone: "neutral" },
  outdated: { label: "Asked by an earlier version of the agent. The next look asks again", tone: "neutral" },
  lost: { label: "Stopped while being posted. The next look asks again", tone: "danger" },
  let_go: { label: "Not asked again. The pull request has moved on", tone: "neutral" },
  blocked: { label: "Blocked. The next look asks again", tone: "danger" },
});

/** THE AGENT'S OWN. Reviews: what the agent found, what it dropped and why, from `GET /app/reviews`. */
export const reviewsArea: AppArea = {
  id: "reviews",
  label: "Reviews",
  icon: CheckListIcon,
  path: "/",
  routes: () => [
    { index: true, Component: ReviewsPage },
    // Cayu Cloud opens the agent here (`home` in cayu-cloud.toml), and older links lead here.
    { path: "reviews", element: <Navigate to="/" replace /> },
  ],
};

function ReviewsPage() {
  const api = useAreaApi(reviewsApi);
  const query = useQuery(queryOptions({ queryKey: ["reviews"], queryFn: ({ signal }) => api.read(signal), refetchInterval: watchInterval<Reviews>() }));
  const { mayChange } = useWhoami();
  const [asking, setAsking] = React.useState(false);
  const data = query.data;
  const canAsk = data && mayChange && !data.no_model;
  const empty = data && !data.reviews.length && !data.example;
  return (
    <div className="flex flex-col gap-page-section" data-origin="own">
      <AppPageHeader
        description={data ? `What the agent found in pull requests of ${data.repositories.join(", ")}.` : "What the agent found in your pull requests."}
        actions={
          canAsk ? (
            <Button variant="outline" aria-expanded={asking} onClick={() => setAsking(!asking)}>
              Review a pull request
            </Button>
          ) : null
        }
      >
        <AppPageTitle>Reviews</AppPageTitle>
      </AppPageHeader>
      {data ? <Notes data={data} /> : null}
      {canAsk && asking ? <ReviewNow data={data} /> : null}
      <Outsiders canAsk={Boolean(canAsk)} />
      <AsyncContent
        {...queryContentProps(query, "Couldn't load the reviews.")}
        {...(empty && !query.isError ? { state: "empty" as const } : {})}
        emptyTitle={data?.working ? "The first review is on its way" : "No reviews yet"}
        emptyDescription={
          data?.no_model
            ? "Once it has a model, the agent reviews pull requests opened or changed from then on."
            : data?.looked
              ? "The agent reviews pull requests opened or changed from now on. For an older one, choose Review a pull request."
              : "The part of the agent that does the reviewing isn't running yet. The README says how to start its worker."
        }
      >
        {data ? (
          <div className="flex flex-col gap-page-section">
            {data.reviews.map((item) => (
              <ReviewSection key={item.id} item={item} posting={<Posting item={item} />} url={item.url} />
            ))}
            {data.example ? (
              <ReviewSection
                item={data.example}
                posting={<span className="text-muted-foreground">On a real pull request, this review now waits for you to approve it.</span>}
                open
              />
            ) : null}
          </div>
        ) : null}
      </AsyncContent>
    </div>
  );
}

function Notes({ data }: { data: Reviews }) {
  return (
    <>
      {data.sample ? (
        <Alert variant="info">
          <AlertTitle>This is an example, for you to make your own</AlertTitle>
          <AlertDescription>
            The agent reads each pull request, looks for problems, checks every one a second time, and asks you before it posts. The shop below is made up, and
            nothing here reaches GitHub. {data.example ? `${data.example.note} ` : null}To make it yours, paste the prompt at the top of the README into your
            coding agent.
          </AlertDescription>
        </Alert>
      ) : data.no_model ? (
        <Alert variant="warning">
          <AlertTitle>Nothing is reviewed yet: the agent has no model</AlertTitle>
          <AlertDescription>
            The README says how to connect one.
            <details>
              <summary className="cursor-pointer">What is missing</summary>
              {data.no_model}
            </details>
          </AlertDescription>
        </Alert>
      ) : null}
      {data.gaps.length ? <Alert variant="warning">Some things couldn't be read: {data.gaps.join("; ")}</Alert> : null}
      {data.refused ? <Alert>Not reviewed: {data.refused}</Alert> : null}
    </>
  );
}

/** Queue a review. A commit is reviewed once, however often it is asked for, so it is safe to try again. */
function useAsk() {
  const api = useAreaApi(reviewsApi);
  const queryClient = useQueryClient();
  const action = useAction();
  const ask = (repository: string, number: number) =>
    void action.run(async () => {
      try {
        await api.ask(repository, number);
      } catch {
        return { status: "error", retryable: true, message: "The review couldn't be queued. Try again." };
      }
      await queryClient.invalidateQueries({ queryKey: ["reviews"] });
      return { status: "success" };
    });
  return { ask, busy: action.busy, result: action.result };
}

/** With MEMBERS_ONLY, what people from outside opened. Each read asks GitHub, so it is read when the page opens and not on a timer. */
function Outsiders({ canAsk }: { canAsk: boolean }) {
  const api = useAreaApi(reviewsApi);
  const { data, isError } = useQuery(queryOptions({ queryKey: ["outsiders"], queryFn: ({ signal }) => api.outsiders(signal), refetchOnWindowFocus: false }));
  if (isError) return <Alert variant="warning">Pull requests from outside couldn't be listed.</Alert>;
  return (
    <>
      {data?.gaps.length ? <Alert variant="warning">Pull requests from outside that aren't listed: {data.gaps.join("; ")}</Alert> : null}
      {data?.pulls.length ? (
        <AppPageSection title="From outside your team" description="A review costs money, so these wait until you start them.">
          <ul className="flex flex-col gap-3 text-sm">
            {data.pulls.map((pull) => (
              <OutsidePull key={`${pull.repository}${pull.number}`} pull={pull} canAsk={canAsk} />
            ))}
          </ul>
        </AppPageSection>
      ) : null}
    </>
  );
}

function OutsidePull({ pull, canAsk }: { pull: Outsider; canAsk: boolean }) {
  const { ask, busy, result } = useAsk();
  const queued = result?.status === "success";
  return (
    <li className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0 break-words">
        <a className="underline underline-offset-4" href={pull.url}>
          {pull.repository} {pull.number}: {pull.title}
        </a>
        <p className="text-muted-foreground">By {pull.author}</p>
      </div>
      {canAsk ? (
        <Button
          variant="outline"
          aria-label={`Review ${pull.repository} ${pull.number}`}
          disabled={busy || queued}
          onClick={() => ask(pull.repository, pull.number)}
        >
          {queued ? "Queued" : "Review"}
        </Button>
      ) : null}
      {result?.status === "error" ? <Alert variant="destructive">{result.message}</Alert> : null}
    </li>
  );
}

function ReviewNow({ data }: { data: Reviews }) {
  const [repository, setRepository] = React.useState(data.repositories[0]);
  const [number, setNumber] = React.useState("");
  const { ask, busy, result } = useAsk();
  const wanted = Number(number);
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    ask(repository, wanted);
  };
  return (
    <form className="flex flex-wrap items-end gap-3" onSubmit={submit}>
      <Field className="w-auto min-w-48">
        <FieldLabel>Repository</FieldLabel>
        <NativeSelect value={repository} onChange={(event) => setRepository(event.target.value)}>
          {data.repositories.map((name) => (
            <NativeSelectOption key={name}>{name}</NativeSelectOption>
          ))}
        </NativeSelect>
      </Field>
      <Field className="w-40">
        <FieldLabel>Pull request number</FieldLabel>
        <Input inputMode="numeric" value={number} onChange={(event) => setNumber(event.target.value)} />
      </Field>
      <Button type="submit" variant="outline" disabled={busy || !Number.isInteger(wanted) || wanted < 1}>
        Review now
      </Button>
      {data.working ? (
        <p className="text-sm text-muted-foreground" role="status">
          A review is waiting or running.
        </p>
      ) : null}
      {result?.status === "error" ? <Alert variant="destructive">{result.message}</Alert> : null}
    </form>
  );
}

function ReviewSection({ item, posting, url, open = false }: { item: Review; posting?: React.ReactNode; url?: string | null; open?: boolean }) {
  const found = item.review;
  return (
    <AppPageSection
      title={`${item.repository} ${item.number}${item.title ? `: ${item.title}` : ""}`}
      description={`${item.author ? `By ${item.author}. ` : ""}Commit ${item.commit.slice(0, 7)}${found?.since ? `, only what changed since ${found.since.slice(0, 7)}` : ""}.`}
    >
      {item.problem ? <Alert variant="destructive">No review to show: {item.problem}</Alert> : null}
      {found ? (
        <>
          {found.findings.map((one) => (
            <FindingCard key={`${one.path}${one.line}${one.title}`} one={one} />
          ))}
          {found.gaps.length ? <p>This review is incomplete.{found.findings.length ? "" : " No problems found so far."}</p> : null}
          {found.findings.length || found.gaps.length ? null : <p>{found.nothing_new ? "Nothing new to review in this commit." : "No problems found."}</p>}
          {found.gaps.length ? <Alert variant="warning">Not covered: {found.gaps.join("; ")}</Alert> : null}
          {found.errors.length ? (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">What went wrong. This isn't posted</summary>
              <p className="mt-3 max-w-prose break-words">{found.errors.join("; ")}</p>
            </details>
          ) : null}
          {found.dropped.length ? <Dropped items={found.dropped} open={open} /> : null}
        </>
      ) : null}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {posting}
        {url ? (
          <a className="underline underline-offset-4" href={url}>
            Open the pull request
          </a>
        ) : null}
      </div>
    </AppPageSection>
  );
}

function Posting({ item }: { item: Listed }) {
  const posting = item.posting;
  if (!posting) return null;
  return (
    <>
      <postings.Badge status={posting.status} />
      {posting.status === "pending_approval" ? (
        <a className="underline underline-offset-4" href="/cayu/inbox">
          Read and approve it in the Inbox
        </a>
      ) : null}
      {posting.url ? (
        <a className="underline underline-offset-4" href={posting.url}>
          Open the review
        </a>
      ) : null}
      {posting.reason ? <span className="text-muted-foreground">{posting.reason}</span> : null}
    </>
  );
}

function FindingCard({ one }: { one: Finding }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="break-words">{one.title}</CardTitle>
        <CardDescription className="break-all">{place(one)}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <pre className="overflow-x-auto rounded-md bg-muted p-3">
          <code>{one.code.trim()}</code>
        </pre>
        <p className="max-w-prose whitespace-pre-line">{one.why}</p>
        <p className="max-w-prose whitespace-pre-line">How to see it: {one.how}</p>
        <p className="max-w-prose text-muted-foreground">Checked a second time: {one.reason}</p>
      </CardContent>
    </Card>
  );
}

function Dropped({ items, open }: { items: Finding[]; open: boolean }) {
  return (
    <details className="text-sm" open={open}>
      <summary className="cursor-pointer text-muted-foreground">{items.length} dropped after a second look, not posted</summary>
      <ul className="mt-3 flex max-w-prose list-disc flex-col gap-2 pl-5">
        {items.map((one) => (
          <li key={`${one.path}${one.line}${one.title}`} className="break-words">
            {one.title} ({place(one)}). {one.reason}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Where a finding is, as GitHub numbers it: an `L` line is one the change removed. */
const place = (one: Finding) => `${one.path}, ${one.line.startsWith("L") ? "removed line" : "line"} ${one.number ?? one.line}`;
