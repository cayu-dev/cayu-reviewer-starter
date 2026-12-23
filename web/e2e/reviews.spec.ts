import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

/** What the page shows until there is a model: recorded by `python -m sample.example`. */
const example = JSON.parse(readFileSync(new URL("../../sample/example.json", import.meta.url), "utf-8"));

/** THE AGENT'S OWN. With no model set up, the first page shows the recorded example, and says it is one. */
test("the first page shows the recorded example", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Reviews" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "This is an example" })).toHaveCount(1);
  await expect(page.getByText("No model was asked")).toBeVisible();
  // Settings' names belong in the README, not here.
  await expect(page.getByText(/REVIEWER_|CAYU_/)).toHaveCount(0);
  await expect(page.getByText(example.review.findings[0].title)).toBeVisible();
  await expect(page.getByText(`${example.review.dropped.length} dropped after a second look`)).toBeVisible();
  await expect(page.getByText(example.review.dropped[0].title)).toBeVisible();
});

test("a pull request from outside waits for a person to start it", async ({ page }) => {
  await page.route("**/app/reviews", async (route) => {
    const answer = await (await route.fetch()).json();
    await route.fulfill({ json: { ...answer, sample: false, no_model: null, example: null } });
  });
  const pull = { repository: "example/app", number: 7, title: "Fix a typo", author: "robin-example", url: "https://github.com/example/app/pull/7" };
  await page.route("**/app/reviews/outsiders", (route) => route.fulfill({ json: { pulls: [pull], gaps: [] } }));
  const asked: unknown[] = [];
  await page.route("**/app/reviews/ask", async (route) => {
    asked.push(route.request().postDataJSON());
    await route.fulfill({ json: { task_id: "task-1" } });
  });
  await page.goto("/");
  await expect(page.getByRole("region", { name: "From outside your team" })).toContainText("Fix a typo");
  await page.getByRole("button", { name: "Review example/app 7" }).click();
  await expect(page.getByText("Queued")).toBeVisible();
  expect(asked).toEqual([{ repository: "example/app", number: 7 }]);
});

test("a review says where its posting stands", async ({ page }) => {
  await page.route("**/app/reviews", async (route) => {
    const answer = await (await route.fetch()).json();
    const posting = { status: "pending_approval", reason: null, url: null };
    const review = { ...answer.example, id: "review-1", url: "https://github.com/example/app/pull/12", posting };
    await route.fulfill({ json: { ...answer, no_model: null, example: null, reviews: [review] } });
  });
  await page.goto("/reviews");
  await expect(page.getByText("Waiting for you")).toBeVisible();
  await expect(page.getByRole("link", { name: "Read and approve it in the Inbox" })).toHaveAttribute("href", "/cayu/inbox");
  await expect(page).toHaveURL(/\/$/); // /reviews leads to the first page.
  await page.getByRole("button", { name: "Review a pull request" }).click();
  await expect(page.getByRole("button", { name: "Review now" })).toBeDisabled();
  await page.getByLabel("Pull request number").fill("12");
  await expect(page.getByRole("button", { name: "Review now" })).toBeEnabled();
});

test("a review that left something out never looks clean", async ({ page }) => {
  await page.route("**/app/reviews", async (route) => {
    const answer = await (await route.fetch()).json();
    const posting = { status: "nothing_to_post", reason: null, url: null };
    const review = { ...answer.example.review, findings: [], dropped: [], gaps: ["app.py (it could not be reviewed this time)"] };
    await route.fulfill({ json: { ...answer, example: null, reviews: [{ ...answer.example, id: "review-1", url: null, posting, review }] } });
  });
  await page.goto("/");
  await expect(page.getByText("This review is incomplete. No problems found so far.")).toBeVisible();
  await expect(page.getByText("No problems found.", { exact: true })).toHaveCount(0);
});
