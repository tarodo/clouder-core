import { Stack, Text } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { twoDigits } from '../../publicPage/lib/defaults';
import type { PublicPageEpisode } from '../../publicPage/lib/types';

/** What the delete dialog says: the name and, for an episode, what the public page loses. */
export function DeletePlaylistBody({
  name,
  episode,
}: {
  name: string;
  episode: PublicPageEpisode | undefined;
}) {
  const { t } = useTranslation();
  return (
    <Stack gap="xs">
      <Text>{name}</Text>
      {episode ? (
        <Text size="sm" c="dimmed">
          {t('public_page.episode.delete_playlist', { number: twoDigits(episode.number) })}
        </Text>
      ) : null}
    </Stack>
  );
}
