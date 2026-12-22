/** RM pages are reached only after the app-wide sign-in (see main.jsx), so the gate just renders its page. */
export { RoleBadge } from '../auth/Account'

export default function RmGate({ children }) {
  return children
}
