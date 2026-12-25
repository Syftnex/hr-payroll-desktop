import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider, ToastProvider } from '@syftnex/ui'

import { App } from './app/App'
import '@fontsource-variable/inter'
import '@fontsource-variable/plus-jakarta-sans'
import '@syftnex/tokens/theme.css'
import '@syftnex/ui/styles.css'

const rootElement = document.getElementById('root')
if (!rootElement) {
  throw new Error('Missing #root element')
}

createRoot(rootElement).render(
  <StrictMode>
    <ThemeProvider storageKey="syftnex-hr-payroll-theme">
      <ToastProvider position="bottom-end">
        <App />
      </ToastProvider>
    </ThemeProvider>
  </StrictMode>,
)
