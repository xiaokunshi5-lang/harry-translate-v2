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
    const openPreferences = (page, name = "Interface preferences") => page.getByRole("button", { name, exact: true }).click();
    const choosePreference = (page, name) => page.getByRole("dialog").getByText(name, { exact: true }).click();
    const closePreferences = (page) => page.keyboard.press("Escape");
    const settings = await context.newPage();
    await settings.goto(`${baseUrl}/settings?appearance=light&sidebarWidth=264`);
    await settings.getByRole("tab", { name: "Models & services" }).waitFor();
    const monitorLink = settings.getByRole("link", { name: "Browser monitor" });
    const monitor = await context.newPage();
    await monitor.goto(new URL(await monitorLink.getAttribute("href"), baseUrl).href);
    await monitor.getByRole("heading", { name: "Live interpretation" }).waitFor();
    const targetBefore = await monitor.getByRole("combobox", { name: "Switch target language" }).innerText();
    await openPreferences(settings);
    await choosePreference(settings, "简体中文");
    await closePreferences(settings);
    await monitor.getByRole("heading", { name: "实时同传控制台" }).waitFor();
    const targetAfter = await monitor.getByRole("combobox", { name: "目标语言快速切换" }).innerText();
    assert.notEqual(targetBefore, targetAfter, "target language label should be localized");
    await settings.reload();
    await settings.getByRole("tab", { name: "字幕与外观" }).waitFor();
    assert.equal(await settings.locator("html").getAttribute("lang"), "zh-CN");
    await openPreferences(settings, "界面偏好");
    await choosePreference(settings, "English");
    await closePreferences(settings);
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

    await settings.screenshot({ path: path.join(outputDir, "settings-english-narrow.png"), timeout: 12000 });
    await monitor.screenshot({ path: path.join(outputDir, "monitor-english-narrow.png"), timeout: 12000 });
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
    await openPreferences(settings);
    await choosePreference(settings, "Dark mode");
    assert.equal(await settings.locator(".settings-shell").getAttribute("data-appearance"), "dark");
    await closePreferences(settings);
    assert.equal(await settings.locator(".workspace-preferences-trigger").evaluate((el) => el === document.activeElement), true);
    await settings.screenshot({ path: path.join(outputDir, "settings-english-dark.png"), timeout: 15000 });
    await openPreferences(settings);
    await choosePreference(settings, "Light mode");
    await choosePreference(settings, "简体中文");
    await closePreferences(settings);
    await settings.getByRole("tab", { name: "字幕与外观" }).waitFor();
    await settings.screenshot({ path: path.join(outputDir, "settings-chinese-light.png"), timeout: 15000 });

    const palettes = [["lime", "青柠"], ["pine", "松绿"], ["graphite", "石墨"], ["ice", "冰蓝"], ["prism", "虹彩玻璃"]];
    const paletteColors = new Map();
    await settings.goto(`${baseUrl}/settings?appearance=light`);
    await settings.locator(".settings-button--primary").first().waitFor();
    await openPreferences(settings, "界面偏好");
    for (const [appearance, label] of [["light", "浅色外观"], ["dark", "夜间模式"]]) {
      await choosePreference(settings, label);
      for (const [palette, name] of palettes) {
        await choosePreference(settings, name);
        assert.equal(await settings.locator(".settings-shell").getAttribute("data-theme"), palette);
        if (palette === "graphite" && appearance === "light") {
          const sidebar = settings.locator("#settings-sidebar");
          const background = () => sidebar.evaluate((el) => getComputedStyle(el).backgroundImage);
          const contrasting = await background();
          await choosePreference(settings, "同色侧栏");
          assert.equal(await sidebar.getAttribute("data-sidebar-contrast"), "integrated");
          assert.match(await background(), /rgb\(235, 235, 237\).*rgb\(244, 244, 245\)/);
          assert.notEqual(await background(), contrasting);
          await choosePreference(settings, "对比侧栏");
          assert.equal(await background(), contrasting);
        }
        const colors = await settings.evaluate(() => {
          const styles = (selector) => getComputedStyle(document.querySelector(selector));
          const action = styles(".settings-button--primary");
          const trigger = styles(".workspace-preferences-trigger");
          const selected = styles(".settings-nav button[data-state='active']");
          const shell = styles(".settings-shell");
          return {
            primary: [action.color, action.backgroundColor],
            trigger: [trigger.color, trigger.backgroundColor],
            selected: [selected.color, selected.backgroundColor],
            body: [shell.color, shell.backgroundColor],
            detail: shell.getPropertyValue("--palette-detail").trim(),
          };
        });
        for (const element of ["primary", "trigger", "selected", "body"]) {
          // Convert CSS Color 4 output from color-mix() to RGB for the contrast helper.
          const rgb = (value) => value.startsWith("color(srgb ")
            ? `rgb(${value.slice(11, -1).split(" ").slice(0, 3).map((v) => Math.round(Number(v) * 255)).join(", ")})`
            : value;
          assert.ok(contrast(...colors[element].map(rgb)) >= 4.5, `${appearance}/${palette}: ${element} contrast ${colors[element]}`);
        }
        paletteColors.set(`${appearance}/${palette}`, colors);
      }
      assert.equal(new Set(palettes.map(([palette]) => paletteColors.get(`${appearance}/${palette}`).primary[1])).size, palettes.length);
    }
    assert.equal(paletteColors.get("dark/lime").body[1], "rgb(20, 22, 18)");
    assert.equal(paletteColors.get("dark/lime").primary[1], "rgb(166, 231, 118)");

    await settings.goto(`${baseUrl}/settings`);
    await monitor.goto(`${baseUrl}/`);
    await openPreferences(settings, "界面偏好");
    await settings.setViewportSize({ width: 390, height: 580 });
    await choosePreference(settings, "同色侧栏");
    const sidebar = settings.locator("#settings-sidebar");
    assert.equal(await sidebar.getAttribute("data-sidebar-contrast"), "integrated");
    await choosePreference(settings, "虹彩玻璃");
    await choosePreference(settings, "跟随系统");
    await settings.emulateMedia({ colorScheme: "dark" });
    await settings.locator('.settings-shell[data-theme="prism"][data-appearance="dark"]').waitFor();
    const dialog = settings.getByRole("dialog");
    assert.equal(await dialog.getByRole("radio", { name: "虹彩玻璃" }).isChecked(), true);
    const swatches = await dialog.locator(".workspace-preferences__sample").evaluateAll((samples) =>
      samples.map((sample) => ({ theme: sample.dataset.themeSample, surface: getComputedStyle(sample).backgroundImage })),
    );
    assert.deepEqual(swatches.filter(({ surface }) => surface !== "none").map(({ theme }) => theme), ["prism"]);
    assert.equal(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().bottom <= innerHeight), true);
    await closePreferences(settings);
    await monitor.locator('.monitor-shell[data-theme="prism"]').waitFor();
    await openPreferences(monitor, "界面偏好");
    await choosePreference(monitor, "冰蓝");
    await settings.locator('.settings-shell[data-theme="ice"]').waitFor();
    await settings.reload();
    await settings.locator('.settings-shell[data-theme="ice"][data-appearance="dark"]').waitFor();

    assert.equal(await sidebar.getAttribute("data-sidebar-contrast"), "integrated");

    await openPreferences(settings, "界面偏好");
    await choosePreference(settings, "English");
    await closePreferences(settings);
    await settings.evaluate(() => localStorage.removeItem("harry.settings.layout.sidebar"));
    await settings.setViewportSize({ width: 1155, height: 1253 });
    await settings.goto(`${baseUrl}/settings?appearance=dark&sidebarWidth=152`);
    await settings.getByRole("button", { name: "Interface preferences" }).waitFor();
    const railGeometry = await sidebar.evaluate((rail) => {
      const trigger = rail.querySelector(".workspace-preferences-trigger");
      return {
        railFits: rail.scrollWidth <= rail.clientWidth,
        buttonFits: trigger.scrollWidth <= trigger.clientWidth,
        tabHeights: [...new Set([...rail.querySelectorAll('[role="tab"]')].map((tab) => tab.offsetHeight))],
      };
    });
    assert.ok(railGeometry.railFits && railGeometry.buttonFits);
    assert.equal(railGeometry.tabHeights.length, 1, "compact English navigation should align");

    await settings.setViewportSize({ width: 1097, height: 977 });
    await settings.goto(`${baseUrl}/settings?appearance=dark&sidebarWidth=246`);
    await settings.getByRole("tab", { name: "Audio & languages" }).click();
    const topbarLayout = () => settings.locator(".settings-topbar").evaluate((header) => {
      const title = header.querySelector(".settings-topbar__title");
      const status = header.querySelector(".settings-engine-pill");
      const grid = getComputedStyle(header);
      return {
        areas: grid.gridTemplateAreas,
        grouped: !!status.closest(".settings-realtime-switch__heading"),
        fits: header.scrollWidth <= header.clientWidth && title.scrollWidth <= title.clientWidth,
      };
    });
    assert.deepEqual(await topbarLayout(), { areas: '"title realtime display"', grouped: true, fits: true });
    await settings.setViewportSize({ width: 640, height: 640 });
    assert.deepEqual(await topbarLayout(), { areas: '"title title" "realtime display"', grouped: true, fits: true });
    await settings.setViewportSize({ width: 390, height: 580 });
    assert.deepEqual(await topbarLayout(), { areas: '"title display" "realtime realtime"', grouped: true, fits: true });
    await openPreferences(settings);
    await choosePreference(settings, "简体中文");
    await closePreferences(settings);
    await settings.setViewportSize({ width: 874, height: 1009 });
    assert.deepEqual(await topbarLayout(), { areas: '"title realtime display"', grouped: true, fits: true });
    await openPreferences(settings, "界面偏好");
    await choosePreference(settings, "English");
    await closePreferences(settings);

    await monitor.route("**/api/health", async (route) => {
      const health = await route.fetch();
      await route.fulfill({ response: health, json: { ...await health.json(), needs_setup: false } });
    });
    await monitor.routeWebSocket("**/ws/main", (socket) => {
      socket.send(JSON.stringify({ type: "subtitle", source_text: "Conference begins now", target_text: "会议现在开始".repeat(18) + " extended caption sizing case".repeat(12) }));
    });
    await monitor.setViewportSize({ width: 390, height: 580 });
    await monitor.goto(`${baseUrl}/?appearance=light&theme=lime`);
    const captionFrame = monitor.locator(".monitor-caption-frame");
    const captionTools = captionFrame.locator(".monitor-caption-frame__tools");
    const captionTrigger = captionFrame.getByRole("button", { name: "Caption settings", exact: true });
    await captionTrigger.waitFor();
    const toolbarColors = await captionTools.evaluate((toolbar) => {
      const surface = getComputedStyle(toolbar.closest(".monitor-caption-frame")).backgroundColor;
      return [...toolbar.querySelectorAll("button")].map((button) => [getComputedStyle(button).color, surface]);
    });
    assert.ok(toolbarColors.every(([ink, surface]) => contrast(ink, surface) >= 4.5));
    assert.equal(await captionTools.evaluate((toolbar) => toolbar.scrollWidth <= toolbar.clientWidth), true);

    const translation = captionFrame.locator(".monitor-subtitle-row--target");
    const original = captionFrame.locator(".monitor-subtitle-row--source");
    await translation.waitFor();
    const baseSize = await translation.evaluate((row) => parseFloat(getComputedStyle(row).fontSize));
    const fullscreenButton = captionFrame.getByRole("button", { name: "Full screen", exact: true });
    const fullscreenContrast = async (button) => {
      const colors = await button.evaluate((el) => {
        const style = getComputedStyle(el);
        return [style.color, getComputedStyle(el.querySelector("svg")).color, style.backgroundColor];
      });
      assert.ok(contrast(colors[0], colors[2]) >= 4.5 && contrast(colors[1], colors[2]) >= 4.5,
        `Full-screen control contrast: ${JSON.stringify(colors)}`);
    };
    await fullscreenButton.hover();
    await fullscreenContrast(fullscreenButton);
    await fullscreenButton.click();
    await captionTrigger.click();
    const captionDialog = captionFrame.getByRole("dialog", { name: "Caption settings" });
    await captionDialog.getByText("Translation", { exact: true }).click();
    await captionDialog.getByText("Larger", { exact: true }).click();
    await captionDialog.getByRole("button", { name: "Close caption settings" }).click();
    assert.equal(await original.count(), 0);
    await monitor.waitForFunction((expectedSize) => {
      const row = document.querySelector(".monitor-subtitle-row--target");
      return row && parseFloat(getComputedStyle(row).fontSize) === expectedSize;
    }, baseSize * 1.25);
    assert.equal(await translation.evaluate((row) => row.scrollWidth <= row.clientWidth), true,
      "long captions should wrap at the larger size in full screen");
    const exitFullscreen = captionFrame.getByRole("button", { name: "Exit full screen", exact: true });
    await exitFullscreen.hover();
    await fullscreenContrast(exitFullscreen);
    await exitFullscreen.click();
  } finally {
    await context.close();
  }
}
