import {
  BarChart3,
  Bell,
  Building,
  Building2,
  ChevronsUpDown,
  Cpu,
  KeyRound,
  Package,
  ShieldCheck,
  FileCode2,
  Gauge,
  Info,
  LayoutDashboard,
  Lock,
  LogOut,
  Monitor,
  Moon,
  Printer,
  Radar,
  Router as RouterIcon,
  Settings,
  Sun,
  UserRound,
  Users,
} from "lucide-react"
import { useTheme } from "next-themes"
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router"

import { Logo } from "@/components/logo"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Separator } from "@/components/ui/separator"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { useLogout, useMe, useSetupStatus } from "@/hooks/use-auth"
import { copyrightLine } from "@/lib/about"
import { initials } from "@/lib/format"
import { useSecurityOverview } from "@/pages/security"
import { useSupplySummary } from "@/pages/supplies"
import { CustomerSwitcher } from "@/components/customer-switcher"
import { isAdmin, isSuperadmin, ROLE_LABEL } from "@/lib/roles"

const MAIN_NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/drucker", label: "Drucker", icon: Printer },
  { to: "/verbrauchsmaterial", label: "Verbrauchsmaterial", icon: Package },
  { to: "/berichte", label: "Berichte", icon: BarChart3 },
  { to: "/sicherheit", label: "Sicherheit", icon: ShieldCheck },
]

// Verwaltung der Kunden (Administratoren für ihre Kunden)
const ADMIN_NAV = [
  { to: "/admin/standorte", label: "Standorte", icon: Building2 },
  { to: "/admin/netzsuche", label: "Netzsuche", icon: Radar },
  { to: "/admin/zugangsdaten", label: "Zugangsdaten", icon: KeyRound },
  { to: "/admin/sicherheitsrichtlinien", label: "Sicherheitsrichtlinien", icon: ShieldCheck },
  { to: "/admin/benachrichtigungen", label: "Benachrichtigungen", icon: Bell },
  { to: "/admin/kundeneinstellungen", label: "Kundeneinstellungen", icon: Gauge },
  { to: "/admin/benutzer", label: "Benutzer", icon: Users },
]

// gemeinsame Daten aller Kunden (nur Oberadmin)
const SUPER_NAV = [
  { to: "/admin/kunden", label: "Kunden", icon: Building },
  { to: "/admin/sammler", label: "Sammler", icon: RouterIcon },
  { to: "/admin/zertifikate", label: "Zertifikate", icon: Lock },
  { to: "/admin/firmware", label: "Firmware", icon: Cpu },
  { to: "/admin/profile", label: "Profile", icon: FileCode2 },
  { to: "/admin/einstellungen", label: "Einstellungen", icon: Settings },
]

const TITLES: Record<string, string> = Object.fromEntries(
  [...MAIN_NAV, ...ADMIN_NAV, ...SUPER_NAV, { to: "/konto", label: "Mein Konto" }, { to: "/ueber", label: "Über PaperHawk" }].map((n) => [n.to, n.label]),
)

function NavGroup({ label, items }: { label: string; items: typeof MAIN_NAV }) {
  const location = useLocation()
  const summary = useSupplySummary()
  const security = useSecurityOverview()
  return (
    <SidebarGroup>
      <SidebarGroupLabel>{label}</SidebarGroupLabel>
      <SidebarMenu>
        {items.map((item) => (
          <SidebarMenuItem key={item.to}>
            <SidebarMenuButton
              asChild
              tooltip={item.label}
              isActive={item.to === "/" ? location.pathname === "/" : location.pathname.startsWith(item.to)}
            >
              <NavLink to={item.to}>
                <item.icon />
                <span>{item.label}</span>
              </NavLink>
            </SidebarMenuButton>
            {item.to === "/sicherheit" && (security.data?.violating ?? 0) > 0 && (
              <SidebarMenuBadge className="bg-destructive/15 text-destructive" title="Geräte mit Verstößen">
                {security.data!.violating}
              </SidebarMenuBadge>
            )}
            {item.to === "/verbrauchsmaterial" && (summary.data?.open ?? 0) > 0 && (
              <SidebarMenuBadge
                className={summary.data!.empty > 0 ? "bg-destructive/15 text-destructive" : "bg-warning/20 text-amber-800 dark:text-warning"}
                title={`${summary.data!.open} offen (nicht bestellt)`}
              >
                {summary.data!.open}
              </SidebarMenuBadge>
            )}
          </SidebarMenuItem>
        ))}
      </SidebarMenu>
    </SidebarGroup>
  )
}

function UserMenu() {
  const { data: me } = useMe()
  const logout = useLogout()
  const navigate = useNavigate()
  const { theme, setTheme } = useTheme()
  if (!me) return null

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <SidebarMenuButton size="lg" className="data-[state=open]:bg-sidebar-accent">
          <Avatar className="size-8 rounded-lg">
            <AvatarFallback className="rounded-lg bg-primary/15 text-primary font-medium">
              {initials(me.display_name || me.username)}
            </AvatarFallback>
          </Avatar>
          <div className="grid flex-1 text-left text-sm leading-tight">
            <span className="truncate font-medium">{me.display_name || me.username}</span>
            <span className="truncate text-xs text-muted-foreground">{ROLE_LABEL[me.role]}</span>
          </div>
          <ChevronsUpDown className="ml-auto size-4" />
        </SidebarMenuButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" className="w-(--radix-dropdown-menu-trigger-width) min-w-56">
        <DropdownMenuLabel className="font-normal">
          <div className="text-sm font-medium">{me.display_name || me.username}</div>
          <div className="text-xs text-muted-foreground">@{me.username}</div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link to="/konto">
            <UserRound /> Mein Konto
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link to="/ueber">
            <Info /> Über PaperHawk
          </Link>
        </DropdownMenuItem>
        <DropdownMenuSub>
          <DropdownMenuSubTrigger>
            <Sun className="dark:hidden" />
            <Moon className="hidden dark:block" />
            Darstellung
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent>
            <DropdownMenuRadioGroup value={theme} onValueChange={setTheme}>
              <DropdownMenuRadioItem value="light">
                <Sun /> Hell
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="dark">
                <Moon /> Dunkel
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="system">
                <Monitor /> System
              </DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => logout.mutate(undefined, { onSettled: () => navigate("/login") })}>
          <LogOut /> Abmelden
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function AppLayout() {
  const { data: me } = useMe()
  const setup = useSetupStatus()
  const location = useLocation()
  const title =
    TITLES[location.pathname] ??
    (location.pathname.startsWith("/drucker/") ? "Drucker" : location.pathname.startsWith("/admin/profile/") ? "Profile" : "")

  return (
    <SidebarProvider>
      <Sidebar collapsible="icon">
        <SidebarHeader>
          <Link to="/" className="flex h-12 items-center px-2 group-data-[collapsible=icon]:px-0">
            <Logo className="group-data-[collapsible=icon]:[&>span]:hidden" />
          </Link>
          <CustomerSwitcher />
        </SidebarHeader>
        <SidebarContent>
          <NavGroup label="Übersicht" items={MAIN_NAV} />
          {isAdmin(me) && <NavGroup label="Verwaltung" items={ADMIN_NAV} />}
          {isSuperadmin(me) && <NavGroup label="System (alle Kunden)" items={SUPER_NAV} />}
        </SidebarContent>
        <SidebarFooter>
          <SidebarMenu>
            <SidebarMenuItem>
              <UserMenu />
            </SidebarMenuItem>
          </SidebarMenu>
          <Link
            to="/ueber"
            className="grid px-2 text-[11px] leading-snug text-muted-foreground hover:text-foreground group-data-[collapsible=icon]:hidden"
            title="Über PaperHawk"
          >
            <span>PaperHawk {setup.data?.version}</span>
            <span className="truncate">{copyrightLine()}</span>
          </Link>
        </SidebarFooter>
        <SidebarRail />
      </Sidebar>
      <SidebarInset className="min-w-0">
        <header className="sticky top-0 z-10 flex h-14 shrink-0 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mr-2 data-[orientation=vertical]:h-4" />
          <h1 className="text-sm font-medium">{title}</h1>
        </header>
        <main className="min-w-0 flex-1 p-4 md:p-6 lg:p-8">
          <div className="mx-auto w-full max-w-6xl">
            <Outlet />
          </div>
        </main>
      </SidebarInset>
    </SidebarProvider>
  )
}
