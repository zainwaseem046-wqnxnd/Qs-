import { expect, test } from "@playwright/test";
import { apiAs, registerOrg } from "./helpers";

test("security headers are sent and the content security policy blocks nothing the app needs", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (m) => { if (/Content Security Policy|Refused to/i.test(m.text())) violations.push(m.text()); });
  const res = await page.goto("/login");
  const h = res!.headers();
  expect(h["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(h["content-security-policy"]).toContain("object-src 'none'");
  expect(h["x-frame-options"]).toBe("DENY");
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["x-powered-by"]).toBeUndefined();

  await registerOrg(page, "Header Co");
  const project = await apiAs(page, "POST", "/projects", { number: "26-990", name: "Header Check", status: "active", sector: "commercial", delivery_method: "design_bid_build", contract_type: "lump_sum" });
  for (const path of ["/dashboard", "/projects", `/projects/${project.id}`, "/payment-applications", "/forecasting"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
  }
  const api = await page.request.get("/api/v1/health");
  expect(api.headers()["cache-control"]).toBe("no-store");
  expect(violations).toEqual([]);
});
