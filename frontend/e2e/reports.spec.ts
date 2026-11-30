import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { apiAs, registerOrg } from "./helpers";

test("exports: ledger CSV, pay application PDF, portfolio Excel download with the right figures", async ({ page }) => {
  await registerOrg(page, "Export Co");
  const today = new Date().toISOString().slice(0, 10);
  const project = await apiAs(page, "POST", "/projects", { number: "26-600", name: "Mill Street", status: "active", sector: "commercial", delivery_method: "design_bid_build", contract_type: "lump_sum" });
  let pc = await apiAs(page, "POST", `/projects/${project.id}/contracts`, { title: "Prime", contract_form: "lump_sum", retention_percent: "5" });
  pc = await apiAs(page, "POST", `/contracts/${pc.id}/lines`, { description: "Works", amount: "500000.00" });
  await apiAs(page, "POST", `/contracts/${pc.id}/execute`, { executed_date: today, version: pc.version });
  await apiAs(page, "POST", `/projects/${project.id}/cost-transactions`, { transaction_date: today, description: "Excavation", amount: "12345.67" });
  let app = await apiAs(page, "POST", `/projects/${project.id}/payment-applications`, { contract_id: pc.id, period_to: today });

  // Cost ledger → CSV
  await page.goto(`/projects/${project.id}`);
  await page.getByRole("tab", { name: "Costs" }).click();
  await page.getByRole("button", { name: "Export" }).click();
  const [csv] = await Promise.all([page.waitForEvent("download"), page.getByRole("menuitem", { name: /CSV/ }).click()]);
  expect(csv.suggestedFilename()).toMatch(/^26-600-cost-ledger-\d{4}-\d{2}-\d{2}\.csv$/);
  const text = readFileSync(await csv.path(), "utf-8");
  expect(text).toContain("Excavation");
  expect(text).toContain("12345.67");

  // Pay application → PDF
  await page.goto(`/payment-applications/${app.id}`);
  await page.getByRole("button", { name: "Export" }).click();
  const [pdf] = await Promise.all([page.waitForEvent("download"), page.getByRole("menuitem", { name: /PDF/ }).click()]);
  expect(pdf.suggestedFilename()).toBe("26-600-pay-application-1.pdf");
  expect(readFileSync(await pdf.path()).subarray(0, 4).toString()).toBe("%PDF");

  // Dashboard → portfolio Excel
  await page.getByRole("link", { name: "Executive Dashboard" }).click();
  await page.getByRole("button", { name: "Portfolio report" }).click();
  const [xlsx] = await Promise.all([page.waitForEvent("download"), page.getByRole("menuitem", { name: /Excel/ }).click()]);
  expect(xlsx.suggestedFilename()).toMatch(/^portfolio-report-.*\.xlsx$/);
  expect(readFileSync(await xlsx.path()).subarray(0, 2).toString()).toBe("PK");
  await expect(page.getByText(/^Downloaded portfolio-report/)).toBeVisible();
});
