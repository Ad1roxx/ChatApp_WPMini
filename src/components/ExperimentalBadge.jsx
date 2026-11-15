/**
 * ExperimentalBadge — marks the results of rubric coverage (S8) as experimental.
 */

import styles from './ExperimentalBadge.module.css';

export default function ExperimentalBadge() {
  return (
    <span
      className={styles.badge}
      aria-label="Experimental feature"
      title="Rubric coverage is experimental: check every result yourself."
    >
      Experimental
    </span>
  );
}
