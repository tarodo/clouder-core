import { useState } from 'react';
import { Button, Stack, Text, Title } from '@mantine/core';
import { IconBrandYoutube } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { useMe } from '../../../api/queries/useMe';
import { YtMusicConnectModal } from '../../playlists/components/YtMusicConnectModal';

// Connecting again overwrites the stored token, so the same flow switches
// the Google account / YouTube channel that playlists publish to.
export function YtMusicSection() {
  const { t } = useTranslation();
  const me = useMe();
  const [open, setOpen] = useState(false);
  const connected = !!me.data?.ytmusic_connected;
  return (
    <Stack gap="md">
      <div>
        <Title order={4}>{t('profile.ytmusic.title')}</Title>
        <Text size="sm" c="dimmed">
          {connected ? t('profile.ytmusic.connected') : t('profile.ytmusic.not_connected')}
        </Text>
      </div>
      <Button
        leftSection={<IconBrandYoutube size={16} />}
        variant="default"
        style={{ alignSelf: 'flex-start' }}
        onClick={() => setOpen(true)}
      >
        {connected ? t('profile.ytmusic.reconnect') : t('profile.ytmusic.connect')}
      </Button>
      <YtMusicConnectModal opened={open} onClose={() => setOpen(false)} onConnected={() => setOpen(false)} />
    </Stack>
  );
}
