import './globals.css';
import Workspace from './Workspace';

export const metadata = {
  title: 'StockPilot | Total sales forecast',
  description: 'Forecast total weekly units sold across all items and stores.',
};

export default function RootLayout({ children }) {
  return <html lang="en"><body><Workspace>{children}</Workspace></body></html>;
}
