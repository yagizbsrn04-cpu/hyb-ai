"use client";
import Link from "next/link";
import { useI18n } from "@/lib/i18n";
export default function NotFound() {
  const { t } = useI18n();
  return <div className="p-8"><h1>{t("err.page")}</h1><p className="my-3 text-soft">{t("err.pageHelp")}</p><Link href="/" className="font-medium text-accent underline">{t("nav.home")}</Link></div>;
}
