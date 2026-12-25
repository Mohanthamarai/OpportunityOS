import { cookies, headers } from "next/headers";
import { getRequestConfig } from "next-intl/server";

import {
  DEFAULT_UI_LOCALE,
  UI_LOCALE_COOKIE,
  isSupportedUiLocale,
  resolveAcceptLanguage,
} from "./config";

export default getRequestConfig(async () => {
  const cookieStore = await cookies();
  const headerStore = await headers();

  // Priority: valid cookie preference > Accept-Language q-value negotiation > English default.
  const fromCookie = cookieStore.get(UI_LOCALE_COOKIE)?.value;
  const fromHeader = headerStore.get("accept-language");
  const locale = isSupportedUiLocale(fromCookie)
    ? fromCookie
    : fromHeader
      ? resolveAcceptLanguage(fromHeader)
      : DEFAULT_UI_LOCALE;

  const messages = (await import(`../../messages/${locale}.json`)).default;
  return { locale, messages };
});
