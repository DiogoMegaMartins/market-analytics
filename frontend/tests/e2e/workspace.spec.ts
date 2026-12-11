import { expect, test } from "@playwright/test";

test("overview exposes the four main workspaces and primary navigation", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: /Clarity for/i })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Áreas de trabalho" })).toBeVisible();

  for (const name of ["Research & Evidence", "Valuation", "Investment Thesis", "Portfolio"]) {
    await expect(page.getByRole("link", { name: new RegExp(name) }).first()).toBeVisible();
  }

  await expect(page.getByRole("navigation", { name: "Navegação principal" })).toBeVisible();
});

test("login form enforces required credentials in the browser", async ({ page }) => {
  await page.goto("/login");

  const email = page.getByLabel("Endereço de email");
  const password = page.getByLabel("Password");
  await expect(email).toBeVisible();
  await expect(password).toBeVisible();

  await page.getByRole("button", { name: /Entrar no workspace/i }).click();
  await expect.poll(() => email.evaluate((node: HTMLInputElement) => node.validity.valid)).toBe(false);
  await expect(page).toHaveURL(/\/login$/);
});

test("login displays a safe authentication error when the API rejects credentials", async ({ page }) => {
  await page.route("**/api/v1/auth/token", async (route) => {
    await route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Credenciais inválidas." }),
    });
  });

  await page.goto("/login");
  await page.getByLabel("Endereço de email").fill("analyst@example.test");
  await page.getByLabel("Password").fill("invalid-test-password");
  await page.getByRole("button", { name: /Entrar no workspace/i }).click();

  await expect(page.getByText("Credenciais inválidas.", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});

test("successful login stores the CSRF token and opens the thesis workspace", async ({ page }) => {
  await page.route("**/api/v1/auth/token", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ csrf_token: "playwright-csrf-token" }),
    });
  });

  await page.goto("/login");
  await page.getByLabel("Endereço de email").fill("analyst@example.test");
  await page.getByLabel("Password").fill("disposable-playwright-password");
  await page.getByRole("button", { name: /Entrar no workspace/i }).click();

  await expect(page).toHaveURL(/\/thesis$/);
  await expect.poll(() => page.evaluate(() => sessionStorage.getItem("ma_csrf_token")))
    .toBe("playwright-csrf-token");
  await expect(page.getByRole("heading", { name: "Thesis Intelligence" })).toBeVisible();
});

test("protected thesis route sends an anonymous browser to login", async ({ page }) => {
  await page.goto("/thesis");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Iniciar sessão" })).toBeVisible();
});


const companySearchFixture = [{
  company: {
    id: "11111111-1111-4111-8111-111111111111",
    legal_name: "Example Holdings Inc.",
    display_name: "Example Holdings",
    status: "ACTIVE",
  },
  assets: [{
    id: "22222222-2222-4222-8222-222222222222",
    company_id: "11111111-1111-4111-8111-111111111111",
    asset_type: "COMMON_STOCK",
    name: "Example Holdings Class A",
    status: "ACTIVE",
  }],
  identifiers: [
    { asset_id: null, company_id: "11111111-1111-4111-8111-111111111111", identifier_type: "CIK", value: "0000123456" },
    { asset_id: "22222222-2222-4222-8222-222222222222", company_id: null, identifier_type: "TICKER", value: "EXMP" },
  ],
}];

async function prepareAuthenticatedWorkspace(page: import("@playwright/test").Page) {
  await page.addInitScript(() => sessionStorage.setItem("ma_csrf_token", "playwright-csrf-token"));
  await page.route("**/api/v1/assets/search?q=*", async route => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(companySearchFixture),
    });
  });
}

test("portfolio workspace searches and selects an authorized company and asset", async ({ page }) => {
  await prepareAuthenticatedWorkspace(page);
  await page.goto("/portfolio");

  await page.getByLabel("Pesquisar empresa").fill("EXMP");
  await page.getByRole("button", { name: "Pesquisar" }).click();

  await expect(page.getByLabel("Resultados (1)")).toBeVisible();
  await page.getByLabel("Resultados (1)").selectOption("11111111-1111-4111-8111-111111111111");
  await expect(page.getByText("Example Holdings Inc.", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Seleção de empresa e ativo" }).getByRole("combobox").nth(1)).toBeVisible();
  await page.getByRole("region", { name: "Seleção de empresa e ativo" }).getByRole("combobox").nth(1).selectOption("22222222-2222-4222-8222-222222222222");
  await expect(page.getByRole("region", { name: "Seleção de empresa e ativo" }).getByRole("combobox").nth(1)).toHaveValue("22222222-2222-4222-8222-222222222222");
});

test("valuation workspace searches and selects a company without manual UUID entry", async ({ page }) => {
  await prepareAuthenticatedWorkspace(page);
  await page.goto("/valuation");

  await page.getByLabel("Pesquisar empresa").fill("Example");
  await page.getByRole("button", { name: "Pesquisar" }).click();

  await expect(page.getByLabel("Resultados (1)")).toBeVisible();
  await page.getByLabel("Resultados (1)").selectOption("11111111-1111-4111-8111-111111111111");
  await expect(page.getByText("Example Holdings Inc.", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Pressupostos (JSON)")).toBeVisible();
});
