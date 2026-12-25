import { getRequestConfig } from "next-intl/server";

import enMessages from "../../messages/en.json";
import { DEFAULT_UI_LOCALE } from "./config";

/**
 * English-only UI locale config (avoids unnecessary cookies()/headers() dynamic rendering).
 * Multilingual opportunity data, source-language provenance, and search remain unaffected.
 */
export default getRequestConfig(async () => {
  return {
    locale: DEFAULT_UI_LOCALE,
    messages: enMessages,
  };
});
