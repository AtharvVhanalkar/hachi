import { useEffect } from 'react';
import { useStore } from '../../../lib/store/store';
import { isMac } from '../../../lib/ui/platform';
import { loadJarvisStatus } from '../data';
import styles from './SummonJarvisButton.module.css';

export interface SummonJarvisButtonProps {
  onBeforeOpen?: () => void;
}

/**
 * macOS-only Sidebar trigger that opens the Jarvis summoning & onboarding overlay.
 * Renders nothing on non-macOS browsers so Windows/Linux users see no dead control.
 */
export function SummonJarvisButton({ onBeforeOpen }: SummonJarvisButtonProps) {
  const status = useStore((s) => s.jarvisStatus);
  const setJarvisOpen = useStore((s) => s.setJarvisOpen);
  const dataMode = useStore((s) => s.dataMode);

  const macClient = isMac();

  useEffect(() => {
    if (!macClient || dataMode !== 'live') return;
    void loadJarvisStatus();
  }, [macClient, dataMode]);

  if (!macClient) return null;
  if (status && !status.supported) return null;

  const isReady = Boolean(status?.installed && status.permissions.all_required_granted);
  let label = 'Summon Jarvis';
  let name = label;
  let progress = '';
  if (isReady) {
    label = 'Jarvis';
    name = 'Jarvis on watch';
    progress = 'on watch';
  } else if (status?.installed) {
    // "Summon Jarvis" and the progress together are wider than the sidebar.
    label = 'Jarvis';
    name = 'Summon Jarvis, finish setup';
    progress = 'finish setup';
  }

  const handleClick = () => {
    onBeforeOpen?.();
    setJarvisOpen(true);
  };

  return (
    <button
      type="button"
      className={styles.button}
      data-ready={isReady || undefined}
      onClick={handleClick}
      aria-label={name}
    >
      <span className={styles.icon} aria-hidden="true">
        <svg
          viewBox="0 0 24 24"
          width="18"
          height="18"
          fill="none"
          stroke="currentColor"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9" />
          <ellipse cx="12" cy="12" rx="4.5" ry="9" />
          <ellipse cx="12" cy="12" rx="9" ry="4.2" />
          <circle cx="12" cy="12" r="2.2" fill="currentColor" />
        </svg>
      </span>
      <span className={styles.label}>{label}</span>
      {progress && <span className={styles.progress}>{progress}</span>}
    </button>
  );
}
