import { describe, expect, it } from "vitest";
import { addMoney, fromCents, toCents } from "./decimal";

describe("exact money arithmetic", () => {
  it("converts to and from cents without floats", () => {
    expect(toCents("1234.50")).toBe(123450n);
    expect(toCents("-0.05")).toBe(-5n);
    expect(toCents("7")).toBe(700n);
    expect(fromCents(-5n)).toBe("-0.05");
    expect(fromCents(123450n)).toBe("1234.50");
  });
  it("adds signed amounts exactly", () => {
    expect(addMoney("0.10", "0.20")).toBe("0.30");
    expect(addMoney("95000.00", "50000.00")).toBe("145000.00");
    expect(addMoney("-10.10", "5.05")).toBe("-5.05");
    expect(addMoney("99999999999999999.99", "0.01")).toBe("100000000000000000.00");
  });
});
