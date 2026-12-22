import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { MantineProvider } from '@mantine/core'
import { Notifications } from '@mantine/notifications'
// Order matters: Mantine CSS -> Outfit -> tokens -> base -> component looks.
import '@mantine/core/styles.css'
import '@mantine/notifications/styles.css'
import '@mantine/dates/styles.css'
import '@fontsource/outfit/400.css'
import '@fontsource/outfit/500.css'
import '@fontsource/outfit/600.css'
import '@fontsource/outfit/700.css'
import './tokens.css'
import './styles/base.css'
import './styles/ui/buttons.css'
import './styles/ui/fields.css'
import './styles/ui/navigation.css'
import './styles/ui/surfaces.css'
import './styles/ui/overlays.css'
import './styles/ui/feedback.css'
import './styles/ui/page.css'
import './styles/ui/data.css'
import './styles/ui/shell.css'
import './styles/ui/table.css'
import './styles/ui/version.css'
import './styles/ui/canvas.css'
import './styles/ui/topics.css'
import './styles/ui/assets.css'
import './styles/ui/sources.css'
import './styles/ui/videos.css'
import './styles/ui/player.css'
import './styles/ui/saved-videos.css'
import './styles/ui/sign-in.css'
import './styles/ui/assistant.css'
import App from './App.tsx'
import { AuthProvider } from './auth/AuthContext'
import { theme, cssVariablesResolver } from './theme'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MantineProvider theme={theme} cssVariablesResolver={cssVariablesResolver} defaultColorScheme="auto">
      <Notifications position="top-right" />
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>
    </MantineProvider>
  </StrictMode>,
)
