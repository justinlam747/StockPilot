'use client';

import Link from 'next/link';
import { useWorkspace } from './Workspace';
import Results from './Results';
import ForecastQueue from './ForecastQueue';
import { isActive } from './useForecastQueue';

const salesWorkflow = `Sales from all items and stores
              |
              v
    Sum units sold by week
              |
              v
   Forecast next week's total`;

export default function Page() {
  const { view, loading, jobs, queueError } = useWorkspace();
  const waiting = jobs?.some(isActive);
  return <div className="page-body" id="forecast-page">
    <header className="page-head forecast-page-head"><h1 id="forecast-heading" tabIndex={-1}>Sales forecast</h1>
      <Link className="button" href="/import">Import sales</Link></header>
    {view.result ? <Results key={JSON.stringify([view.result.item, view.chartSelection])} result={view.result} /> :
      <section className="empty-chart" id="forecast-empty" aria-label="Forecast chart" aria-busy={loading}>
        <div className="empty-grid" aria-hidden="true">{[0, 1, 2, 3, 4].map(i => <i key={i} />)}</div>
        <div className="empty-chart-action">{loading || waiting ? <p role="status">{waiting ? 'Forecast in queue' : 'Opening forecast…'}</p> :
          <p>Import weekly sales to get started.</p>}
        </div>
      </section>}
    {(waiting || queueError || jobs?.some(job => job.status === 'failed')) && <ForecastQueue />}
    <details className="forecast-method" id="sales-workflow">
      <summary>How it works</summary>
      <pre aria-hidden="true">{salesWorkflow}</pre>
      <p className="sr-status">StockPilot sums recorded sales from all items and stores by week. It uses prior weeks
        to forecast next week’s total units sold.</p>
    </details>
  </div>;
}
