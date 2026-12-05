import assert from "node:assert/strict";
import path from "node:path";

export async function verifyInterfaceLayout(browser, baseUrl, outputDir) {
  const context = await browser.newContext({ locale: "en-US", viewport: { width: 1440, height: 900 } });
  context.setDefaultTimeout(6_000);
  try {
    const settings = await context.newPage();
    await settings.goto(`${baseUrl}/settings?appearance=light&sidebarWidth=264`);
    await settings.getByRole("tab", { name: "Models & services" }).waitFor();
    const monitorLink = settings.getByRole("link", { name: "Browser monitor" });
    const monitor = await context.newPage();
    await monitor.goto(new URL(await monitorLink.getAttribute("href"), baseUrl).href);
    await monitor.getByRole("heading", { name: "Live interpretation" }).waitFor();
    const targetBefore = await monitor.getByRole("combobox", { name: "Switch target language" }).innerText();
    await settings.getByRole("button", { name: "Switch interface language to Simplified Chinese" }).click();
    await monitor.getByRole("heading", { name: "实时同传控制台" }).waitFor();
    const targetAfter = await monitor.getByRole("combobox", { name: "目标语言快速切换" }).innerText();
    assert.notEqual(targetBefore, targetAfter, "target language label should be localized");
    await settings.reload();
    await settings.getByRole("tab", { name: "字幕与外观" }).waitFor();
    assert.equal(await settings.locator("html").getAttribute("lang"), "zh-CN");
    await settings.getByRole("button", { name: "切换到英文界面" }).click();
    assert.equal(await settings.locator("html").getAttribute("lang"), "en");
    await settings.getByRole("tab", { name: "Captions & appearance" }).click();
    const preview = settings.getByRole("region", { name: "Live caption preview" });
    await preview.waitFor();
    const samples = await preview.locator(".preview-stage__subtitle [lang]").all();
    assert.equal(samples.length, 2, "preview should show the original and interpreted text");
    for (const sample of samples) assert.ok(await sample.getAttribute("lang"));
    for (const name of ["Original text size", "Translation text size"]) {
      await settings.getByRole("slider", { name, exact: true }).fill("48");
    }
    assert.deepEqual(await preview.locator(".preview-stage__subtitle [lang]").evaluateAll(
      (rows) => rows.map((row) => getComputedStyle(row).fontSize),
    ), ["48px", "48px"]);

    for (const [width, height, layout] of [
      [1440, 900, "side"], [1440, 580, "side"], [1051, 760, "stack"],
      [819, 580, "stack"], [390, 580, "stack"],
    ]) {
      await settings.setViewportSize({ width, height });
      await monitor.setViewportSize({ width, height });
      const geometry = await settings.evaluate(() => {
        const rail = document.querySelector(".settings-preview-rail");
        const form = document.querySelector(".settings-panel").getBoundingClientRect();
        const previewBounds = rail.getBoundingClientRect();
        const caption = document.querySelector(".preview-stage__subtitle");
        return {
          overflow: document.documentElement.scrollWidth > innerWidth || caption.scrollWidth > caption.clientWidth,
          widths: [document.documentElement.scrollWidth, innerWidth, caption.scrollWidth, caption.clientWidth],
          side: previewBounds.left >= form.right,
          above: previewBounds.bottom <= form.top,
          sticky: getComputedStyle(rail).position === "sticky",
        };
      });
      assert.equal(geometry.overflow, false, `settings overflow at ${width}×${height}: ${JSON.stringify(geometry)}`);
      assert.equal(layout === "side" ? geometry.side : geometry.above, true, `preview placement at ${width}×${height}`);
      assert.equal(geometry.sticky, layout === "side" && height >= 760);
      assert.equal(await monitor.evaluate(() => document.documentElement.scrollWidth > innerWidth), false,
        `monitor overflow at ${width}×${height}`);
    }

    await settings.screenshot({ path: path.join(outputDir, "settings-english-narrow.png"), fullPage: true });
    await monitor.screenshot({ path: path.join(outputDir, "monitor-english-narrow.png"), fullPage: true });
    await settings.setViewportSize({ width: 1440, height: 900 });
    await settings.locator(".settings-scroll").evaluate((el) => { el.scrollTop = 0; });
    await settings.getByRole("button", { name: "Dark mode" }).click();
    assert.equal(await settings.locator(".settings-shell").getAttribute("data-appearance"), "dark");
    await settings.screenshot({ path: path.join(outputDir, "settings-english-dark.png") });
    await settings.getByRole("button", { name: "Dark mode" }).click();
    await settings.getByRole("button", { name: "Switch interface language to Simplified Chinese" }).click();
    await settings.getByRole("tab", { name: "字幕与外观" }).waitFor();
    await settings.screenshot({ path: path.join(outputDir, "settings-chinese-light.png") });
  } finally {
    await context.close();
  }
}
