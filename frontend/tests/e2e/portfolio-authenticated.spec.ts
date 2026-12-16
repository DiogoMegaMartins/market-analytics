import { expect, test } from "@playwright/test";

const email = process.env.MA_ACCEPTANCE_EMAIL;
const password = process.env.MA_ACCEPTANCE_PASSWORD;
const companyName = process.env.MA_ACCEPTANCE_COMPANY_NAME;

test("authenticated portfolio journey uses the live API and disposable PostgreSQL", async ({ page }) => {
  test.skip(!email || !password || !companyName, "Requires disposable authenticated CI credentials.");

  await page.goto("/login");
  await page.getByLabel("Endereço de email").fill(email!);
  await page.getByLabel("Password").fill(password!);
  await page.getByRole("button", { name: /Entrar no workspace/i }).click();
  await expect(page).toHaveURL(/\/thesis$/);
  await expect.poll(() => page.evaluate(() => sessionStorage.getItem("ma_csrf_token"))).not.toBeNull();

  await page.goto("/portfolio");
  await page.getByLabel("Pesquisar empresa").fill(companyName!);
  await page.getByRole("button", { name: "Pesquisar" }).click();
  await expect(page.getByLabel(/Resultados \(/)).toBeVisible();
  await page.getByLabel(/Resultados \(/).selectOption({ label: new RegExp(companyName!.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) });
  await expect(page.getByText(companyName!, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Carregar carteiras" }).click();
  const portfolioName = `Browser acceptance ${Date.now()}`;
  await page.getByText("Criar carteira", { exact: true }).click();
  await page.getByLabel("Nome", { exact: true }).fill(portfolioName);
  await page.getByRole("button", { name: "Criar carteira" }).click();
  await expect(page.getByLabel("Carteira")).toContainText(portfolioName);

  await page.getByLabel("Tipo de movimento").selectOption("DEPOSIT");
  await page.getByLabel("Valor bruto (USD)").fill("875.50");
  await page.getByLabel("Chave de idempotência").fill(`browser-acceptance-${Date.now()}-${Math.random().toString(16).slice(2)}`);
  await page.getByRole("button", { name: "Registar movimento" }).click();
  await expect(page.getByText("Movimento registado no ledger imutável.")).toBeVisible();
  await expect(page.getByText("875,50 US$", { exact: false }).first()).toBeVisible();

  await page.getByRole("button", { name: "Atualizar snapshot e histórico" }).click();
  await expect(page.getByText(/1 movimentos incluídos/)).toBeVisible();
  await expect(page.getByText("BALANCED", { exact: true })).toBeVisible();
});
