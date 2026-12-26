"use client";

import { useQuery } from "@tanstack/react-query";
import { CitizenBar } from "@/components/shell/citizen-bar";
import { ErrorState, LoadingRows } from "@/components/ui/kit";
import { getContentPage } from "@/lib/api/account";
import { useT } from "@/lib/i18n";

/** The help or about page, in the person's language, straight from GET /content/{key}. */
export function ContentPage({ pageKey }: { pageKey: "help" | "about" }) {
  const { t, lang } = useT();
  const page = useQuery({ queryKey: ["content", pageKey], queryFn: () => getContentPage(pageKey), retry: false, staleTime: 5 * 60_000 });
  const body = page.data?.[lang];
  return <div className="flex h-dvh flex-col bg-canvas text-ink"><CitizenBar /><div className="min-h-0 flex-1 overflow-y-auto"><article className="mx-auto flex max-w-2xl flex-col gap-4 p-4 md:p-6">
    {page.isPending && <LoadingRows rows={4} label={t("loadingDots")} />}
    {page.isError && <ErrorState title={t("contentLoadFailed")} onRetry={() => void page.refetch()} />}
    {body && <>
      <h1 className="text-2xl font-bold">{body.title}</h1>
      {body.sections.map((s) => <section key={s.id} aria-labelledby={`h-${s.id}`} className="flex flex-col gap-1"><h2 id={`h-${s.id}`} className="text-lg font-bold">{s.heading}</h2><p className="whitespace-pre-line text-sm leading-relaxed text-ink">{s.body}</p></section>)}
    </>}
  </article></div></div>;
}
