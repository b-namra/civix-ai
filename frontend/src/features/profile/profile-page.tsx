"use client";

import Link from "next/link";
import { Bell, ClipboardList, LogOut, UserRound } from "lucide-react";
import { CitizenBar } from "@/components/shell/citizen-bar";
import { Button, Card, EmptyState, LoadingRows } from "@/components/ui/kit";
import { SignInPanel } from "@/features/account/sign-in-panel";
import { LangToggle } from "@/components/ui/lang-toggle";
import { ThemeChoiceGroup } from "@/components/ui/theme-toggle";
import { SavedPlaces } from "./saved-places";
import { NotificationSettingsCard } from "./notification-settings";
import { DeleteAccount } from "./delete-account";
import { useState } from "react";
import { useAlertsFeed } from "@/hooks/use-alerts";
import { signOut } from "@/lib/api/alerts";
import { isDemoData } from "@/lib/api/client";
import { useT } from "@/lib/i18n";

export function ProfilePage() {
  const { t } = useT();
  const feed = useAlertsFeed();
  const [deleted, setDeleted] = useState(false);
  const shell = (children: React.ReactNode) => <div className="flex h-dvh flex-col bg-canvas text-ink"><CitizenBar /><div className="min-h-0 flex-1 overflow-y-auto"><div className="mx-auto flex max-w-2xl flex-col gap-4 p-4 md:p-6">{children}</div></div></div>;
  if (isDemoData) return shell(<EmptyState icon={<UserRound />} title={t("profile")}>This copy of the app is showing sample data, which has no accounts.</EmptyState>);
  return shell(<>
    <h1 className="flex items-center gap-2 text-2xl font-bold"><UserRound className="text-brand-600" />{t("profile")}</h1>
    {deleted && <p role="status" className="rounded-xl bg-emerald-50 p-3 text-sm font-semibold text-emerald-900">{t("deleteDone")}</p>}
    {feed.signedIn === null && <LoadingRows rows={2} label="Checking your sign-in" />}
    {feed.signedIn === false && <SignInPanel onDone={feed.signedInNow} title="Sign in" reason="Sign in to see your reports and get alerts. A new account here is always a citizen account." />}
    {feed.signedIn && <Card className="flex flex-col gap-3">
      <h2 className="text-lg font-bold">{t("yourAccount")}</h2>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-ink-muted">{t("signedInAs")}</dt><dd className="font-semibold">{feed.account?.display_name ?? feed.account?.username}</dd>
        {feed.account?.municipality_name && <><dt className="text-ink-muted">{t("municipalityLabel")}</dt><dd className="font-semibold">{feed.account.municipality_name}</dd></>}
      </dl>
      <div className="flex flex-wrap gap-2">
        <Link href="/my-reports"><Button variant="secondary"><ClipboardList size={16} aria-hidden />{t("myReports")}</Button></Link>
        <Link href="/alerts"><Button variant="secondary"><Bell size={16} aria-hidden />{t("alerts")}</Button></Link>
      </div>
      <Button variant="ghost" className="self-start" onClick={async () => { await signOut(); feed.signedOut(); }}><LogOut size={16} aria-hidden />{t("signOut")}</Button>
    </Card>}
    {feed.signedIn && <><SavedPlaces /><NotificationSettingsCard /></>}
    <Card className="flex items-center gap-3"><b className="text-sm">{t("language")}</b><LangToggle /></Card>
    <Card className="flex flex-wrap items-center gap-3"><b className="text-sm">{t("themeWord")}</b><ThemeChoiceGroup /></Card>
    <Card className="flex flex-wrap gap-3 text-sm font-semibold"><Link href="/help" className="text-brand-700 underline">{t("helpLink")}</Link><Link href="/about" className="text-brand-700 underline">{t("aboutLink")}</Link></Card>
    {feed.signedIn && <DeleteAccount onDeleted={() => { setDeleted(true); feed.signedOut(); }} />}
  </>);
}
