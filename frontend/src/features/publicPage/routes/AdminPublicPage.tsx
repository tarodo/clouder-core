import { useState } from 'react';
import { Alert, Anchor, Divider, Stack, Table, Text, Title } from '@mantine/core';
import { Link } from 'react-router';
import { useTranslation } from 'react-i18next';
import { PageHeader } from '../../../components/PageHeader';
import { PageSkeleton } from '../../../components/PageSkeleton';
import { LinesEditor } from '../components/LinesEditor';
import { PublishControls } from '../components/PublishControls';
import { SettingsForm } from '../components/SettingsForm';
import { useMasters, usePublicPage, useSavePublicPage } from '../hooks/usePublicPage';
import { startingSettings } from '../lib/defaults';
import { serverMessage } from '../lib/errors';
import { twoDigits } from '../lib/defaults';

export function AdminPublicPage() {
  const { t } = useTranslation();
  const pageQ = usePublicPage();
  const mastersQ = useMasters();
  const save = useSavePublicPage();
  const [dirty, setDirty] = useState(false);

  const error = pageQ.error ?? mastersQ.error;
  if (error && (!pageQ.data || !mastersQ.data)) {
    return <Alert color="red">{serverMessage(error) ?? t('public_page.errors.load')}</Alert>;
  }
  if (!pageQ.data || !mastersQ.data) return <PageSkeleton rows={6} rowHeight={56} />;
  const page = pageQ.data;

  return (
    <Stack gap="lg">
      <PageHeader title={t('public_page.title')} subtitle={t('public_page.subtitle')} />
      {/* On the first visit the form holds suggestions: they count only once saved. */}
      <PublishControls page={page} unsaved={dirty || page.settings === null} />

      <Stack gap="xs">
        <Title order={3}>{t('public_page.episodes.title')}</Title>
        {page.episodes.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t('public_page.episodes.empty')}
          </Text>
        ) : (
          <Table.ScrollContainer minWidth={480}>
            <Table>
              <Table.Tbody>
                {page.episodes.map((e) => (
                  <Table.Tr key={e.playlist_id}>
                    <Table.Td>{twoDigits(e.number)}</Table.Td>
                    <Table.Td>
                      <Anchor component={Link} to={`/playlists/${e.playlist_id}`}>
                        {e.playlist_name}
                      </Anchor>
                    </Table.Td>
                    <Table.Td>{t('public_page.episodes.tracks', { count: e.track_count })}</Table.Td>
                    <Table.Td>{e.date}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Stack>

      <LinesEditor />

      <Divider />
      <SettingsForm
        settings={page.settings ?? startingSettings(mastersQ.data)}
        masters={mastersQ.data}
        saved={page.settings !== null}
        onSave={(settings) => save.mutateAsync(settings)}
        onDirty={setDirty}
      />
    </Stack>
  );
}
