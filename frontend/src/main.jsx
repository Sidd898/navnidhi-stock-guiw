import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import Layout, { paneClass } from './components/Layout'
import { AppTabs } from './lib/tabs'
import { NewTabPage } from './components/AppTabBar'
import Splash from './components/Splash'
import LoginSplash from './components/LoginSplash'
import './index.css'
import { SnapshotProvider } from './lib/snapshot'
import CoilDetail from './pages/CoilDetail'
import CoilSearch from './pages/CoilSearch'
import CustomerDetail from './pages/CustomerDetail'
import CustomerAnalysis from './pages/CustomerAnalysis'
import Customers from './pages/Customers'
import AssistantAdmin from './pages/AssistantAdmin'
import VoiceAdmin from './pages/VoiceAdmin'
import BrainAdmin from './pages/BrainAdmin'
import MyAssistant from './pages/MyAssistant'
import { VoiceProvider } from './lib/voice'
import Market from './pages/Market'
import MarketParty from './pages/MarketParty'
import Overview from './pages/Overview'
import Processing from './pages/Processing'
import Reconciliation from './pages/Reconciliation'
import Uploads from './pages/Uploads'
import RmAdmin from './pages/RmAdmin'
import RmEntry from './pages/RmEntry'
import RmRegister from './pages/RmRegister'
import History from './pages/History'
import ProcessingEntry from './pages/ProcessingEntry'
import FgEntry from './pages/FgEntry'
import Dispatch from './pages/Dispatch'
import Mail from './pages/Mail'
import CustomerMail from './pages/CustomerMail'
import MailInsights from './pages/MailInsights'
import MailSettings from './pages/MailSettings'
import { ToastProvider, useToast } from './components/Toast'
import { AuthProvider, useAuth } from './lib/auth'
import LoginScreen from './components/auth/LoginScreen'
import { AdminOnly, ChangePasswordModal } from './components/auth/Account'
import AdminUsers from './pages/AdminUsers'
import AdminCustomers from './pages/AdminCustomers'
import TeamActivity from './pages/TeamActivity'
import Sessions from './pages/Sessions'
import SheetEditor from './pages/SheetEditor'
import Statement from './pages/Statement'
import { WorkSessionProvider, useWorkSession } from './lib/worksession'
import { StockModeProvider, useStockMode } from './lib/stockMode'
import StockChooser from './components/StockChooser'
import { LodhaProvider } from './lib/lodhaCtx'
import LodhaLayout from './components/lodha/LodhaLayout'
import LodhaOverview from './pages/lodha/LodhaOverview'
import LodhaRm from './pages/lodha/LodhaRm'
import LodhaFg from './pages/lodha/LodhaFg'
import LodhaProcessing from './pages/lodha/LodhaProcessing'
import LodhaCoil, { LodhaCoilSearch } from './pages/lodha/LodhaCoil'
import LodhaChecks from './pages/lodha/LodhaChecks'
import { applyTheme } from './lib/theme'
import LodhaUploads from './pages/lodha/LodhaUploads'

/** Nothing but the sign-in screen is reachable until the user is signed in. */
function App() {
  const { user, ready } = useAuth()
  if (!ready) return null
  if (!user) return <LoginScreen />
  return (
    <StockModeProvider key={user.id} user={user}>
      <StockApp />
    </StockModeProvider>
  )
}

/** After sign-in the user first picks the stock to work on: the company's Lodha stock or the job-work stock. */
function StockApp() {
  const { user } = useAuth()
  const { mode } = useStockMode()
  if (!mode) return <><StockChooser /><ChangePasswordModal open={user.must_change && !user.from_env} forced /></>
  if (mode === 'lodha') return <LodhaApp />
  return (
    <WorkSessionProvider key={user.id}>
      <SessionApp />
    </WorkSessionProvider>
  )
}

/** The Lodha (company main stock) dashboard — separate from the job-work day sessions. */
function LodhaApp() {
  const { user } = useAuth()
  return (
    <LodhaProvider key={user.id}>
      <BrowserRouter>
        <Routes>
          <Route path="lodha" element={<LodhaLayout />}>
            <Route index element={<LodhaOverview />} />
            <Route path="rm" element={<LodhaRm />} />
            <Route path="fg" element={<LodhaFg />} />
            <Route path="processing" element={<LodhaProcessing />} />
            <Route path="coils" element={<LodhaCoilSearch />} />
            <Route path="coils/:coil" element={<LodhaCoil />} />
            <Route path="checks" element={<LodhaChecks />} />
            <Route path="uploads" element={<LodhaUploads />} />
            <Route path="*" element={<Navigate to="/lodha" replace />} />
          </Route>
          <Route path="*" element={<Navigate to="/lodha" replace />} />
        </Routes>
      </BrowserRouter>
      <ChangePasswordModal open={user.must_change && !user.from_env} forced />
    </LodhaProvider>
  )
}

/** The job-work pages. Each app tab renders these with its own router (see lib/tabs.jsx). */
const JOB_ROUTES = (
  <>
    <Route index element={<Overview />} />
    <Route path="customers" element={<Customers />} />
    <Route path="customers/:code" element={<CustomerDetail />} />
    <Route path="customers/:code/analysis" element={<CustomerAnalysis />} />
    <Route path="market" element={<Market />} />
    <Route path="market/:name" element={<MarketParty />} />
    <Route path="coils" element={<CoilSearch />} />
    <Route path="coils/:key" element={<CoilDetail />} />
    <Route path="reconciliation" element={<Reconciliation />} />
    <Route path="processing" element={<Processing />} />
    <Route path="uploads" element={<Uploads />} />
    <Route path="assistant" element={<AdminOnly><AssistantAdmin /></AdminOnly>} />
    <Route path="assistant/voice" element={<AdminOnly><VoiceAdmin /></AdminOnly>} />
    <Route path="assistant/brain" element={<AdminOnly><BrainAdmin /></AdminOnly>} />
    <Route path="assistant/me" element={<MyAssistant />} />
    <Route path="rm" element={<RmRegister />} />
    <Route path="rm/new" element={<RmEntry />} />
    <Route path="rm/admin" element={<AdminOnly><RmAdmin /></AdminOnly>} />
    <Route path="history" element={<AdminOnly><History /></AdminOnly>} />
    <Route path="work-orders" element={<ProcessingEntry />} />
    <Route path="fg" element={<FgEntry />} />
    <Route path="dispatch" element={<Dispatch />} />
    <Route path="mail" element={<Mail />} />
    <Route path="mail/customers" element={<CustomerMail />} />
    <Route path="mail/insights" element={<MailInsights />} />
    <Route path="mail/settings" element={<AdminOnly><MailSettings /></AdminOnly>} />
    <Route path="admin/users" element={<AdminUsers />} />
    <Route path="admin/customers" element={<AdminCustomers />} />
    <Route path="admin/activity" element={<AdminOnly><TeamActivity /></AdminOnly>} />
    <Route path="sessions" element={<Sessions />} />
    <Route path="sheets" element={<SheetEditor />} />
    <Route path="sheets/:code" element={<SheetEditor />} />
    <Route path="statement" element={<Statement />} />
    <Route path="new-tab" element={<NewTabPage />} />
    <Route path="*" element={<Overview />} />
  </>
)

/** Everything below is re-created when the day session changes (fresh start / copy), so no stale data survives. */
function SessionApp() {
  const { user } = useAuth()
  const toast = useToast()
  const { session, error } = useWorkSession()
  if (!session) {
    return error ? (
      <div className="flex h-full items-center justify-center p-6 text-center text-sm text-slate-600">
        <div><div className="font-semibold text-slate-900">Your work session could not be opened</div><div className="mt-1">{error}</div>
          <button className="mt-4 rounded-lg bg-brand-700 px-4 py-2 text-white" onClick={() => window.location.reload()}>Try again</button></div>
      </div>
    ) : null
  }
  return (
    <SnapshotProvider key={`${user.id}:${session.id}`}>
      <AppTabs storeKey={`navnidhi.tabs.${user.id}`} routes={JOB_ROUTES} paneClass={paneClass}
        shell={(panes) => <Layout panes={panes} />}
        onLimit={() => toast.warning('Tab limit reached', 'Up to 8 tabs can be open — close one (Alt+W) to open another.')} />
      <ChangePasswordModal open={user.must_change && !user.from_env} forced />
    </SnapshotProvider>
  )
}

applyTheme()                 // light / dark theme — index.html already set it before paint
ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <ToastProvider>
      <AuthProvider>
        <Splash />
        <LoginSplash />
        <VoiceProvider>
          <App />
        </VoiceProvider>
      </AuthProvider>
    </ToastProvider>
  </React.StrictMode>,
)
