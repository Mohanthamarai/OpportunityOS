import { cookies, headers } from "next/headers";
import { getRequestConfig } from "next-intl/server";

import { DEFAULT_UI_LOCALE, UI_LOCALE_COOKIE, resolveUiLocale } from "./config";

export default getRequestConfig(async () => {
  const cookieStore = await cookies();
  const headerStore = await headers();

  const fromCookie = cookieStore.get(UI_LOCALE_COOKIE)?.value;
  const fromHeader = headerStore.get("accept-language");
  const locale = fromCookie
    ? resolveUiLocale(fromCookie)
    : fromHeader
      ? resolveUiLocale(fromHeader)
      : DEFAULT_UI_LOCALE;

  const messages = (await import(`../../messages/${locale}.json`)).default;
  return { locale, messages };
});
