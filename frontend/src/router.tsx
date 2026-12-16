import { createBrowserRouter } from "react-router"

import { AppLayout } from "@/components/app-layout"
import { RequireAdmin, RequireAuth, RequireGuest, RequireSuperadmin } from "@/components/guards"
import { AboutPage } from "@/pages/about"
import { DiscoveryPage } from "@/pages/admin-discovery"
import { NotificationsPage } from "@/pages/admin-notifications"
import { CertificatesPage } from "@/pages/admin-certificates"
import { CollectorsPage } from "@/pages/admin-collectors"
import { CustomersPage } from "@/pages/admin-customers"
import { AccountPage } from "@/pages/account"
import { CredentialsPage } from "@/pages/admin-credentials"
import { FirmwarePage } from "@/pages/admin-firmware"
import { ProfileEditPage } from "@/pages/admin-profile-edit"
import { ProfilesPage } from "@/pages/admin-profiles"
import { SettingsPage } from "@/pages/admin-settings"
import { CustomerSettingsPage } from "@/pages/admin-customer-settings"
import { SitesPage } from "@/pages/admin-sites"
import { DashboardPage } from "@/pages/dashboard"
import { LoginPage } from "@/pages/login"
import { NotFoundPage } from "@/pages/not-found"
import { PrinterDetailPage } from "@/pages/printer-detail"
import { PrintersPage } from "@/pages/printers"
import { ReportsPage } from "@/pages/reports"
import { SecurityPage } from "@/pages/security"
import { SecurityPoliciesPage } from "@/pages/admin-security"
import { SuppliesPage } from "@/pages/supplies"
import { SetupPage } from "@/pages/setup"
import { UsersPage } from "@/pages/users"

export const router = createBrowserRouter([
  {
    element: <RequireGuest />,
    children: [
      { path: "/setup", element: <SetupPage /> },
      { path: "/login", element: <LoginPage /> },
    ],
  },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { path: "/", element: <DashboardPage /> },
          { path: "/drucker", element: <PrintersPage /> },
          { path: "/drucker/:id", element: <PrinterDetailPage /> },
          { path: "/verbrauchsmaterial", element: <SuppliesPage /> },
          { path: "/berichte", element: <ReportsPage /> },
          { path: "/sicherheit", element: <SecurityPage /> },
          { path: "/konto", element: <AccountPage /> },
          { path: "/ueber", element: <AboutPage /> },
          {
            element: <RequireAdmin />,
            children: [
              { path: "/admin/benutzer", element: <UsersPage /> },
              { path: "/admin/standorte", element: <SitesPage /> },
              { path: "/admin/zugangsdaten", element: <CredentialsPage /> },
              { path: "/admin/sicherheitsrichtlinien", element: <SecurityPoliciesPage /> },
              { path: "/admin/benachrichtigungen", element: <NotificationsPage /> },
              { path: "/admin/kundeneinstellungen", element: <CustomerSettingsPage /> },
              { path: "/admin/netzsuche", element: <DiscoveryPage /> },
            ],
          },
          {
            element: <RequireSuperadmin />,
            children: [
              { path: "/admin/kunden", element: <CustomersPage /> },
              { path: "/admin/sammler", element: <CollectorsPage /> },
              { path: "/admin/zertifikate", element: <CertificatesPage /> },
              { path: "/admin/firmware", element: <FirmwarePage /> },
              { path: "/admin/profile", element: <ProfilesPage /> },
              { path: "/admin/profile/:id", element: <ProfileEditPage /> },
              { path: "/admin/einstellungen", element: <SettingsPage /> },
            ],
          },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
])
