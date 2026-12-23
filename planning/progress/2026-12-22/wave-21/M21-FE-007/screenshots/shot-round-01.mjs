const OUT = 'F:/chongwu-projects/meeting-copilot/planning/progress/2026-12-22/wave-21/M21-FE-007/screenshots';
const BASE = 'http://127.0.0.1:5183/m21-fe-007-shot.html';

const task = await createTaskSpace('m21-fe-007-screens');
const page = task.page('p1');

async function shot(mode, theme, width, height, name) {
  await page.cdp('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await page.goto(`${BASE}?mode=${mode}&theme=${theme}`);
  const sel =
    mode === 'privacy'
      ? '[data-testid="privacy-consent-modal"]'
      : mode === 'import'
        ? '[data-testid="kb-import-scope-notice"]'
        : '[data-testid="settings-data-send-scope"]';
  await page.waitForSelector(sel, { timeout: 20000 });
  await page.waitForTimeout(500);
  const path = await page.screenshot({ path: `${OUT}/${name}` });
  console.log(JSON.stringify({ name, path }));
}

await shot('privacy', 'light', 1440, 900, 'privacy-light-1440x900.png');
await shot('privacy', 'dark', 1440, 900, 'privacy-dark-1440x900.png');
await shot('privacy', 'light', 1024, 640, 'privacy-light-small-1024x640.png');
await shot('privacy', 'dark', 1024, 640, 'privacy-dark-small-1024x640.png');
await shot('import', 'light', 1440, 900, 'import-light-1440x900.png');
await shot('import', 'dark', 1440, 900, 'import-dark-1440x900.png');
await shot('import', 'light', 1024, 640, 'import-light-small-1024x640.png');
await shot('import', 'dark', 1024, 640, 'import-dark-small-1024x640.png');
await shot('settings', 'light', 1440, 900, 'settings-scope-light-1440x900.png');
await shot('settings', 'dark', 1440, 900, 'settings-scope-dark-1440x900.png');
