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


test("portfolio benchmark journey creates an index, records observations and reviews relative performance", async ({ page }) => {
  const companyId = "11111111-1111-4111-8111-111111111111";
  const portfolioId = "33333333-3333-4333-8333-333333333333";
  const benchmarkId = "44444444-4444-4444-8444-444444444444";
  const companyFixture = [{
    company: { id: companyId, legal_name: "Example Holdings Inc.", display_name: "Example Holdings", status: "ACTIVE" },
    assets: [],
    identifiers: [{ asset_id: null, company_id: companyId, identifier_type: "CIK", value: "0000123456" }],
  }];
  let benchmarkCreated = false;
  let observations: Array<Record<string, unknown>> = [];

  await page.addInitScript(() => sessionStorage.setItem("ma_csrf_token", "playwright-csrf-token"));
  await page.route("**/api/v1/**", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    if (path === "/api/v1/assets/search") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(companyFixture) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/portfolios` && method === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ portfolios: [{
        id: portfolioId, company_id: companyId, name: "Long-term holdings", base_currency: "USD", status: "ACTIVE", created_at: "2026-01-01T00:00:00Z",
      }] }) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/benchmarks` && method === "GET") {
      const benchmarks = benchmarkCreated ? [{
        id: benchmarkId, code: "SP500TR", name: "S&P 500 Total Return", currency: "USD",
        benchmark_type: "TOTAL_RETURN_INDEX", provider: "Official source",
        methodology: "Total return index; dividends reinvested", source_reference: null, is_active: true,
      }] : [];
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ benchmarks }) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/benchmarks` && method === "POST") {
      benchmarkCreated = true;
      await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({
        id: benchmarkId, code: "SP500TR", name: "S&P 500 Total Return", currency: "USD",
        benchmark_type: "TOTAL_RETURN_INDEX", provider: "Official source",
        methodology: "Total return index; dividends reinvested", source_reference: null, is_active: true,
      }) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/benchmarks/${benchmarkId}/observations` && method === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ observations }) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/benchmarks/${benchmarkId}/observations` && method === "POST") {
      observations = [...observations, { ...request.postDataJSON(), id: "55555555-5555-4555-8555-555555555555", recorded_at: "2026-12-12T00:00:00Z" }];
      await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(observations[0]) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/benchmarks/${benchmarkId}/quality`) {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        observation_count: observations.length, first_observation_date: "2026-01-01", last_observation_date: "2026-12-12",
        rules: { gap_basis: "calendar_days", max_gap_days: 7, anomaly_threshold_percent: "20", anomalies_are_review_only: true, source_reference_is_optional: true },
        summary: { gap_count: 0, anomaly_count: 0, provenance_issue_count: 0 }, gaps: [], anomalies: [], provenance_issues: [],
      }) });
      return;
    }
    if (path === `/api/v1/portfolio/companies/${companyId}/portfolios/${portfolioId}/performance/benchmark`) {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        portfolio_twr_percent: "12", benchmark_total_return_percent: "10",
        relative_return_percentage_points: "2", benchmark_start_level: "100",
        benchmark_end_level: "110", portfolio_coverage_status: "COMPLETE", limitations: [],
      }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({}) });
  });

  await page.goto("/portfolio");
  await page.getByLabel("Pesquisar empresa").fill("Example");
  await page.getByRole("button", { name: "Pesquisar" }).click();
  await page.getByLabel("Resultados (1)").selectOption(companyId);
  await page.getByRole("button", { name: "Carregar carteiras" }).click();
  await expect(page.getByLabel("Carteira")).toBeVisible();

  await page.getByText("Registar novo benchmark").click();
  await page.getByLabel("Código").fill("SP500TR");
  await page.getByPlaceholder("S&P 500 Total Return").fill("S&P 500 Total Return");
  await page.getByLabel("Fornecedor / origem").fill("Official source");
  await page.getByRole("button", { name: "Criar benchmark" }).click();
  await expect(page.getByText("Benchmark criado.")).toBeVisible();
  await expect(page.getByLabel("Benchmark (USD)")).toHaveValue(benchmarkId);

  await page.getByLabel("Nível do índice").fill("100");
  await page.getByLabel("Fonte", { exact: true }).fill("Official source");
  await page.getByRole("button", { name: "Adicionar observação" }).click();
  await expect(page.getByText("Observação registada; o histórico é append-only.")).toBeVisible();
  await expect(page.getByText("100", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Analisar qualidade", exact: true }).click();
  await expect(page.getByText("Intervalos longos", { exact: true })).toBeVisible();
  await expect(page.getByText("Problemas de proveniência", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Calcular performance relativa" }).click();
  await expect(page.getByText("Excesso de retorno")).toBeVisible();
  await expect(page.getByText("2,00%", { exact: true })).toBeVisible();
});
