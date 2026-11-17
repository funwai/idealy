import { useEffect, useState } from 'react';
import './FinancialDataPopup.css';

const SANKEY_BUCKET = 'funwai-resume.firebasestorage.app';
const SANKEY_VERSION = '2';

// Filings whose Sankey HTML was uploaded to filings/{ticker}/{year}/sankey/sankey.html.
const INCOME_SANKEY_FILINGS = new Set([
  'A-2025',
  'AAPL-2025',
  'ABBV-2025',
  'ABNB-2025',
  'ABT-2025',
  'ACGL-2024',
  'ACGL-2025',
  'ACN-2025',
  'ADBE-2025',
  'ADI-2025',
  'ADM-2024',
  'ADM-2025',
  'ADP-2025',
  'ADSK-2025',
  'ADSK-2026',
  'AEE-2024',
  'AEE-2025',
  'AEP-2024',
  'AEP-2025',
  'AES-2024',
  'AES-2025',
]);

function incomeSankeyUrl(ticker, year) {
  const symbol = String(ticker || '').trim().toUpperCase();
  const filingYear = String(year || '').trim();
  if (!symbol || !filingYear || !INCOME_SANKEY_FILINGS.has(`${symbol}-${filingYear}`)) {
    return null;
  }
  const objectPath = `filings/${symbol}/${filingYear}/sankey/sankey.html`;
  return `https://firebasestorage.googleapis.com/v0/b/${SANKEY_BUCKET}/o/${encodeURIComponent(objectPath)}?alt=media&v=${SANKEY_VERSION}`;
}

const FinancialDataPopup = ({
  isOpen,
  onClose,
  financialData,
  companyName,
}) => {
  const [activeTab, setActiveTab] = useState('sankey');
  const sankeyUrl = incomeSankeyUrl(financialData?.ticker, financialData?.filing_year);

  useEffect(() => {
    setActiveTab(sankeyUrl ? 'sankey' : 'income');
  }, [financialData, sankeyUrl]);

  if (!isOpen) return null;

  const formatCurrency = (value) => {
    if (value === null || value === undefined || value === '') return 'N/A';
    if (typeof value === 'number') {
      return new Intl.NumberFormat('en-US', {
        style: 'currency',
        currency: 'USD',
        minimumFractionDigits: 0,
        maximumFractionDigits: 0,
      }).format(value);
    }
    return value;
  };

  const formatNumber = (value) => {
    if (value === null || value === undefined || value === '') return 'N/A';
    if (typeof value === 'number') {
      return new Intl.NumberFormat('en-US').format(value);
    }
    return value;
  };

  const renderIncomeStatementTable = () => {
    if (!financialData) {
      return (
        <div className="no-data">
          <p>No financial data available for this company.</p>
        </div>
      );
    }

    if (!financialData.income_statement) {
      return (
        <div className="no-data">
          <p>No income statement data available for this company.</p>
        </div>
      );
    }

    const incomeStatement = financialData.income_statement;

    const incomeStatementSections = [
      {
        title: 'Revenue',
        key: 'revenue',
        items: [
          { key: 'Total Revenue', label: 'Total Revenue' },
          { key: 'Advertising Revenue', label: 'Advertising Revenue' },
          { key: 'Interest Income', label: 'Interest Income' },
          { key: 'Other Income', label: 'Other Income' },
        ],
      },
      {
        title: 'Expenses',
        key: 'expenses',
        items: [
          { key: 'Cost of Revenue', label: 'Cost of Revenue' },
          { key: 'Research & Development', label: 'Research & Development' },
          { key: 'Sales & Marketing', label: 'Sales & Marketing' },
          { key: 'General & Administrative', label: 'General & Administrative' },
          { key: 'Operating Expenses (Total)', label: 'Operating Expenses (Total)' },
          { key: 'Interest Expense', label: 'Interest Expense' },
          { key: 'Income Tax Expense', label: 'Income Tax Expense' },
        ],
      },
      {
        title: 'Profit',
        key: 'profit',
        items: [
          { key: 'Gross Profit', label: 'Gross Profit' },
          { key: 'Operating Income', label: 'Operating Income' },
          { key: 'Income Before Tax', label: 'Income Before Tax' },
          { key: 'Net Income', label: 'Net Income' },
        ],
      },
      {
        title: 'Shares',
        key: 'shares',
        items: [
          { key: 'Earnings per Share (Basic)', label: 'Earnings per Share (Basic)' },
          { key: 'Earnings per Share (Diluted)', label: 'Earnings per Share (Diluted)' },
          { key: 'Weighted Average Shares Outstanding (Basic)', label: 'Weighted Average Shares Outstanding (Basic)' },
          { key: 'Weighted Average Shares Outstanding (Diluted)', label: 'Weighted Average Shares Outstanding (Diluted)' },
        ],
      },
    ];

    return (
      <div className="income-statement-table">
        <h3>Income Statement</h3>

        {incomeStatementSections.map((section, sectionIndex) => {
          const sectionData = incomeStatement[section.key];
          if (!sectionData) return null;

          return (
            <div key={sectionIndex} className="income-section">
              <h4 className="section-title">{section.title}</h4>
              <table className="section-table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Value</th>
                  </tr>
                </thead>
                <tbody>
                  {section.items.map((item, itemIndex) => {
                    const value = sectionData[item.key];
                    const isEarningsPerShare = item.label.includes('Earnings per Share');

                    return (
                      <tr key={itemIndex}>
                        <td className="item-label">{item.label}</td>
                        <td className="item-value">
                          {value !== null && value !== undefined && value !== '' ? (
                            isEarningsPerShare ? formatNumber(value) : formatCurrency(value)
                          ) : (
                            'N/A'
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          );
        })}
      </div>
    );
  };

  const renderCashFlowTable = () => {
    if (!financialData) {
      return (
        <div className="no-data">
          <p>No financial data available for this company.</p>
        </div>
      );
    }

    if (!financialData.cash_flow) {
      return (
        <div className="no-data">
          <p>No cash flow statement data available for this company.</p>
        </div>
      );
    }

    const cashFlow = financialData.cash_flow;
    const entries = Object.entries(cashFlow).filter(([, value]) => value != null);

    if (entries.length === 0) {
      return (
        <div className="no-data">
          <p>No cash flow data available for this company.</p>
        </div>
      );
    }

    return (
      <div className="cash-flow-table">
        <h3>Cash Flow Statement</h3>
        <div className="income-section">
          <table className="section-table">
            <thead>
              <tr>
                <th>Item</th>
                <th>Value</th>
              </tr>
            </thead>
            <tbody>
              {entries.map(([label, value]) => (
                <tr key={label}>
                  <td className="item-label">{label}</td>
                  <td className="item-value">
                    {typeof value === 'number' ? formatCurrency(value) : formatNumber(value)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  return (
    <div className="financial-popup-overlay" onClick={onClose}>
      <div className="financial-popup-content" onClick={(e) => e.stopPropagation()}>
        <div className="financial-popup-header">
          <h2>{companyName} - Financial Data</h2>
          <button type="button" className="close-button" onClick={onClose}>
            ×
          </button>
        </div>

        <div className="financial-popup-body">
          <div className="financial-popup-main-content">
            <div className="financial-data-section">
              <div className="financial-tabs">
                {sankeyUrl && (
                  <button
                    type="button"
                    className={`tab-button ${activeTab === 'sankey' ? 'active' : ''}`}
                    onClick={() => setActiveTab('sankey')}
                  >
                    Sankey diagrams
                  </button>
                )}
                <button
                  type="button"
                  className={`tab-button ${activeTab === 'income' ? 'active' : ''}`}
                  onClick={() => setActiveTab('income')}
                  disabled={!financialData?.income_statement}
                >
                  Income Statement
                </button>
                <button
                  type="button"
                  className={`tab-button ${activeTab === 'cashflow' ? 'active' : ''}`}
                  onClick={() => setActiveTab('cashflow')}
                  disabled={!financialData?.cash_flow}
                >
                  Cash Flow Statement
                </button>
              </div>

              <div className="tab-content">
                {activeTab === 'sankey' && sankeyUrl && (
                  <iframe
                    className="income-sankey-frame"
                    title={`${financialData.ticker} ${financialData.filing_year} Sankey diagram`}
                    src={sankeyUrl}
                  />
                )}
                {activeTab === 'income' && renderIncomeStatementTable()}
                {activeTab === 'cashflow' && renderCashFlowTable()}
              </div>
            </div>
          </div>
        </div>

        <div className="financial-popup-footer">
          <button type="button" className="close-btn" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
};

export default FinancialDataPopup;
