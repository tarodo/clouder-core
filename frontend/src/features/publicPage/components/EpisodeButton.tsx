import { useRef, useState } from 'react';
import { Button, Divider, Group, Modal, NumberInput, SimpleGrid, Stack, TextInput } from '@mantine/core';
import { modals } from '@mantine/modals';
import { notifications } from '@mantine/notifications';
import { useForm } from '@mantine/form';
import { IconWorld } from '@tabler/icons-react';
import { useTranslation } from 'react-i18next';
import { parseYtVideoId } from '../../playlists/lib/parseYtVideoId';
import { useDeleteEpisode, useSaveEpisode } from '../hooks/usePublicPage';
import { defaultTitles, today, twoDigits } from '../lib/defaults';
import { serverMessage } from '../lib/errors';
import type { PublicPageEpisode, PublicPageState } from '../lib/types';
import { PublishControls } from './PublishControls';

interface EpisodeForm {
  number: number | string;
  date: string;
  title_ru: string;
  title_en: string;
  picked_from: number | string;
  youtube_url: string;
}

function formFrom(episode: PublicPageEpisode | undefined, nextNumber: number): EpisodeForm {
  if (!episode) {
    return {
      number: nextNumber,
      date: today(),
      ...defaultTitles(nextNumber),
      picked_from: '',
      youtube_url: '',
    };
  }
  return {
    number: episode.number,
    date: episode.date,
    title_ru: episode.title_ru,
    title_en: episode.title_en,
    picked_from: episode.picked_from ?? '',
    youtube_url: episode.youtube_url ?? '',
  };
}

function EpisodeWindow({ playlistId, page }: { playlistId: string; page: PublicPageState }) {
  const { t } = useTranslation();
  const episode = page.episodes.find((e) => e.playlist_id === playlistId);
  const save = useSaveEpisode(playlistId);
  const remove = useDeleteEpisode(playlistId);
  const form = useForm<EpisodeForm>({
    initialValues: formFrom(episode, page.next_number),
    validate: {
      number: (v) => (Number(v) >= 1 ? null : t('public_page.episode.number_invalid')),
      date: (v) => (v ? null : t('public_page.episode.required')),
      title_ru: (v) => (v.trim() ? null : t('public_page.episode.required')),
      title_en: (v) => (v.trim() ? null : t('public_page.episode.required')),
      youtube_url: (v) =>
        !v.trim() || parseYtVideoId(v) ? null : t('public_page.episode.youtube_invalid'),
    },
  });

  // Titles follow the number until the owner writes their own. The field may be empty
  // while typing, so remember which number the titles were made for.
  const titledFor = useRef(episode?.number ?? page.next_number);
  function setNumber(value: number | string) {
    form.setFieldValue('number', value);
    if (value === '') return;
    const before = defaultTitles(titledFor.current);
    const after = defaultTitles(Number(value));
    titledFor.current = Number(value);
    for (const key of ['title_ru', 'title_en'] as const) {
      if (form.values[key] === before[key]) form.setFieldValue(key, after[key]);
    }
  }

  function submit(values: EpisodeForm) {
    save.mutate(
      {
        number: Number(values.number),
        date: values.date,
        title_ru: values.title_ru.trim(),
        title_en: values.title_en.trim(),
        picked_from: values.picked_from === '' ? null : Number(values.picked_from),
        youtube_url: values.youtube_url.trim() || null,
      },
      {
        onSuccess: () => {
          form.resetDirty(values);
          notifications.show({ color: 'green', message: t('public_page.episode.saved') });
        },
        onError: (err) =>
          notifications.show({
            color: 'red',
            message: serverMessage(err) ?? t('public_page.errors.generic'),
          }),
      },
    );
  }

  function confirmRemove() {
    modals.openConfirmModal({
      title: t('public_page.episode.remove'),
      children: t('public_page.episode.remove_body'),
      labels: {
        confirm: t('public_page.episode.remove'),
        cancel: t('playlists.form.cancel'),
      },
      confirmProps: { color: 'red' },
      onConfirm: () =>
        remove.mutate(undefined, {
          onSuccess: () =>
            notifications.show({ color: 'green', message: t('public_page.episode.removed') }),
          onError: (err) =>
            notifications.show({
              color: 'red',
              message: serverMessage(err) ?? t('public_page.errors.generic'),
            }),
        }),
    });
  }

  return (
    <Stack gap="md">
      <form onSubmit={form.onSubmit(submit)} noValidate>
        <Stack gap="sm">
          <SimpleGrid cols={{ base: 2, sm: 3 }} spacing="md" verticalSpacing="sm">
            <NumberInput
              label={t('public_page.episode.number')}
              min={1}
              max={9999}
              allowDecimal={false}
              {...form.getInputProps('number')}
              onChange={setNumber}
            />
            <TextInput
              type="date"
              label={t('public_page.episode.date')}
              {...form.getInputProps('date')}
            />
            <NumberInput
              label={t('public_page.episode.picked_from')}
              min={1}
              max={1_000_000}
              allowDecimal={false}
              {...form.getInputProps('picked_from')}
            />
          </SimpleGrid>
          <TextInput
            label={t('public_page.episode.title_ru')}
            maxLength={120}
            {...form.getInputProps('title_ru')}
          />
          <TextInput
            label={t('public_page.episode.title_en')}
            maxLength={120}
            {...form.getInputProps('title_en')}
          />
          <TextInput
            label={t('public_page.episode.youtube')}
            placeholder="https://youtu.be/…"
            {...form.getInputProps('youtube_url')}
          />
          <Group justify="space-between">
            <Button type="submit" loading={save.isPending} disabled={!!episode && !form.isDirty()}>
              {episode ? t('public_page.save') : t('public_page.episode.add')}
            </Button>
            {episode ? (
              <Button
                variant="subtle"
                color="red"
                onClick={confirmRemove}
                loading={remove.isPending}
              >
                {t('public_page.episode.remove')}
              </Button>
            ) : null}
          </Group>
        </Stack>
      </form>
      {episode ? (
        <>
          <Divider />
          <PublishControls page={page} unsaved={form.isDirty()} />
        </>
      ) : null}
    </Stack>
  );
}

/** "Public page" on a playlist: makes it an episode, or edits the episode it is. */
export function EpisodeButton({ playlistId, page }: { playlistId: string; page: PublicPageState }) {
  const { t } = useTranslation();
  const [opened, setOpened] = useState(false);
  const episode = page.episodes.find((e) => e.playlist_id === playlistId);
  const label = episode
    ? t('public_page.episode.button_marked', { number: twoDigits(episode.number) })
    : t('public_page.episode.button');
  return (
    <>
      <Button
        variant={episode ? 'light' : 'default'}
        leftSection={<IconWorld size={16} />}
        onClick={() => setOpened(true)}
      >
        {label}
      </Button>
      <Modal
        opened={opened}
        onClose={() => setOpened(false)}
        title={t('public_page.episode.window')}
        size="lg"
      >
        {/* Keyed: unmarking starts the form over. */}
        <EpisodeWindow key={episode ? 'edit' : 'new'} playlistId={playlistId} page={page} />
      </Modal>
    </>
  );
}
