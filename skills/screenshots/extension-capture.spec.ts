// Throwaway screenshot spec for envoyai-chrome-plugin, copied by the /screenshots skill into a
// throwaway checkout as e2e/zz-shots-capture.spec.ts. Never committed.
//
// It loads the REAL extension build into headless Chromium, answers its API calls from a local
// server with example data, puts a signed-in user into the extension's storage, and opens a
// fake TMS page so the real sidebar injects itself. Build first, from the same checkout:
//
//   VITE_API_URL=http://127.0.0.1:47123 VITE_APP_URL=http://127.0.0.1:47123/app \
//     npx wxt build --mode development        # writes .output/chrome-mv3-dev
//
// Then: SHOTS_OUT=<folder> npx playwright test e2e/zz-shots-capture.spec.ts --reporter=line
//
// Per PR, edit only EXAMPLE DATA and the test body at the bottom.
import { test, chromium, type BrowserContext, type Page } from '@playwright/test';
import { createServer } from 'node:http';
import path from 'node:path';

const PORT = 47123; // must match VITE_API_URL in the build
const ORIGIN = `http://127.0.0.1:${PORT}`;
const OUT = process.env.SHOTS_OUT ?? path.resolve('shots');
const EXTENSION = path.resolve('.output/chrome-mv3-dev');

// ---------------------------------------------------------------- EXAMPLE DATA
const ORG = '11111111-1111-1111-1111-111111111111';
const USER = {
  id: '00000000-0000-0000-0000-000000000001',
  full_name: 'E2E Admin',
  email: 'e2e-admin@example.com',
  is_active: true,
  is_superuser: false,
  is_verified: true,
  has_system_access: false,
  has_demo_access: false,
  created_at: '2024-01-01T00:00:00Z',
  phone_number_id: null,
  phone_number: null,
  organizations: [
    {
      organization_id: ORG,
      organization_name: 'E2E Test Org',
      role: 'admin',
      joined_at: '2024-01-01T00:00:00Z',
      is_demo: false,
    },
  ],
};
const LOAD = {
  id: 'load_24442444-0000-4000-8000-000000000001',
  load_number: '5709370',
  equipment_type: 'van',
  mode: 'tl',
  max_buy_rate: 2500,
  posted_rate: 2000,
  is_posted: true,
  load_status: 'available',
  stops: [
    { stop_type: 'pickup', stop_number: 1, city: 'Chicago', state: 'IL' },
    { stop_type: 'dropoff', stop_number: 2, city: 'Dallas', state: 'TX' },
  ],
  special_instructions: [],
  reference_numbers: [],
};
// `METHOD /path` (no query string) -> JSON body. Anything not listed answers 404 and is printed at
// the end, so a screen showing "not mocked" or an empty state names the call to add here.
const API: Record<string, unknown> = {
  'GET /api/auth/me': USER,
  'GET /api/browser-extension/domains': ['127.0.0.1'],
  'POST /api/browser-extension/identify': { method: 'url', load: LOAD },
  [`GET /api/v1/loads/${LOAD.id}`]: LOAD,
  'GET /api/v1/offers': { data: [] },
};
// ----------------------------------------------------------------------------

const unmocked = new Set<string>();
const server = createServer((request, response) => {
  const route = `${request.method} ${(request.url ?? '').split('?')[0]}`;
  if (route.startsWith('GET /tms')) {
    response.setHeader('Content-Type', 'text/html');
    response.end(
      `<html><head><title>TMS load ${LOAD.load_number}</title></head>` +
        `<body style="font-family:sans-serif;margin:0"><h1 style="padding:24px">Load ${LOAD.load_number}</h1></body></html>`
    );
    return;
  }
  response.setHeader('Content-Type', 'application/json');
  if (route in API) {
    response.end(JSON.stringify(API[route]));
    return;
  }
  unmocked.add(route);
  response.statusCode = 404;
  response.end(JSON.stringify({ detail: 'not mocked' }));
});

let context: BrowserContext;

test.beforeAll(async () => {
  await new Promise<void>((resolve) => server.listen(PORT, '127.0.0.1', resolve));
  context = await chromium.launchPersistentContext('', {
    channel: 'chromium',
    headless: true,
    viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXTENSION}`, `--load-extension=${EXTENSION}`],
  });
  const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent('serviceworker'));
  // Signed in: the sidebar and popup read this from storage instead of signing in.
  await worker.evaluate(
    async ({ user, org }) => {
      await chrome.storage.local.set({
        authState: { isAuthenticated: true, user },
        selectedOrganizationId: org,
        onboardingCompleted: true,
      });
    },
    { user: USER, org: ORG }
  );
});

test.afterAll(async () => {
  if (unmocked.size) console.log(`unmocked API calls:\n  ${[...unmocked].join('\n  ')}`);
  await context?.close();
  server.close();
});

/** A TMS page on the fake API's origin, which the build already grants, so the sidebar injects. */
async function openTmsPage(): Promise<Page> {
  const page = await context.newPage();
  await page.goto(`${ORIGIN}/tms/load/${LOAD.load_number}`);
  await page.getByText('Envoy AI').first().waitFor();
  return page;
}

/** The popup, opened as a page (it has no toolbar to click in headless Chromium). */
async function openPopup(): Promise<Page> {
  const worker = context.serviceWorkers()[0];
  const page = await context.newPage();
  await page.setViewportSize({ width: 400, height: 600 });
  await page.goto(`chrome-extension://${new URL(worker.url()).host}/popup.html`);
  return page;
}

/** The sidebar alone. Its host element has no size, so crop to its largest panel. */
async function shootSidebar(page: Page, file: string): Promise<void> {
  const clip = await page.evaluate(() => {
    const root = document.querySelector('envoyai-sidebar')?.shadowRoot;
    const boxes = [...(root?.querySelectorAll('*') ?? [])]
      .map((element) => element.getBoundingClientRect())
      .filter((box) => box.width > 300 && box.height > 600);
    const box = boxes[0];
    return box && { x: box.x, y: box.y, width: box.width, height: box.height };
  });
  if (!clip) throw new Error('the sidebar did not render');
  await page.screenshot({ path: path.join(OUT, file), clip });
}

test('capture', async () => {
  // Drive the screen into the changed state, then shoot it. Playwright locators reach into the
  // sidebar's shadow root on their own. Example: the load's Offers panel.
  const page = await openTmsPage();
  await page.getByRole('button', { name: /Offers/ }).first().click();
  await page.waitForTimeout(1000);
  await shootSidebar(page, '1-offers-after.png');

  const popup = await openPopup();
  await popup.waitForTimeout(1000);
  await popup.screenshot({ path: path.join(OUT, '2-popup-after.png') });
});
