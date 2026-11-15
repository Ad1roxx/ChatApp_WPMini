/**
 * useServerFeatures — the server's feature switches as React state.
 *
 * Starts OFF (fail closed) and turns on only if /api/features answers
 * `{ rubricCoverage: true }`. See serverFeatures.js.
 */

import { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { OFF, loadFeatures } from './serverFeatures';

export default function useServerFeatures() {
  const { authFetch } = useAuth();
  const [features, setFeatures] = useState(OFF);

  useEffect(() => {
    let stale = false;
    loadFeatures(authFetch).then((f) => {
      if (!stale) setFeatures(f);
    });
    return () => {
      stale = true;
    };
  }, [authFetch]);

  return features;
}
