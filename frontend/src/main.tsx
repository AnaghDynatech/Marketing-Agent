import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { MantineProvider, createTheme, Card, Paper, AppShell, Input } from '@mantine/core'
import { Notifications } from '@mantine/notifications'
import '@mantine/core/styles.css'
import '@mantine/notifications/styles.css'
import '@mantine/dates/styles.css'
import './index.css'
import './tokens.css'
import App from './App.tsx'
import { AuthProvider } from './auth/AuthContext'

const theme = createTheme({
  primaryColor: 'violet',
  defaultRadius: 'md',
  fontFamily: 'system-ui, Segoe UI, Roboto, sans-serif',
  components: {
    Card: Card.extend({
      defaultProps: { radius: 'lg' },
      styles: {
        root: { boxShadow: 'var(--elevation-card)' },
      },
    }),
    // Paper withBorder is this app's dominant panel/card pattern (Card is
    // rarely used directly), so the hairline-ring treatment from skill
    // section 7 has to live here too, not just on Card. Scoped to
    // withBorder-without-an-explicit-shadow so call sites that already pass
    // their own `shadow` (the sign-in card, the floating selection toolbar)
    // keep their own elevation untouched for now.
    Paper: Paper.extend({
      styles: (_theme, props) =>
        props.withBorder && props.shadow === undefined
          ? { root: { boxShadow: 'var(--elevation-card)', borderColor: 'transparent' } }
          : {},
    }),
    AppShell: AppShell.extend({
      styles: {
        main: { backgroundColor: 'var(--surface-page)' },
      },
    }),
    // Every TextInput/Select/NumberInput/PasswordInput/Textarea/
    // DatePickerInput renders through this shared Input component (its
    // __staticSelector just changes which extra theme key also gets
    // consulted), so this is the one place that reaches all of them.
    // tokens.css's own --input-height-sm can't do this: Mantine's Input.css
    // re-declares that variable directly on the input's own wrapper
    // element, which beats a :root-level value for the same property
    // regardless of source order - only a vars resolver here (applied as
    // this element's own inline style) can out-rank it. Scoped to the
    // default size only, matching the skill's "40px text fields/selects".
    Input: Input.extend({
      vars: (_theme, props) =>
        props.size === undefined || props.size === 'sm'
          ? { wrapper: { '--input-height': '40px' } }
          : { wrapper: {} },
    }),
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MantineProvider theme={theme} defaultColorScheme="auto">
      <Notifications position="top-right" />
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>
    </MantineProvider>
  </StrictMode>,
)
