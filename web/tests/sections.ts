import type { Page } from "@playwright/test";

/** Expand the editor's checks and Advanced settings. */
export async function openSections(page: Page) {
  const dialog = page.getByRole("dialog");
  await dialog.locator("summary", { hasText: "Advanced" }).waitFor();
  await dialog
    .locator("details")
    .evaluateAll((all) =>
      all.forEach((el) => ((el as HTMLDetailsElement).open = true)),
    );
}
