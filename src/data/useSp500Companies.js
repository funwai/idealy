import { useEffect, useState } from 'react';
import { collection, getDocs } from 'firebase/firestore';
import { db } from '../firebase/config';
import { companiesFromRecords } from './sp500Match';

export function useSp500Companies() {
  const [companies, setCompanies] = useState([]);

  useEffect(() => {
    let cancelled = false;

    getDocs(collection(db, 'sp500_companies'))
      .then((snapshot) => {
        if (cancelled) {
          return;
        }
        setCompanies(companiesFromRecords(snapshot.docs.map((doc) => ({
          cik: doc.id,
          security: doc.data().security,
          symbol: doc.data().symbol,
        }))));
      })
      .catch((error) => {
        console.error('Could not read sp500_companies from Firestore.', error);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return companies;
}
