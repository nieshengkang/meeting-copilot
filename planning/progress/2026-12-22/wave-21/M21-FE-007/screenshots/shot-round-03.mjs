const OUT = 'F:/chongwu-projects/meeting-copilot/planning/progress/2026-12-22/wave-21/M21-FE-007/screenshots';
const BASE = 'http://127.0.0.1:5183/m21-fe-007-shot.html';
const task = await useTaskSpace('m21-fe-007-screens');
const page = task.page('p1');

async function shot(mode, theme, width, height, name, sel) {
  await page.cdp('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  await page.evaluate((u) => { location.href = u; }, `${BASE}?mode=${mode}&theme=${theme}`);
  await page.waitForSelector(sel, { timeout: 30000 });
  await page.waitForTimeout(400);
  console.log(name, await page.screenshot({ path: `${OUT}/${name}` }));
}

await shot('privacy', 'dark', 1440, 900, 'privacy-dark-1440x900.png', '[data-testid="privacy-consent-modal"]');
await shot('privacy', 'light', 1024, 640, 'privacy-light-small-1024x640.png', '[data-testid="privacy-consent-modal"]');
await shot('privacy', 'dark', 1024, 640, 'privacy-dark-small-1024x640.png', '[data-testid="privacy-consent-modal"]');
await shot('import', 'light', 1440, 900, 'import-light-1440x900.png', '[data-testid="kb-import-scope-notice"]');
await shot('import', 'dark', 1440, 900, 'import-dark-1440x900.png', '[data-testid="kb-import-scope-notice"]');
await shot('import', 'light', 1024, 640, 'import-light-small-1024x640.png', '[data-testid="kb-import-scope-notice"]');
await shot('import', 'dark', 1024, 640, 'import-dark-small-1024x640.png', '[data-testid="kb-import-scope-notice"]');
await shot('settings', 'light', 1440, 900, 'settings-scope-light-1440x900.png', '[data-testid="settings-data-send-scope"]');
await shot('settings', 'dark', 1440, 900, 'settings-scope-dark-1440x900.png', '[data-testid="settings-data-send-scope"]');
