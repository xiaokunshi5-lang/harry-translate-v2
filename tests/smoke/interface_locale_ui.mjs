import assert from "node:assert/strict";
import path from "node:path";

const luminance = (color) => {
  const [r, g, b] = color.match(/[\d.]+/g).slice(0, 3).map(Number).map((channel) => {
    const normalized = channel / 255;
    return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

const contrast = (first, second) => {
  const [low, high] = [luminance(first), luminance(second)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05);
};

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

    const showPreview = settings.getByRole("button", { name: "Preview captions" });
    await settings.setViewportSize({ width: 520, height: 844 });
    await showPreview.waitFor();
    assert.equal(await showPreview.getAttribute("aria-expanded"), "false");
    assert.equal(await preview.isVisible(), false);
    const firstSetting = settings.getByRole("heading", { name: "Overlay & immersive mode" });
    await firstSetting.waitFor();
    assert.ok((await firstSetting.boundingBox()).y < 580, "compact settings should reach the first control group promptly");
    await settings.setViewportSize({ width: 521, height: 844 });
    await preview.waitFor();
    await settings.setViewportSize({ width: 390, height: 844 });
    await showPreview.click();
    await preview.waitFor();

    for (const [width, height, layout] of [
      [1920, 1080, "side"],
      [1440, 900, "side"], [1440, 580, "side"], [1051, 760, "stack"],
      [820, 580, "stack"],
      [819, 580, "stack"],
      [360, 580, "stack"], [390, 580, "stack"],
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
    const sidebarDivider = settings.getByRole("separator", { name: "Resize the settings sidebar" });
    const previewDivider = settings.getByRole("separator", { name: "Resize the caption preview" });
    const ratio = async (divider) => Number(await divider.getAttribute("aria-valuenow"));
    for (const [divider, delta] of [[sidebarDivider, 42], [previewDivider, -42]]) {
      const before = await ratio(divider);
      const box = await divider.boundingBox();
      assert.ok(box);
      const x = box.x + box.width / 2;
      const y = box.y + Math.min(60, box.height / 2);
      await settings.mouse.move(x, y);
      await settings.mouse.down();
      await settings.mouse.move(x + delta, y, { steps: 4 });
      await settings.mouse.up();
      assert.ok(await ratio(divider) > before, "drag should widen its pane");
    }
    const sidebarRatio = await ratio(sidebarDivider);
    const previewRatio = await ratio(previewDivider);
    for (const width of [1440, 1920]) {
      await settings.setViewportSize({ width, height: 940 });
      const widths = await settings.evaluate(() => {
        const widthOf = (selector) => document.querySelector(selector).getBoundingClientRect().width;
        return {
          sidebar: widthOf("#settings-sidebar") / widthOf(".settings-shell") * 100,
          preview: widthOf("#settings-preview") / widthOf(".settings-workspace") * 100,
        };
      });
      assert.ok(Math.abs(widths.sidebar - sidebarRatio) <= 0.1, "sidebar should scale with the viewport");
      assert.ok(Math.abs(widths.preview - previewRatio) <= 0.1, "preview ratio should scale with the workspace");
    }
    const columns = async () => settings.locator(".settings-workspace").evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
    assert.equal(await columns(), 2);
    await settings.getByRole("button", { name: "Hide caption preview" }).click();
    assert.equal(await columns(), 1);
    assert.equal(await preview.isVisible(), false);
    assert.equal(await previewDivider.isVisible(), false);
    await settings.getByRole("button", { name: "Preview captions" }).click();
    assert.equal(await columns(), 2);
    assert.equal(await ratio(previewDivider), previewRatio);
    await settings.reload();
    await settings.getByRole("tab", { name: "Captions & appearance" }).click();
    assert.equal(await ratio(sidebarDivider), sidebarRatio);
    assert.equal(await ratio(previewDivider), previewRatio);
    await previewDivider.press("Enter");
    assert.equal(await ratio(previewDivider), 36);
    await sidebarDivider.press("Enter");
    assert.equal(await ratio(sidebarDivider), 17);
    await settings.setViewportSize({ width: 1440, height: 900 });
    await settings.getByRole("button", { name: "Dark mode" }).click();
    assert.equal(await settings.locator(".settings-shell").getAttribute("data-appearance"), "dark");
    await settings.screenshot({ path: path.join(outputDir, "settings-english-dark.png"), timeout: 15000 });
    await settings.getByRole("button", { name: "Dark mode" }).click();
    await settings.getByRole("button", { name: "Switch interface language to Simplified Chinese" }).click();
    await settings.getByRole("tab", { name: "字幕与外观" }).waitFor();
    await settings.screenshot({ path: path.join(outputDir, "settings-chinese-light.png"), timeout: 15000 });
    const palette = [];
    for (const appearance of ["light", "dark"]) {
      await settings.goto(`${baseUrl}/settings?appearance=${appearance}`);
      const primary = settings.locator(".settings-button--primary").first();
      await primary.waitFor();
      const colors = await settings.evaluate(() => {
        const styles = (selector) => getComputedStyle(document.querySelector(selector));
        const action = styles(".settings-button--primary");
        const appearance = styles("#settings-appearance");
        const selected = styles(".settings-nav button[data-state='active']");
        const sidebar = styles(".settings-sidebar");
        return {
          primary: [action.color, action.backgroundColor],
          appearance: [appearance.color, appearance.backgroundColor],
          selected: [selected.color, selected.backgroundColor],
          sidebar: sidebar.backgroundImage,
          content: styles(".settings-shell").backgroundColor,
          copy: styles(".settings-shell").color,
        };
      });
      for (const element of ["primary", "appearance", "selected"]) {
        assert.ok(contrast(...colors[element]) >= 4.5, `${appearance}: ${element} contrast`);
      }
      assert.ok(contrast(colors.copy, colors.content) >= 4.5, `${appearance}: body text contrast`);
      if (appearance === "dark") {
        assert.equal(colors.content, "rgb(20, 22, 18)");
        assert.equal(colors.primary[1], "rgb(166, 231, 118)");
      }
      palette.push(colors);
      await settings.screenshot({ path: path.join(outputDir, `settings-palette-${appearance}.png`) });
    }
    assert.notEqual(palette[0].primary[1], palette[1].primary[1]);
    assert.notEqual(palette[0].sidebar, palette[1].sidebar);
    assert.notEqual(palette[0].content, palette[1].content);
  } finally {
    await context.close();
  }
}
