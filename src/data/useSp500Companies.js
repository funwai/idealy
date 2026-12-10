import { useEffect, useState } from 'react';
import { collection, getDocs } from 'firebase/firestore';
import { db } from '../firebase/config';
import fallbackCompanies from './sp500Fallback.json';
import { companiesFromRecords } from './sp500Match';

export function useSp500Companies() {
  const [companies, setCompanies] = useState(() => companiesFromRecords(fallbackCompanies));

  useEffect(() => {
    let cancelled = false;

    getDocs(collection(db, 'sp500_companies'))
      .then((snapshot) => {
        const live = companiesFromRecords(snapshot.docs.map((doc) => ({
          cik: doc.id,
          security: doc.data().security,
          symbol: doc.data().symbol,
        })));
        if (!cancelled && live.length) {
          setCompanies(live);
        }
      })
      .catch((error) => {
        console.error('Could not read sp500_companies from Firestore. Using the saved S&P 500 list.', error);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return companies;
}
