import { expect, test } from "./support/test";
import type { Dialog, Route } from "@playwright/test";

const PAYLOADS = [
  '<img src=x onerror="alert(1)">',
  '<svg onload="alert(2)"></svg>',
  "</span><script>alert(3)</script>",
  '<a href="javascript:alert(4)">open</a>',
];

const cardMessages = PAYLOADS.map((payload, index) => ({
  id: `tm_xss_card_${index}`,
  ts: new Date(Date.UTC(2026, 11, 11, 10, index)).toISOString(),
  channel: "XSS regression test",
  text: payload,
  link: `/approvals/apr_xss_${index}`,
  run_id: null,
  approval_id: null,
  card: {
    type: "AdaptiveCard",
    version: "1.4",
    fallbackText: "An approval request is waiting.",
    body: [
      { type: "RichTextBlock", inlines: [{ type: "TextRun", text: payload }] },
    ],
    actions: [
      {
        type: "Action.OpenUrl",
        title: "Open in portal",
        url: "javascript:alert(1)",
      },
    ],
  },
}));

const plainMessage = {
  id: "tm_xss_plain_0",
  ts: new Date(Date.UTC(2026, 11, 11, 10, PAYLOADS.length)).toISOString(),
  channel: "XSS regression test",
  text: '<img src=x onerror="alert(5)"><a href="javascript:alert(6)">plain link</a>',
  link: "/approvals/apr_xss_plain_0",
  run_id: null,
  approval_id: null,
  card: null,
};

const messages = [...cardMessages, plainMessage];

test("untrusted card text stays text in the browser and the live page sends a strict CSP", async ({
  page,
}) => {
  const dialogs: string[] = [];
  page.on("dialog", (dialog: Dialog) => {
    dialogs.push(`${dialog.type()}: ${dialog.message()}`);
    void dialog.dismiss();
  });

  await page.route("**/api/v1/teams-stub/messages", (route: Route) =>
    route.fulfill({ json: { messages } }),
  );

  const response = await page.goto("/");
  const csp = response?.headers()["content-security-policy"] ?? "";
  expect(csp).toContain("script-src 'self'");
  expect(csp).not.toMatch(/unsafe-inline|unsafe-eval/i);

  await page.getByRole("button", { name: /^Teams, practice copy/ }).click();
  const rows = page.locator('ol[aria-label="Messages"] > li');
  await expect(rows).toHaveCount(messages.length);

  for (const [index, message] of messages.entries()) {
    const row = rows.nth(index);
    await expect(row).toContainText(message.text);
    await expect(
      row.locator('img[src="x"], svg[onload], script, a[href^="javascript:"]'),
    ).toHaveCount(0);
    await expect(row.getByRole("link", { name: "Open in portal" })).toHaveCount(
      0,
    );
  }

  expect(dialogs).toEqual([]);
});
