import { Badge } from '@mantine/core';
import { useTranslation } from 'react-i18next';

export function MasterBadge() {
  const { t } = useTranslation();
  return (
    <Badge color="gray" size="sm" variant="outline">
      {t('playlists.masters.badge')}
    </Badge>
  );
}
