const task = await useTaskSpace('m21-fe-007-screens');
const page = task.page('p1');
console.log('url:', await page.url());
console.log('title:', await page.title());
console.log('ready:', await page.evaluate(() => document.readyState));
console.log('text:', await page.evaluate(() => document.body.innerText.slice(0, 500)));
try {
  await page.waitForSelector('[data-testid="privacy-consent-modal"]', { timeout: 30000 });
  console.log('modal appeared');
  console.log(await page.screenshot({ path: 'F:/chongwu-projects/meeting-copilot/planning/progress/2026-12-22/wave-21/M21-FE-007/screenshots/privacy-light-1440x900.png' }));
} catch (err) {
  console.log('ERR', String(err));
  console.log(await page.snapshot());
}
