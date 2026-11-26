import { expect, test } from "@playwright/test";

test("clicking Add counts up from zero", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Counter board" })).toBeVisible();
  const count = page.getByRole("status", { name: "Count" });
  await expect(count).toHaveText("0");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(count).toHaveText("1");
  await page.getByRole("button", { name: "Add" }).click();
  await expect(count).toHaveText("2");
});
