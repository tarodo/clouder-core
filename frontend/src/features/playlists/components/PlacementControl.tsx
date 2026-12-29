import { Group, SegmentedControl, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import type { TrackPlacement } from '../lib/playlistTypes';

interface PlacementControlProps {
  value?: TrackPlacement;
  defaultValue?: TrackPlacement;
  onChange: (placement: TrackPlacement) => void;
}

/** Where new tracks land in a master: above everything or below it. */
export function PlacementControl({ value, defaultValue, onChange }: PlacementControlProps) {
  const { t } = useTranslation();
  return (
    <Group gap="sm">
      <Text size="sm">{t('playlists.placement.label')}</Text>
      <SegmentedControl
        size="xs"
        aria-label={t('playlists.placement.label')}
        value={value}
        defaultValue={defaultValue}
        onChange={(v) => onChange(v as TrackPlacement)}
        data={[
          { value: 'top', label: t('playlists.placement.top') },
          { value: 'bottom', label: t('playlists.placement.bottom') },
        ]}
      />
    </Group>
  );
}
