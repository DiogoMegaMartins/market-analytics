import { expect, test } from "@playwright/test";

const email = process.env.MA_ACCEPTANCE_EMAIL;
const password = process.env.MA_ACCEPTANCE_PASSWORD;
const companyId = process.env.MA_ACCEPTANCE_COMPANY_ID;

test("authenticated browser creates a portfolio and reconciles a real PostgreSQL deposit", async ({ page }) => {
  test.skip(!email || !password || !companyId, "Requires the disposable authenticated PostgreSQL CI job.");

  await page.goto("/login");
  await page.getByLabel("Endereço de email").fill(email!);
  await page.getByLabel("Password").fill(password!);
  await page.getByRole("button", { name: /Entrar no workspace/i }).click();
  await expect(page).toHaveURL(/\/thesis$/);

  await page.goto("/portfolio");
  await expect(page.getByRole("heading", { name: "Portfolio Workspace" })).toBeVisible();

  await page.getByLabel("Pesquisar empresa").fill("CI acceptance own tenant");
  await page.getByRole("button", { name: "Pesquisar" }).click();
  const companyResults = page.getByLabel(/Resultados \(/);
  await expect(companyResults).toBeVisible();
  await companyResults.selectOption(companyId!);
  await expect(companyResults).toHaveValue(companyId!);

  await page.getByRole("button", { name: "Carregar carteiras" }).click();
  await page.locator("summary").filter({ hasText: "Criar carteira" }).click();
  const portfolioName = `CI browser portfolio ${Date.now()}`;
  await page.getByPlaceholder("Ex.: Long-term holdings").fill(portfolioName);
  await page.getByLabel("Moeda base").selectOption("USD");
  await page.getByRole("button", { name: "Criar carteira" }).click();

  const portfolioSelect = page.getByLabel("Carteira");
  await expect(portfolioSelect).toBeVisible();
  await expect(portfolioSelect).toContainText(portfolioName);
  const createdPortfolioOption = portfolioSelect.locator("option").filter({ hasText: portfolioName }).first();
  const createdPortfolioId = await createdPortfolioOption.getAttribute("value");
  expect(createdPortfolioId).toBeTruthy();
  await portfolioSelect.selectOption(createdPortfolioId!);

  await page.getByLabel("Tipo de movimento").selectOption("DEPOSIT");
  await page.getByLabel("Valor bruto (USD)").fill("1250.00");
  await page.getByLabel("Chave de idempotência").fill(`browser-e2e-${Date.now()}`);
  await page.getByRole("button", { name: "Registar movimento" }).click();

  await expect(page.getByRole("status").filter({ hasText: "Movimento registado no ledger imutável." })).toBeVisible();
  await expect(page.getByText(/1 movimentos incluídos/)).toBeVisible();
  await expect(page.getByText("BALANCED", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "DEPOSIT", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: /^1250,00\\s?US\\$/ })).toBeVisible();
});
