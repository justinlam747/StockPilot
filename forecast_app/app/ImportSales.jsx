'use client';

import { useWorkspace } from './Workspace';

export default function ImportSales() {
  const { busy, loading, importSales } = useWorkspace();
  const disabled = busy || loading;
  return <div className="page-body" id="import-page">
    <header className="page-head"><h1>Import sales</h1></header>
    <div className="import-layout">
      <section className="panel upload-area">
        <h2>Weekly sales CSV</h2>
        <p>Include at least eight consecutive completed weeks. StockPilot adds up the units from every item and store in each week.</p>
        <label className="button upload-button" aria-disabled={disabled}>
          Choose CSV file
          <input id="forecast-upload" type="file" accept=".csv,text/csv" disabled={disabled} onChange={event => {
            const file = event.currentTarget.files[0];
            event.currentTarget.value = '';
            if (file) importSales(file);
          }} />
        </label>
        <small>Up to 1 MiB</small>
      </section>
      <section className="panel format-area">
        <h2>CSV format</h2>
        <div className="format">
          <dl>
            <div><dt>week</dt><dd>Monday in YYYY-MM-DD format</dd></div>
            <div><dt>units_sold</dt><dd>Whole units sold. Enter 0 for a confirmed zero-sales week.</dd></div>
            <div><dt>item and store</dt><dd>Optional identifiers. Include them if you have multiple rows in a week.</dd></div>
          </dl>
          <a href="/weekly-sales-template.csv" download>Download CSV template</a>
        </div>
      </section>
    </div>
  </div>;
}
