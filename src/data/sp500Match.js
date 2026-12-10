const NAME_STOPWORDS = new Set([
  'inc',
  'incorporated',
  'corp',
  'corporation',
  'company',
  'co',
  'plc',
  'ltd',
  'limited',
  'the',
  'and',
  'class',
]);

export function normalizeCompanyName(value) {
  return String(value || '')
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9]+/g, ' ')
    .split(' ')
    .filter((word) => word && !NAME_STOPWORDS.has(word))
    .join(' ');
}

export function companiesFromRecords(records) {
  return records
    .map((record) => {
      const symbols = []
        .concat(record.symbols || String(record.symbol || '').split(','))
        .map((symbol) => String(symbol || '').trim().toUpperCase())
        .filter(Boolean);
      return {
        cik: String(record.cik || '').trim(),
        security: String(record.security || '').trim(),
        symbols: [...new Set(symbols)].sort(),
      };
    })
    .filter((company) => company.security && company.symbols.length);
}

function findBySymbol(companies, raw) {
  const symbol = String(raw || '').trim().toUpperCase();
  if (!/^[A-Z][A-Z0-9.]{0,5}$/.test(symbol)) {
    return null;
  }
  const company = companies.find((item) => item.symbols.includes(symbol));
  if (!company) {
    return null;
  }
  return { company, symbol };
}

function findUniqueByName(companies, raw) {
  const query = normalizeCompanyName(raw);
  if (query.length < 3) {
    return null;
  }
  const matches = companies.filter((company) => {
    const name = normalizeCompanyName(company.security);
    if (!name) {
      return false;
    }
    const first = name.split(' ')[0];
    return name === query || name.startsWith(`${query} `) || first === query;
  });
  return matches.length === 1 ? matches[0] : null;
}

function findUniqueNameInText(companies, text) {
  const haystack = ` ${normalizeCompanyName(text)} `;
  if (haystack.trim().length < 3) {
    return null;
  }
  const matches = companies.filter((company) => {
    const name = normalizeCompanyName(company.security);
    if (name.length < 3) {
      return false;
    }
    if (haystack.includes(` ${name} `)) {
      return true;
    }
    const first = name.split(' ')[0];
    return first.length >= 4 && haystack.includes(` ${first} `);
  });
  return matches.length === 1 ? matches[0] : null;
}

function mentionedSymbol(company, text) {
  const upper = String(text || '').toUpperCase();
  return company.symbols.find((symbol) => (
    new RegExp(`\\b${symbol.replace(/[.]/g, '\\.')}\\b`).test(upper)
  )) || '';
}

function questionSymbol(companies, question) {
  const tokens = String(question || '').match(/\b[A-Z]{2,5}\b/g) || [];
  for (const token of tokens) {
    const hit = findBySymbol(companies, token);
    if (hit) {
      return hit;
    }
  }
  return null;
}

function companyTitle(security) {
  const names = String(security || '')
    .replace(/\s*\(Class [^)]+\)/gi, '')
    .split(',')
    .map((part) => part.trim())
    .filter(Boolean);
  return [...new Set(names)].join(', ');
}

function present(company, symbol) {
  const shown = symbol ? [symbol] : company.symbols;
  const title = companyTitle(company.security);
  return {
    security: title,
    symbol: symbol || '',
    symbols: company.symbols,
    label: `${title} · ${shown.join(', ')}`,
  };
}

export function matchSp500Company(companies, tickerText, questionText) {
  if (!companies?.length) {
    return null;
  }

  const tickerSymbol = findBySymbol(companies, tickerText);
  if (tickerSymbol) {
    return present(tickerSymbol.company, tickerSymbol.symbol);
  }

  const tickerName = findUniqueByName(companies, tickerText);
  if (tickerName) {
    const symbol = mentionedSymbol(tickerName, tickerText)
      || mentionedSymbol(tickerName, questionText)
      || (tickerName.symbols.length === 1 ? tickerName.symbols[0] : '');
    return present(tickerName, symbol);
  }

  const fromQuestionSymbol = questionSymbol(companies, questionText);
  if (fromQuestionSymbol) {
    return present(fromQuestionSymbol.company, fromQuestionSymbol.symbol);
  }

  const fromQuestionName = findUniqueNameInText(companies, questionText);
  if (!fromQuestionName) {
    return null;
  }
  const symbol = mentionedSymbol(fromQuestionName, questionText)
    || (fromQuestionName.symbols.length === 1 ? fromQuestionName.symbols[0] : '');
  return present(fromQuestionName, symbol);
}
