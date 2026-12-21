import { expect, test, type Page } from "@playwright/test";

// Учётки и активную категорию готовят заранее в тестовой среде (см. README).
const env = (name: string) => {
  const value = process.env[name];
  if (!value) throw new Error(`Задайте ${name}`);
  return value;
};

async function signIn(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Пароль").fill(password);
  await page.getByRole("button", { name: "Войти" }).click();
  await expect(page.getByRole("heading", { name: "Заявки" })).toBeVisible();
}

test("заявка проходит от регистрации до решения", async ({ browser }) => {
  const title = `E2E ${Date.now()}`;
  const [client, admin, reviewer] = await Promise.all(
    [0, 1, 2].map(async () => (await browser.newContext()).newPage()),
  );

  const password = `e2e-${crypto.randomUUID()}`;
  await client.goto("/register");
  await client.getByLabel("Email").fill(`client-${Date.now()}@example.com`);
  await client.getByLabel("Пароль", { exact: true }).fill(password);
  await client.getByLabel("Повторите пароль").fill(password);
  await client.getByRole("button", { name: "Зарегистрироваться" }).click();

  await client.getByRole("link", { name: "Новая заявка" }).click();
  await client.getByLabel("Тема").fill(title);
  await client.getByLabel("Описание").fill("Проверьте условия расторжения договора.");
  await client.getByRole("button", { name: "Сохранить черновик" }).click();
  await expect(client.getByRole("button", { name: "Отправить", exact: true })).toBeVisible();
  await client.reload();
  await expect(client.getByLabel("Тема")).toHaveValue(title);
  await client.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(client.getByText("Отправлена", { exact: true })).toBeVisible();
  const url = client.url();

  await signIn(admin, env("E2E_ADMIN_EMAIL"), env("E2E_ADMIN_PASSWORD"));
  await admin.goto(url);
  await admin.getByLabel("Проверяющий").selectOption({ label: env("E2E_REVIEWER_EMAIL") });
  await admin.getByRole("button", { name: "Назначить" }).click();
  await expect(admin.getByRole("button", { name: "Переназначить" })).toBeVisible();

  await signIn(reviewer, env("E2E_REVIEWER_EMAIL"), env("E2E_REVIEWER_PASSWORD"));
  await reviewer.goto(url);
  await reviewer.getByRole("button", { name: "Начать рассмотрение" }).click();
  await reviewer.getByLabel("Сообщение").fill("Служебная проверка");
  await reviewer.getByLabel("Служебная заметка").check();
  await reviewer.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(reviewer.getByText("Служебная проверка")).toBeVisible();
  await reviewer.getByLabel("Причина").fill("Уточните дату");
  await reviewer.getByRole("button", { name: "Вернуть на уточнение" }).click();
  await expect(reviewer.getByText("Нужны уточнения", { exact: true })).toBeVisible();

  await client.reload();
  await expect(client.getByText("Уточните дату")).toBeVisible();
  await expect(client.getByText("Служебная проверка")).toHaveCount(0);
  const updated = "Дата договора: 1 декабря. Проверьте расторжение.";
  await client.getByLabel("Описание").fill(updated);
  await client.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(client.getByText("Отправлена", { exact: true })).toBeVisible();

  await reviewer.reload();
  await expect(reviewer.getByText(updated, { exact: true })).toBeVisible();
  await reviewer.getByRole("button", { name: "Начать рассмотрение" }).click();
  await reviewer.getByRole("button", { name: "Завершить" }).click();
  await expect(reviewer.getByText("Завершена", { exact: true })).toBeVisible();

  await client.reload();
  await expect(client.getByText("Завершена", { exact: true })).toBeVisible();
  await expect(client.getByRole("button", { name: "Сохранить" })).toHaveCount(0);

  await client.context().clearCookies();
  await client.getByRole("link", { name: "Заявки" }).click();
  await expect(client.getByRole("heading", { name: "Вход" })).toBeVisible();
});
