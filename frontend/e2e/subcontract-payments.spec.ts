import { expect, test } from "@playwright/test";
import { apiAs, registerOrg } from "./helpers";

test("subcontractor application: record, assess, certify → cost posted to the ledger", async ({ page }) => {
  await registerOrg(page, "Sub Co");
  const today = new Date().toISOString().slice(0, 10);
  const project = await apiAs(page, "POST", "/projects", { number: "26-700", name: "Quay House", status: "active", sector: "commercial", delivery_method: "design_bid_build", contract_type: "lump_sum" });
  const vendor = await apiAs(page, "POST", "/companies", { name: "Bayside Drywall", company_type: "subcontractor" });
  let sc = await apiAs(page, "POST", `/projects/${project.id}/commitments`, { commitment_type: "subcontract", vendor_company_id: vendor.id, title: "Drywall package", contract_form: "aia_a401", retention_percent: "10" });
  sc = await apiAs(page, "POST", `/commitments/${sc.id}/lines`, { description: "Partitions", amount: "80000.00" });
  sc = await apiAs(page, "POST", `/commitments/${sc.id}/execute`, { executed_date: today, version: sc.version });

  await page.goto(`/commitments/${sc.id}`);
  await page.getByRole("button", { name: "Record application" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Start draft" }).click();
  await expect(page).toHaveURL(/\/payment-applications\//);
  await expect(page.getByRole("heading", { name: new RegExp(`${sc.number} application 1`) })).toBeVisible();

  await page.getByRole("row", { name: "Edit 1 Partitions" }).click();
  const d = page.getByRole("dialog");
  await d.getByRole("radio", { name: "Percent complete to date" }).click();
  await d.getByLabel(/^Percent complete to date/).fill("25");
  await d.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("row", { name: /Current payment due/ })).toContainText("$18,000.00"); // 20,000 less 10%

  await page.getByRole("button", { name: "Submit" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Submit" }).click();
  await page.getByRole("button", { name: "Certify" }).click();
  await expect(page.getByRole("dialog").getByLabel(/^Certified amount/)).toHaveAttribute("readonly", "");
  await page.getByRole("dialog").getByRole("button", { name: "Certify" }).click();
  await expect(page.getByText("Certificate recorded")).toBeVisible();

  await page.goto(`/projects/${project.id}`);
  await page.getByRole("tab", { name: "Costs" }).click();
  await expect(page.getByText("From certified application")).toBeVisible();
  await expect(page.getByText("total $20,000.00")).toBeVisible(); // gross value; retention is still owed
  await expect(page.getByRole("button", { name: /^Reverse / })).toHaveCount(0);
});
