import { expect, test } from "@playwright/test";
import { apiAs, registerOrg } from "./helpers";

test("cash flow: actual cash, spread the remaining plan from the forecast, edit a month", async ({ page }) => {
  await registerOrg(page, "Cash Co");
  const now = new Date();
  const iso = (d: Date) => d.toISOString().slice(0, 10);
  const completion = iso(new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 2, 15)));
  const today = iso(now);
  const project = await apiAs(page, "POST", "/projects", { number: "26-900", name: "Pier Works", status: "active", sector: "commercial", delivery_method: "design_bid_build", contract_type: "lump_sum", planned_completion_date: completion });
  const b = await apiAs(page, "POST", `/projects/${project.id}/budgets`, { name: "Original budget" });
  await apiAs(page, "POST", `/budgets/${b.id}/lines`, { description: "All", amount: "400000.00" });
  await apiAs(page, "POST", `/budgets/${b.id}/approve`, {});
  let pc = await apiAs(page, "POST", `/projects/${project.id}/contracts`, { title: "Prime", contract_form: "lump_sum" });
  pc = await apiAs(page, "POST", `/contracts/${pc.id}/lines`, { description: "Works", amount: "500000.00" });
  await apiAs(page, "POST", `/contracts/${pc.id}/execute`, { executed_date: today, version: pc.version });
  await apiAs(page, "POST", `/projects/${project.id}/cost-transactions`, { transaction_date: today, description: "Mobilisation", amount: "40000.00" });
  const f = await apiAs(page, "POST", `/projects/${project.id}/forecasts`, { period: `${today.slice(0, 8)}01` });
  await apiAs(page, "POST", `/forecasts/${f.id}/approve`, { version: f.version });

  await page.goto(`/projects/${project.id}?tab=cashflow`);
  await expect(page.getByRole("heading", { name: "Cash flow by month" })).toBeVisible();
  await expect(page.getByText("Paid to date")).toBeVisible();
  await expect(page.getByText("$40,000.00").first()).toBeVisible();

  await page.getByRole("button", { name: "Spread remaining" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Spread" }).click();
  await expect(page.getByText("Plan spread over 2 months")).toBeVisible();
  // in: 500,000 over 2 months; out: 400,000 final cost - 40,000 paid = 360,000 over 2 months
  await expect(page.getByText("$250,000.00").first()).toBeVisible();
  await expect(page.getByText("$180,000.00").first()).toBeVisible();

  await page.getByRole("row", { name: /^Edit plan for/ }).last().click();
  const d = page.getByRole("dialog");
  await d.getByLabel(/^Planned in/).fill("260000");
  await d.getByLabel(/^Note/).fill("Final account agreed");
  await d.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Plan saved")).toBeVisible();
  await expect(page.getByText("Final account agreed")).toBeVisible();

  await page.getByRole("link", { name: "Executive Dashboard" }).click();
  await expect(page.getByText("Cash position")).toBeVisible();
});
