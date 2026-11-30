import { expect, test } from "@playwright/test";
import { apiAs, registerOrg } from "./helpers";

test("retention: record completion, release half on the next application, register updates", async ({ page }) => {
  await registerOrg(page, "Retention Co");
  const day = (n: number) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
  const project = await apiAs(page, "POST", "/projects", { number: "26-800", name: "Elm Court", status: "active", sector: "residential", delivery_method: "design_bid_build", contract_type: "lump_sum" });
  let pc = await apiAs(page, "POST", `/projects/${project.id}/contracts`, { title: "Prime", contract_form: "lump_sum", retention_percent: "10", defects_period_months: 12 });
  pc = await apiAs(page, "POST", `/contracts/${pc.id}/lines`, { description: "Works", amount: "300000.00" });
  pc = await apiAs(page, "POST", `/contracts/${pc.id}/execute`, { executed_date: day(120), version: pc.version });
  let a = await apiAs(page, "POST", `/projects/${project.id}/payment-applications`, { contract_id: pc.id, period_to: day(30) });
  const res = await page.request.fetch(`/api/v1/payment-applications/${a.id}/lines/${a.lines[0].id}`, {
    method: "PUT", data: { this_period: "300000.00" },
    headers: { "X-CSRF-Token": (await page.context().cookies()).find((c) => c.name === "qs_csrf")!.value, "X-Tenant-ID": (await page.evaluate(() => localStorage.getItem("qs.tenant")))! },
  });
  a = await res.json();
  a = await apiAs(page, "POST", `/payment-applications/${a.id}/submit`, { version: a.version });
  await apiAs(page, "POST", `/payment-applications/${a.id}/certify`, { version: a.version });

  await page.goto(`/contracts/${pc.id}`);
  await page.getByRole("button", { name: "Record dates" }).click();
  await page.getByRole("dialog").getByLabel(/^Substantial completion/).fill(day(2));
  await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Completion dates saved")).toBeVisible();

  await page.goto(`/projects/${project.id}?tab=payments`);
  await expect(page.getByRole("heading", { name: "Retainage register" })).toBeVisible();
  await expect(page.getByText(/Half at substantial completion/)).toBeVisible();
  await page.getByRole("button", { name: "New pay application" }).click();
  const d = page.getByRole("dialog");
  await d.getByLabel(/^Retainage/).selectOption("half");
  await d.getByRole("button", { name: "Start draft" }).click();
  await expect(page).toHaveURL(/\/payment-applications\//);
  await expect(page.getByRole("row", { name: /Current payment due/ })).toContainText("$15,000.00"); // half of 30,000
  await page.getByRole("button", { name: "Submit" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Submit" }).click();
  await expect(page.getByText("Submitted", { exact: true }).first()).toBeVisible();

  await page.goto(`/projects/${project.id}?tab=payments`);
  await expect(page.getByText(/Remainder at end of warranty period/)).toBeVisible();
});
