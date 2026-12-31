import './i18n';
import './styles/index.css';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter } from 'react-router';
import { App } from './app/App';
import { startErrorReports } from './app/errorReports';
import { PwaUpdate } from './app/PwaUpdate';
import { routes } from './app/router';
import { createServices } from './app/services';

startErrorReports();
// Services first: the sign-in link in the address must be read before anything changes it.
const services = createServices();
const router = createBrowserRouter(routes);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App router={router} services={services} />
    <PwaUpdate />
  </StrictMode>,
);
