import { useEffect, useMemo, useState } from 'react';
import { listIngestionFiles } from '../../api/ragApi';
import { useFinancialPopup } from '../../context/FinancialPopupContext';
import { useSp500Companies } from '../../data/useSp500Companies';
import { matchSp500Company } from '../../data/sp500Match';

const STATEMENT_BUCKET = 'funwai-resume.firebasestorage.app';
const STATEMENT_CHECK_CONCURRENCY = 16;

function filingTicker(item) {
  return String(item.ticker || item.id?.split('_')[0] || '').trim().toUpperCase();
}

function incomeStatementUrl(ticker, year) {
  const objectPath = `filings/${ticker}/${year}/statements/incomeStatement.json`;
  return `https://firebasestorage.googleapis.com/v0/b/${STATEMENT_BUCKET}/o/${encodeURIComponent(objectPath)}`;
}

async function incomeStatementExists(ticker, year) {
  const response = await fetch(incomeStatementUrl(ticker, year), { method: 'HEAD' });
  return response.status !== 404;
}

async function findStatementFilingKeys(items) {
  const pairs = [];
  const seen = new Set();

  for (const item of items) {
    const ticker = filingTicker(item);
    const year = item.year;
    if (!ticker || !year) continue;
    const key = `${ticker}-${year}`;
    if (seen.has(key)) continue;
    seen.add(key);
    pairs.push({ ticker, year, key });
  }

  const available = new Set();
  let cursor = 0;

  async function checkNext() {
    while (cursor < pairs.length) {
      const pair = pairs[cursor];
      cursor += 1;
      try {
        if (await incomeStatementExists(pair.ticker, pair.year)) {
          available.add(pair.key);
        }
      } catch {
        // A failed check is not proof the file is missing, so keep the year.
        available.add(pair.key);
      }
    }
  }

  const workers = Math.min(STATEMENT_CHECK_CONCURRENCY, pairs.length);
  await Promise.all(Array.from({ length: workers }, () => checkNext()));
  return available;
}

function formatUpdatedAt(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function groupFilingsByTicker(items, statementKeys) {
  const grouped = new Map();

  for (const item of items) {
    const ticker = filingTicker(item) || 'UNKNOWN';
    if (!grouped.has(ticker)) {
      grouped.set(ticker, {
        ticker,
        filings: [],
        latestUpdatedAt: null,
      });
    }

    const entry = grouped.get(ticker);
    entry.filings.push(item);

    if (item.updatedAt) {
      const current = entry.latestUpdatedAt ? new Date(entry.latestUpdatedAt) : null;
      const next = new Date(item.updatedAt);
      if (!current || next > current) {
        entry.latestUpdatedAt = item.updatedAt;
      }
    }
  }

  return Array.from(grouped.values())
    .map((entry) => ({
      ticker: entry.ticker,
      latestUpdatedAt: entry.latestUpdatedAt,
      years: [...new Set(entry.filings.map((filing) => filing.year).filter((year) => year && statementKeys.has(`${entry.ticker}-${year}`)))].sort((a, b) => b - a),
    }))
    .sort((a, b) => a.ticker.localeCompare(b.ticker));
}

const TABLE_VISIBLE_ROWS = 8;

const CompanyDataAvailability = () => {
  const { openFinancialPopup, searchLoading, loadingSelection, popupError, setPopupError } = useFinancialPopup();
  const [filings, setFilings] = useState([]);
  const [statementKeys, setStatementKeys] = useState(() => new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const sp500Companies = useSp500Companies();
  const companyMatch = useMemo(
    () => matchSp500Company(sp500Companies, search, ''),
    [sp500Companies, search]
  );

  const loadFilings = async () => {
    setLoading(true);
    setError('');

    try {
      const data = await listIngestionFiles({ status: 'success', limit: 500, retries: 2 });
      const items = data.items || [];
      const keys = await findStatementFilingKeys(items);
      setFilings(items);
      setStatementKeys(keys);
    } catch (err) {
      console.error('Error fetching ingestion files:', err);
      setError(err.message || 'Failed to load company data availability.');
      setFilings([]);
      setStatementKeys(new Set());
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadFilings();
  }, []);

  const groupedCompanies = useMemo(
    () => groupFilingsByTicker(filings, statementKeys),
    [filings, statementKeys]
  );

  const filteredCompanies = useMemo(() => {
    const query = search.trim().toUpperCase();
    if (!query) return groupedCompanies;
    return groupedCompanies.filter((company) => company.ticker.includes(query));
  }, [groupedCompanies, search]);

  const handleYearClick = (ticker, year) => {
    setPopupError('');
    openFinancialPopup(ticker, year);
  };

  const getLoadingLabel = (ticker, year) => `${ticker}-${year}`;

  if (loading) {
    return <div className="loading-placeholder">Loading data availability...</div>;
  }

  return (
    <div className="companies-subsection">
      <div className="data-availability-summary">
        <div className="data-availability-stat">
          <span className="data-availability-stat__value">{groupedCompanies.length}</span>
          <span className="data-availability-stat__label">Companies queryable</span>
        </div>
        <button type="button" className="data-availability-refresh" onClick={loadFilings}>
          Refresh
        </button>
      </div>

      <div className="data-availability-toolbar">
        <label htmlFor="ticker-search">Search by ticker</label>
        <div className="data-availability-search-field">
          <p className="company-match" role="status">{companyMatch?.label || ''}</p>
          <input
            id="ticker-search"
            type="search"
            placeholder="e.g. AAPL"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="data-availability-search"
          />
        </div>
      </div>

      {error && (
        <div className="data-availability-error">
          <p>{error}</p>
        </div>
      )}

      {popupError && (
        <div className="data-availability-error">
          <p>{popupError}</p>
        </div>
      )}

      {!error && filteredCompanies.length === 0 && (
        <div className="empty-placeholder">
          No successfully ingested company filings found yet.
        </div>
      )}

      {!error && filteredCompanies.length > 0 && (
        <div
          className="data-availability-table-wrap"
          style={{ '--table-visible-rows': TABLE_VISIBLE_ROWS }}
        >
          <table className="data-availability-table">
            <thead>
              <tr>
                <th>Ticker</th>
                <th>Years available</th>
                <th>Last updated</th>
              </tr>
            </thead>
            <tbody>
              {filteredCompanies.map((company) => (
                <tr key={company.ticker}>
                  <td className="data-availability-ticker">{company.ticker || '—'}</td>
                  <td className="data-availability-years">
                    {(company.years ?? []).length > 0 ? (
                      company.years.map((year, index) => {
                        const loadingLabel = getLoadingLabel(company.ticker, year);
                        const isLoading = searchLoading && loadingSelection === loadingLabel;

                        return (
                          <span key={`${company.ticker}-${year}`} className="data-availability-year-item">
                            {index > 0 && <span className="data-availability-year-separator">, </span>}
                            <button
                              type="button"
                              className="data-availability-year-button"
                              onClick={() => handleYearClick(company.ticker, year)}
                              disabled={searchLoading}
                              aria-label={`View ${company.ticker} ${year} financial data`}
                            >
                              {isLoading ? 'Loading...' : year}
                            </button>
                          </span>
                        );
                      })
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>{formatUpdatedAt(company.latestUpdatedAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

export default CompanyDataAvailability;
